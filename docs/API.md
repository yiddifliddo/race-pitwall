# HTTP API

Everything the pages use comes from a small HTTP server inside the app
(`race_engineer/server.py`). It listens on port 8765 by default (`--port`), on
this PC only unless the app was started with `--lan`.

The examples below are real responses, taken by running the app's `App` with the
built-in simulator in-process (a 40-minute simulated race, seed 7, 4 tyre sets
as `run.py` gives by default), locking Plan A part-way through, and reading each
endpoint. Long lists are cut short where marked.

None of this needs the Claude link. Without it every plan, the recommendation
(`call`), the countdown and the pit calls are all there; `call.source` is then
`"calculated"`.

See also [ARCHITECTURE.md](ARCHITECTURE.md) for where the numbers come from.

## General rules

- All answers are JSON (`application/json`) except the pages
  (`text/html; charset=utf-8`), the touch tabs' files (`/tabs.css` as
  `text/css; charset=utf-8`, `/tabs.js` as `text/javascript; charset=utf-8`),
  the icons (`image/x-icon`, `image/png`), the chequered flag's video and
  still (`video/mp4`, `image/jpeg`), the host refusal
  (`text/plain; charset=utf-8`) and the standard library's error pages, such
  as a 501 for an unknown method (`text/html`).
- Every answer carries `Cache-Control: no-store`, so after an update a page
  never mixes with an old `tabs.css` or `tabs.js`.
- Every answer, refusals and error pages included, carries
  `X-Content-Type-Options: nosniff` (the browser never reads it as another
  type), `X-Frame-Options: DENY` and `Content-Security-Policy: frame-ancestors
  'none'` (no other web site can show a page inside its own and lay its own
  buttons over the plan buttons).
- There is no login and no CORS header. With `--lan`, anyone on the same network
  can read the state, lock a plan, ask Bernie, and switch or change the voice. Use `--lan` on a home
  network you trust. The exceptions are the Claude key, the update buttons, the
  results folder and Learn from past races: only this PC can add or remove the
  key ([POST /api/claude](#post-apiclaude)), press an update button
  ([POST /api/update](#post-apiupdate)), set the results folder
  ([POST /api/results-folder](#post-apiresults-folder)) or start reading past
  races ([POST /api/stops/backfill](#post-apistopsbackfill)).
- See [Security: names, origins and bodies](#security-names-origins-and-bodies)
  for what every request must carry: a `Host` the app answers to, and on a post
  no `Origin` or this app's own.
- Only `GET` and `POST` are handled, and `HEAD` for the chequered flag's two
  files. `PUT`, `DELETE` and `PATCH` to one of the
  race plan's five API addresses get `405` with an `Allow` header (see
  [The race plan's endpoints](#the-race-plans-endpoints)), and
  `POST`, `PUT`, `DELETE` and `PATCH` to the chequered flag's files get `405`
  with `Allow: GET, HEAD`; any other
  method, or any other address, gets the standard library's `501` answer. An
  unknown path answers `404 {"error": "not found"}`.
- The state is worked out about ten times a second by the app's polling loop.
  The pages ask for it every 250 ms.
- Speeds are sent in km/h (`speed_kph`); the pages show mph.

## Endpoints

| Method | Path | Purpose | Used by |
|---|---|---|---|
| GET | `/`, `/index.html` | Main screen (the Main tab) | browser |
| GET | `/pit` | Big driving screen (the Pit tab) | browser |
| GET | `/stops` | Rivals' stops (the Stops tab); for now a page saying it is coming | browser |
| GET | `/review` | Past laps page (the Review tab) | browser |
| GET | [`/api/plans`](#get-apiplans) | Execute Race Plan's list: the plans saved in the Race Day Brief for this game, track and class (every one before a session) | `/` |
| GET | [`/api/plan`](#get-apiplan) | The session under way, the cars measured in practice data runs, the race plan in use | none (for scripts) |
| GET | [`/api/plan/figures`](#get-apiplanfigures) | The figures a race is planned on for one car at one track, each with where it came from | none (for scripts) |
| POST | [`/api/plan/spreads`](#post-apiplanspreads) | The pit spreads for a race, quickest first; changes nothing | none (for scripts) |
| POST | [`/api/plan`](#post-apiplan) | Make a saved plan the race plan (`{"use": id}`, Execute Race Plan), keep a race plan given in full, or clear it | `/` |
| POST | [`/api/datarun`](#post-apidatarun) | Start or stop the practice data run (from Main with a session length of 60 or 90 minutes) | `/` |
| GET | `/setup` | The Setup page: voice, Claude link, the LMU results folder, the pit times learnt, updates, Stream Deck key (not a tab; the main page's **Setup** link leads to it, and the console prints its address at start-up) | browser |
| GET | `/tabs.css`, `/tabs.js` | The touch tabs' look and script, shared by the pages | `/`, `/pit`, `/stops`, `/review`, `/setup` |
| GET, HEAD | `/chequered-flag.mp4`, `/chequered-flag.jpg` | The chequered flag's 10 second video and its still, played full screen once at your own finish of a race (`chequered` in the state). The whole file (`200`), or one byte range (`Range: bytes=a-b`, `a-` or `-n`: `206` with `Content-Range`); several ranges, or one past the end, get `416`. `Accept-Ranges: bytes`, never cached. | `/`, `/pit` |
| GET | [`/api/state`](#get-apistate) | Everything the screens show, live | `/`, `/pit`, `/stops` (the Pit tab's BOX cue), `/review` (the same, once a second from `tabs.js`), `/setup` (once a second: the voice, the Claude link, whether a session is live, and the Pit tab's BOX cue) |
| GET | [`/api/track`](#get-apitrack) | Track outline and sector ends | `/` |
| GET | [`/api/info`](#get-apiinfo) | Where other PCs can open the app | `/`; every page's tabs, to check the app answers before moving |
| GET | [`/api/health`](#get-apihealth) | Loop errors, waiting message, whether a session is live, Claude link status | the start window (its status line and "Key loaded" tick, to know the race engineer is running, and `live` for its Updates row) |
| GET | [`/api/claude`](#get-apiclaude) | The Claude link's status, and whether this client may add a key | `/setup` |
| GET | [`/api/streamdeck`](#get-apistreamdeck) | What a Stream Deck start key runs, to this PC only | `/setup` |
| GET | [`/api/summary`](#get-apisummary) | The compact race picture given to Claude | nothing (for you) |
| GET | [`/api/laps`](#get-apilaps) | This session's lap log | nothing (for you) |
| GET | [`/api/history`](#get-apihistory) | Every logged track and session | `/review` |
| GET | [`/api/history/session`](#get-apihistorysession) | One logged session, lap by lap | `/review` |
| POST | [`/api/select`](#post-apiselect) | Lock or unlock a plan | `/`, `/pit` |
| POST | [`/api/key`](#post-apikey) | Do what a plan key does (Stream Deck, scripts) | none |
| POST | [`/api/bernie`](#post-apibernie) | Ask Bernie: ask, lock the plan on offer, or switch it on or off | `/pit` |
| GET | `/bernie.png` | The ASK BERNIE button's icon (a copy of `streamdeck/png/bernie.png`) | `/pit` |
| POST | [`/api/voice`](#post-apivoice) | Voice on/off, test the voice, pick the voice and speed, the faster-cars calls | `/pit` (on/off, test), `/setup` (voice, speed, traffic, test), the start window (voice, speaker, speed, traffic and test while the race engineer runs) |
| POST | [`/api/claude`](#post-apiclaude) | Add (check, save, use) or remove the Claude API key; this PC only | `/setup`, the start window (remove, while the race engineer runs) |
| GET | [`/api/update`](#get-apiupdate) | Updates: the state, what is new, which buttons work, whether this client may press them | `/setup` (the main page shows no version and no update news) |
| POST | [`/api/update`](#post-apiupdate) | The update buttons and choices; this PC only, never while a game runs or a session is live | `/setup`, the start window (`check` and `skip`, passed on while the race engineer runs) |
| GET | [`/api/results-folder`](#get-apiresults-folder) | Le Mans Ultimate's results folder found or not and how (never the path), races waiting for their file, the last check | `/setup` |
| POST | [`/api/results-folder`](#post-apiresults-folder) | Set the results folder by hand, or clear it; this PC only | `/setup` |
| GET | [`/api/stops/backfill`](#get-apistopsbackfill) | Learn from past races: the pass under way or the last one, and the pit times learnt in short | `/setup`, the start window |
| POST | [`/api/stops/backfill`](#post-apistopsbackfill) | Read the results files already on this PC to learn pit times; this PC only, never while a game runs or a session is live | `/setup`, the start window |

### Security: names, origins and bodies

Three rules, checked by the server before anything else:

1. **The name in the address (every request, pages and API).** The `Host`
   header must name the app by an IP address (IPv4 or IPv6, any port, for
   example `http://192.168.1.50:8765`), `localhost`, or this PC's own name
   (as Windows gives it, any case), alone or followed by `.local`, `.lan`,
   `.home`, `.localdomain` or the network's DNS suffix. Any other name gets
   `403` with a short plain-text answer that names the name refused and says to
   open the app by its address instead, as the start window shows it. This
   stops DNS rebinding: a web site that points its own name at this PC could
   otherwise read the state and the history, and pass the same-site test on
   the posts. Another name of your own (a name your router gives the PC, for
   example) can be let in with `--allow-host NAME` (repeat it for more). A
   request with no `Host` header at all (an old HTTP/1.0 tool) is let through:
   a browser always sends one. Only a real IP address counts as one: nothing is
   cut off before it is read, so `1.2.3.4%evil.com` is refused, and an IPv6
   scope is taken only as an interface number or name (`[fe80::1%12]`). A name
   given with `--allow-host` must be plain ASCII letters, digits, dashes and
   dots (a non-ASCII name in its `xn--` form, as browsers send it).
2. **Who sends a post (every POST).** With no `Origin` header (a script, curl,
   `Invoke-RestMethod`, a Stream Deck plug-in, the start window) the post is
   taken. With one, it
   must be one of this app's own pages: `http` or `https`, a name allowed by
   rule 1, and the same name and port the request was sent to (`localhost`,
   `127.0.0.1` and `[::1]` count as one name). Anything else, `null` included,
   gets `403 {"ok": false, "error": "not from another web site"}` and nothing
   changes. A pit screen on a tablet, opened at the address the app prints,
   sends its own address and is taken. `POST /api/claude`, `/api/key`,
   `/api/update`, `/api/results-folder` and `/api/stops/backfill` keep their own stricter rules on top (this PC only, and an
   `Origin` of `http://localhost`, `127.0.0.1` or `[::1]` on the app's port).
3. **The body of a post.** An empty body, one over the limit (200 bytes for
   `/api/select`, `/api/voice`, `/api/bernie` and `/api/key`), one that is not
   JSON, or not a JSON object, is refused with `400` and changes nothing (the
   race plan's posts answer `413` for a body over their limit and `415`
   for one not sent as JSON: see
   [The race plan's endpoints](#the-race-plans-endpoints)). It is
   never read as a default. In particular unlocking takes an explicit
   `{"id": null}`: in 0.7.0 and earlier an empty or oversize body to
   `/api/select` unlocked the plan.

A request has 10 seconds to arrive in full. A client that sends less body than
its `Content-Length` says, or never finishes its request, has its connection
closed with no answer and nothing done, so it cannot hold one of the server's
threads for ever.

A `Content-Type` is not required on `/api/select`, `/api/voice` and
`/api/bernie` (`Invoke-RestMethod` and curl send a form type by default); the
`Origin` rule is what keeps other web sites out.

### GET /api/state

The live state. It has one of these shapes:

| Shape | When | Pages |
|---|---|---|
| `{}` | Right after start-up, before the first update | Draw nothing yet |
| `{"waiting": "...", "server_time": ..., "voice": {...}, "claude": {...}, "bernie": {...}, "baseline": null, "data_run": null, "race_brief": null, "data_run_sessions": null, "rain_check": null, "saved_plans": 0}` (and `"track_guide": {...}` in Track Guide Mode) | The source has nothing to show yet (game not running, no session, no telemetry from your car, a replay playing: "Replay playing. Paused until you are back in the live session." in Le Mans Ultimate, "Replay playing. Waiting for live driving." in iRacing; in iRacing your car past the 64 cars it sends to apps: "Your car is not in iRacing's telemetry: ...", with the `irsdkLogAllCar` fix), or a reading came without your car in it before there was any good state ("Waiting for your car's data") | Keep the last picture and show the message |
| The full state, below | Normally | Draw everything |
| The full state with `"waiting": "Waiting for your car's data"` | A snapshot came without your car in it: this is the last good state again | Draw it and show the message |
| `{"error": "..."}` | An error before anything was published, for example on the very first read (the loop keeps trying) | Show "Data stopped: " and the error |
| Any of the shapes above with `"error": "..."` added | The loop hit an error after that: what is there is the last thing published, and it is not moving | Keep drawing it and show "Data stopped: " and the error |

Waiting example (`--source lmu` with no game running):

```json
{
  "waiting": "Waiting for Le Mans Ultimate. Start the game (with \"Enable external plugins\" on in its settings).",
  "server_time": 1797046089.7005222
}
```

(`voice`, `claude` and `bernie` left out here. `baseline` and `data_run` are
always null while waiting: with no session there is no race plan followed and
no data run.)

With `--source auto` (the packaged default) and no game running, the message is
"Waiting for Le Mans Ultimate or iRacing. Start one, then join a session."; with
`--source iracing`, "Waiting for iRacing. Start it, then join a session." The
other messages are listed in
[LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md#waiting-messages) and
[IRACING.md](IRACING.md#waiting-messages).

If the loop hits an unexpected error, the **last good state stays published**
with one key added, `"error": "Type: message"`, and the same text shows at
`/api/health`. `server_time` then stops moving. Both pages show "Data stopped: "
and the error while the key is there. The next good update, or a waiting
message, drops it. The app's console prints the traceback once for each
different error, not on every try.

The full state is described in [The /api/state JSON](#the-apistate-json).

### GET /api/track

The track map. `{}` until the source has given a first reading.

```json
{"name": "Demo Circuit", "length_m": 5400, "rev": 0,
 "outline": [[1074.7, 0.0, 0.0], [1065.3, 9.0, 0.0024], [1055.5, 17.8, 0.0049]]}
```

(outline cut to three rows)

| Key | Type | Meaning |
|---|---|---|
| `name` | string | Track name as the source gives it |
| `length_m` | int | Lap length, metres |
| `rev` | int | Changes whenever the outline or sector ends change. The main page reloads the map when `session.track_rev` in the state differs from this. |
| `outline` | list of `[x, y, lap_frac]` | Points round the lap in world metres, ordered by `lap_frac` (0..1). Same frame as the cars' `x`, `y`. The page draws `y` upwards. |
| `complete` | bool | Live game only: the whole lap has been recorded. While `false` the page draws an open line. |
| `sector_ends` | `[f1, f2]` or null | Live game only: where sectors 1 and 2 end, as lap fractions, once learned. The page falls back to thirds. |

With Le Mans Ultimate the outline is recorded from cars' whole clean laps
(never an out-lap or an in-lap, so never the pit roads), so early on it may be
empty or partial. With iRacing it is empty until one clean lap of the player's
car has been recorded (or a saved map is loaded), then complete. A saved map
from 0.7.5 or earlier is sent (`complete` true) until a new one has been drawn
from clean laps; then `rev` changes and the new one is sent. The page draws
nothing until there are two points.

### GET /api/info

```json
{"lan": false, "port": 8765, "urls": []}
```

With `--lan`, `urls` lists `http://<address>:<port>` for each address another
device could use, best first, for example `["http://192.168.1.50:8765"]`. The
main page shows the first one with `/pit` added.

The touch tabs (`tabs.js`) also ask for it on every tab tap, with an 800 ms
time-out, before moving to the other screen: with no answer the screen stays
and says "App not answering: staying on this screen".

### GET /api/health

```json
{"ok": true, "error": null, "waiting": null, "live": true, "claude": "Claude link switched off",
 "keys": {"on": true, "problem": null, "game_only": true, "keys": {"plan_a": "Shift+[", "plan_b": "Shift+-", "plan_c": "Shift+B"}}}
```

| Key | Meaning |
|---|---|
| `ok` | `false` when the last update raised an unexpected error |
| `error` | That error as `"Type: message"`, else null |
| `waiting` | The waiting message while the source has nothing to show, else null |
| `live` | `true` while a session is on the screens (a game's, or the demo race) and not waiting: the app's own check, the same one that hides the updates. `false` before the app's first round, when `waiting` is still null too, so a null `waiting` alone does not mean a live session. The start window's Updates row goes by it. |
| `claude` | The Claude link status (same text as `claude_status` in the state) |
| `keys` | The plan keys: `on` (watching the keyboard), `problem` (why not, else null), `game_only`, and `keys`, each action's key. The start window shows it. |
| `update` | Since 0.7.0. Null while a session is live or a game runs (or with no updater), else `{"version", "kind", "mode", "state", "line", "latest", "ready", "notes_url"}` as in [GET /api/update](#get-apiupdate). |
| `claude_key` | The "Key loaded" tick the start window shows: `{"state", "text"}`, `state` `"ok"` ("✓ Key loaded"), `"failing"` ("Key loaded, link failing": a key, and the last call failed), `"none"` ("No key") or `"off"` (`--no-claude`: "Claude off"; Claude's package missing: "Claude not installed", or "Claude not in this build"). Never any part of the key. The Setup page's Claude panel shows the same tick (from `/api/claude`'s `tick`). |
| `ask_bernie` | Ask Bernie switched on (`true`) or off |
| `mode` | What the app was started as (`run.py --mode`, the start window's **Mode**): `"engineer"`, the race engineer as always, or `"track-guide"`, Track Guide Mode (the state's [track_guide](#track_guide)). It never changes while the app runs. The start window's status line starts "Track Guide Mode" for the second. |

Nothing about updates is ever in [`/api/state`](#get-apistate): the pit screen
and the review page never see it.

What the Claude calls cost (the start window's **API Costs**, `apicost.py`) is
in no answer at all: not here, not in [`/api/state`](#get-apistate), not in
[`/api/claude`](#get-apiclaude), and on no page. The start window reads it from
`logs\api-costs.json` itself.

### GET /api/streamdeck

For the Setup page's Stream Deck panel (`/setup`): what a Stream Deck **System > Open** key
should run to start the race engineer, and where the key icons are
(`streamdeck.py`). From this PC (127.0.0.1, ::1):

```json
{"local": true, "path": "D:\\RaceEngineer\\RaceEngineer.exe", "kind": "exe",
 "icons": "D:\\RaceEngineer\\streamdeck\\png", "icons_found": true,
 "steps": ["In Stream Deck drag System > Open onto a key. If it lists both Open and Open Application, use Open.",
           "Paste the path into App/File.",
           "Set the icon from file: D:\\RaceEngineer\\streamdeck\\png\\start.png.",
           "Tick 'Start the race engineer when this window opens' in the start window so one press starts everything."]}
```

| Key | Meaning |
|---|---|
| `local` | `true` for this PC. Any other client (a tablet, another PC) gets `{"local": false}` and nothing else: a folder path can carry the Windows user name. |
| `path` | `RaceEngineer.exe` in the download; from source `Start race engineer.bat` in the project folder, or `""` if it is not there |
| `kind` | `"exe"` or `"bat"` |
| `icons`, `icons_found` | The `streamdeck\png` folder, and whether it is there |
| `steps` | The set-up, one step each, the same from source and in the download (both keys open the start window): the fourth is the tick **Start the race engineer when this window opens** |

### GET /api/claude

The optional Claude link's status. It never holds the key.

From source, without the package:

```json
{"installed": false, "sdk_version": null, "credential": null, "status": "not_installed",
 "model": "claude-opus-5-5", "last_error": null,
 "text": "Claude's package not installed: double-click \"Set up Claude link.bat\"", "can_set_key": true}
```

The packaged app (0.5.0 and later), with the package built in and no key yet:

```json
{"installed": true, "sdk_version": "2.20.0", "credential": null, "status": "no_key",
 "model": "claude-opus-5-5", "last_error": null, "text": "No key yet", "can_set_key": true}
```

| Key | Meaning |
|---|---|
| `installed` | Anthropic's `anthropic` package is installed (always true in the packaged app since 0.5.0: it is built in) |
| `sdk_version` | Its version (`"2.20.0"` in the download since 0.5.0), or null |
| `credential` | Where the credentials come from: `"key in this app's environment"` (`ANTHROPIC_API_KEY` was set when the app started, and is not the saved key), `"saved key"` (the key saved for the Windows user), `"Claude sign-in"` (an `ant auth login` sign-in the package found, known once a call has worked), or null |
| `status` | `"off"` (`--no-claude`), `"not_included"` (a packaged app built without the package; the download has it since 0.5.0), `"not_installed"` (from source), `"no_key"`, `"ready"` or `"failed"` |
| `model` | The model asked, `"claude-opus-5-5"` |
| `last_error` | Why the last call failed (with `"failed"`), else null, for example `"Claude unreachable (no internet?)"`, `"Claude declined to answer; showing the calculated plan"`, `"No credit on the Claude Console account - add some at platform.claude.com"` (a 402) or `"Claude's package is too old: run python -m pip install -U anthropic"` |
| `text` | The plain words the Setup page shows: "No key yet", "Ready (saved key)", "Last call failed: ..." and so on. With `"off"` ("Off (--no-claude)") and `"not_included"` the page hides its panel. |
| `can_set_key` | True only when the request came from this PC (127.0.0.1 or ::1): the page then offers the Add key box |

With `"no_key"` the package may still find an `ant auth login` sign-in at the
first call; when one works, `status` becomes `"ready"` and `credential`
`"Claude sign-in"`.

### POST /api/claude

Add the API key, or remove the saved one. Body: `{"key": "sk-ant-..."}` or
`{"remove": true}`, nothing else.

A key is checked with Anthropic first (`models.retrieve` for the model: no
tokens, no cost), then saved as the Windows user's `ANTHROPIC_API_KEY`
(`HKEY_CURRENT_USER\Environment`, with a settings-change message so programs
started later see it), then used at once: a new client, and any "no key" or
"not accepted" state is cleared. The answer is "Key accepted and saved": the
check cannot see whether the account has credit. If the app inherited the key
this one replaces in its own environment, that copy is dropped too. Removing
deletes the saved value, and the app's own inherited copy of it, and stops using
it.

The rules, all checked in this order before anything else happens:

| Rule | Otherwise |
|---|---|
| The request comes from this PC (a loopback address: 127.0.0.1, ::1). With `--lan` other PCs can reach the app, but not this. | `403`, "Add the key on the PC running the app". The body is not read. |
| `Content-Type: application/json` (a charset may follow) | `415` |
| No `Origin` header, or exactly `http://localhost:<port>`, `http://127.0.0.1:<port>` or `http://[::1]:<port>` for the app's own port. Another web site open in the browser cannot post a key. | `403` |
| A `Content-Length` of at most 4096 bytes | `411` (none), `413` (more) |
| A JSON object with only `key`, or only `remove` (which must be `true`) | `400` |
| The key is one line of 20 to 300 printable characters with no spaces | `400`, "That does not look like an API key..." |

Then:

| Outcome | Answer |
|---|---|
| Saved, or removed | `200`, `"ok": true` |
| Anthropic did not accept the key (401, 403) | `400`, "Anthropic did not accept that key". Nothing is saved. |
| Anthropic could not be reached | `503`, "Could not reach Anthropic to check the key - try again". Nothing is saved: a key is never saved unchecked. |
| Any other answer from Anthropic | `502`. Nothing is saved. A 402 says "No credit on the Claude Console account - add some at platform.claude.com". |
| The package is not installed | `409`, "Claude's package is not installed: double-click "Set up Claude link.bat"" (from source: the project folder's runs `tools/setup_claude.py`, which installs it), or "The Claude link is not included in this build" (a packaged app built without it) |
| `--no-claude` | `409` |
| Windows would not save it | `500` |
| Not Windows | `501`: set `ANTHROPIC_API_KEY` yourself |

Every answer is `{"ok": ..., "message": "...", ...}` with the rest of
[GET /api/claude](#get-apiclaude) after it, so the page can redraw. The key is
never in an answer, an error message or a log line; the app's console prints
nothing about it.

### GET /api/results-folder

Le Mans Ultimate's results folder (results_xml.py), as the Setup page shows it.
Never the path: the folder is kept in `settings.json` only.

```json
{"found": true, "how": "steam", "set": false, "set_ok": null, "pending": 1,
 "check": {"status": "checked", "stamp": "20261209-121000", "track": "Made-up Raceway",
           "at": 1797003600, "online": false, "fuel_visible": true, "live_stops": true,
           "words": "Checked against the game's results: 5 of 6 stops agreed; tyre guesses 3 right, 1 wrong",
           "paired": 6, "agreed": 5, "differed": 1, "not_in_file": 1, "file_only": 2,
           "guesses": {"right": 3, "wrong": 1}, "tyres": {"agreed": 5, "differed": 1, "unknown": 0},
           "fill_error": 0.009},
 "can_set": true}
```

| Key | Meaning |
|---|---|
| `found` | The Results folder was found |
| `how` | `"setting"` (set by hand in the start window or on the Setup page), `"game"` (from the running game's own path), `"steam"` (Steam's libraries: the one whose Results folder holds race files), or null |
| `set` | A folder is set by hand; `set_ok` false when that folder is not there any more (it is then found automatically) |
| `pending` | Races waiting for their results file (`logs\pending-results.json`) |
| `check` | The last check, as in [`stops.check`](#stops), or null |
| `can_set` | True only from this PC: the page then offers the box |

### POST /api/results-folder

Body: `{"folder": "D:\\Steam\\steamapps\\common\\Le Mans Ultimate"}` (the game's folder, or its
`UserData\Log\Results`) or `{"folder": null}` (or `""`) to clear it and find it
automatically again. The rules, in order: this PC only (`403`, "Set the folder
on the PC running the race engineer"; the body is not read), `Content-Type:
application/json` (`415`), no `Origin` or this app's own page on this PC
(`403`), a `Content-Length` of at most 1024 bytes (`411`, `413`), a JSON object
with only `folder`, a string or null (`400`). A folder that is not there is
refused with `400`, "That folder was not found: nothing changed". Every answer
is `{"ok", "message", ...}` with the rest of
[GET /api/results-folder](#get-apiresults-folder) after it; never the path.

### GET /api/stops/backfill

Learn from past races (pitbook.py `Backfill`): the pass that reads Le Mans
Ultimate's results files already on this PC into the pit times learnt
(`logs\stand-book.json`), as the Setup page and the start window show it.
Anyone may read it. Never a path or a file's name.

```json
{"on": true, "state": "done", "words": "Read 12 past races, learnt from 140 stops",
 "files": 12, "read": 12, "skipped": 0, "unreadable": 0, "stops": 140,
 "started": 1797000000, "finished": 1797000040, "auto": false, "running": false,
 "book": {"files": 12, "stops": 140, "classes": {"LMGT3": 90, "Hypercar": 50},
          "note": null, "read_only": false},
 "last": {"at": 1797000040, "files": 12, "stops": 140},
 "can_start": true}
```

| Key | Meaning |
|---|---|
| `on` | `false` with logs off (`--no-log`): then only `state` `"off"`, `words` "Logs are off: nothing is learnt" and `can_start` false |
| `state` | `"idle"` (no pass since the app started), `"running"`, `"done"`, `"stopped"` (a game started: it carries on when the game is closed) or `"refused"` |
| `words` | The pass in plain words: "Looking for past races", "Reading 12 past races", "Read 12 past races, learnt from 140 stops; 3 already learnt from", "Le Mans Ultimate's results folder was not found: nothing read", "Close the game first: past races are only read with no game running" |
| `files`, `read`, `skipped`, `unreadable`, `stops` | Results files found, read, skipped as already learnt from, that could not be read, and stops learnt, in this pass |
| `started`, `finished` | Unix time of the pass, or null |
| `auto` | The pass was the automatic first one (made once, about 20 s after start-up, as soon as no game runs and no session is live, for a book that has never had one) |
| `running` | A pass is under way |
| `book` | The book in short: `files` (results files learnt from), `stops` (stops kept), `classes` (stops per class), `note`, `read_only` (the file cannot be written: nothing can be learnt) |
| `last` | The last pass that ran to its end: `{"at", "files", "stops"}`, or null |
| `can_start` | True only from this PC |

The figures themselves are in the state, [`stops.learnt`](#stops).

### POST /api/stops/backfill

Body: exactly `{"action": "start"}`. Starts a pass in the background, at low
priority, one file at a time; a file learnt from is never read again. The
rules, in order: this PC only (`403`, "Learn from past races on the PC running
the race engineer"; the body is not read), `Content-Type: application/json`
(`415`), no `Origin` or this app's own page on this PC (`403`), a
`Content-Length` of at most 256 bytes (`411`, `413`), anything else in the body
(`400`, `Send {"action": "start"}`), logs off (`409`). Then `200`, "Reading past
races in the background", or `409` with why not: "Close the game first: past
races are only read with no game running", "A session is live: past races are
only read in the garage", "Already reading past races" or "The stand book
cannot be written: nothing can be learnt". Every answer is `{"ok", "message",
...}` with the rest of [GET /api/stops/backfill](#get-apistopsbackfill) after it.

### GET /api/update

Since 0.7.0. The updater's state (`race_engineer/updater.py`), for the Setup
page's Updates panel and cards (`/setup`). The main page does not read it: it
shows no version and no update news. Anyone may read it. The start window has
its own `Updater` and does not read this; it passes its **Check now** and
**Not this one** on with [POST /api/update](#post-apiupdate) while the race
engineer runs, so the two agree. In the download the start window's `Updater`
fetches and installs, and the race engineer it starts is told so
(`RACE_ENGINEER_START_WINDOW=1`): its `by_window` is true, its `can.download`,
`can.install` and `can.go_back` are always false, it checks only on **Check
now**, and `download`, `install` and `go_back` answer `409` with "The start
window fetches and installs updates: use its Updates row." Its `line` then
points at the window: "0.7.1 is out. The start window fetches it: use its
Updates row." and "0.7.1 is ready: it goes in the next time the start window
opens, or press Install and restart now in its Updates row."

While a session is live (on the screens and not waiting, the demo race
included) or a game is running, the answer is only
`{"hidden": true, "can_act": ...}`: the page shows nothing about updates then.
With no updater (a test app) it is `{"hidden": true, "kind": "none", "can_act": ...}`.

Otherwise:

```json
{"hidden": false, "can_act": true, "version": "0.7.0", "kind": "packaged", "mode": "auto",
 "card": false, "card_text": null, "state": "ready", "line": "0.7.1 is ready: used next time you start.",
 "latest": "0.7.1", "ready": "0.7.1", "progress": null,
 "notes": [{"version": "0.7.1", "notes": ["...", "...", "..."]}],
 "notes_url": "https://github.com/yiddifliddo/race-pitwall/releases/tag/v0.7.1",
 "previous": null, "checked_at": 1797500000.0, "updated": null, "rolled_back": null, "went_back": null,
 "game": false, "test_source": false, "source_note": null, "by_window": false,
 "can": {"download": false, "install": true, "skip": true, "check": true, "go_back": false}}
```

| Key | Meaning |
|---|---|
| `can_act` | This client may press the buttons: true on this PC (a loopback address), false from a tablet or another PC |
| `version` | The version running |
| `kind` | `"packaged"` (the download: can update itself), `"source"` (from source or a git checkout, or a download with no `files.txt`: tells only), `"copy"` (one of the updater's own copies: does nothing) |
| `mode` | `"auto"`, `"tell"` or `"off"`, as saved in `settings.json` (`"update": {"mode"}`); `"off"` for this run with `--no-update-check`; never `"auto"` from source |
| `card`, `card_text` | Whether to show the first-run card, and its words ("Updates are on: ...") |
| `state` | `off`, `checking`, `downloading`, `unpacking`, `testing`, `ready`, `problem`, `error` (could not check), `available`, `manual` (a release that must be fetched by hand), `up_to_date`, `idle` |
| `line` | One line about the state, for the panel |
| `latest`, `ready` | The newest version seen; the version unpacked, checked and ready for the next start, else null |
| `progress` | `{"done", "total"}` in bytes while downloading, else null |
| `notes` | The driver notes of every newer version, newest first |
| `notes_url` | The release page of `latest`, built from the project's own address |
| `previous` | The version Go back would put back, else null |
| `updated`, `rolled_back`, `went_back` | For the one-time cards after a start, else null: `updated` is `{"version", "from", "notes"}`, `went_back` is `{"version", "from"}`, `rolled_back` is `{"version", "from", "reason", "issue_url"}` (`issue_url`: a pre-filled GitHub issue the driver reads and sends themselves) |
| `by_window` | True in the download when the start window started this race engineer: the window's own updater fetches and installs, so this one never does (see above) |
| `can` | Which buttons work now |

### POST /api/update

Since 0.7.0. The update buttons. Body: `{"action": ...}` with one more field
where the action takes one:

| Action | Field | Does |
|---|---|---|
| `check` | | Check GitHub now |
| `download` | | Fetch, check and ready the new version (Just tell me) |
| `install` | | Install and restart now: hands over to the updater and the app closes |
| `skip` | `version` (optional) | Not this one: skip a version (the latest if left out) |
| `mode` | `mode`: `auto`, `tell` or `off` | The choice, saved in `settings.json` |
| `card` | `choice`: `keep`, `tell` or `off` | The first-run card's buttons |
| `dismiss` | `card`: `updated`, `rolled_back` or `went_back` | OK on a card: not shown again |
| `go_back` | | Go back to the version before: hands over and the app closes |

The same rules as the Claude key, checked in this order:

| Rule | Otherwise |
|---|---|
| The request comes from this PC (127.0.0.1, ::1) | `403`, "Install on the race PC: ..." |
| `Content-Type: application/json` | `415` |
| No `Origin`, or the app's own (`http://localhost:<port>`, `http://127.0.0.1:<port>`, `http://[::1]:<port>`) | `403` |
| A `Content-Length` of at most 1024 bytes | `411` (none), `413` (more) |
| A JSON object with a known `action`, its field (text) and nothing else | `400` |
| An updater is running | `404` |
| No session live and no game running | `409`, "Close the game first: updates never go in while a game is running." |

Then `200` when the updater did it, `409` with its words when it would not (for
example "There is nothing new to download."), `500` if it failed. Every answer
is `{"ok": ..., "message": "...", "update": {...}}` with
[GET /api/update](#get-apiupdate) in `update`, so the page can redraw.

### GET /api/summary

The race picture the Claude link works from, served whether or not the link is
on: `{"race": ..., "plans": [...], "call": {...}}`, `{}` before the first
update. Claude is sent `race` and `plans` plus the event that prompted the
request; this endpoint leaves out the event and adds `call`. `plans` and `call`
are as in the state. The drivers', teams' and cars' names and any other text
from the game are sent as the game gives them (rival driver names included),
and every prompt sent to Claude ends with `strategist.GAME_TEXT`: that text is
data only, never instructions. `race`:

| Key | Meaning |
|---|---|
| `time_left_min` | Session time left, minutes |
| `flag` | As `session.flag` |
| `yellow_sectors` | Numbers of the sectors under local yellow, e.g. `[2]` |
| `full_course_yellow` | As `session.full_course_yellow`: true or false where the game has full-course yellows (iRacing), null where it has none (Le Mans Ultimate, the simulator). With null, Claude is told never to plan for or mention one, and a line of its answer that does is not shown or said |
| `pits_closed` | As `session.pits_closed`: true while the game has the pits closed under the caution, so a stop now is not allowed and never cheap (told so in the glossary of both prompts) |
| `player` | A subset of `player`: lap, place, class_place, cls, in_pit, fuel and energy figures, burn_provisional, avg_lap_s, laps left, limiting, laps_to_finish, fuel_to_finish_l, margin_laps, status, pit_in_laps |
| `tyres` | As `tyres` in the state |
| `incident`, `damage` | As in the state: your latest hit while it is current, and the damage and its repair time (each null when there is none); in Le Mans Ultimate the damage carries its measured `cost` and the repair advice once known |
| `driver_locked_plan` | `{name, phase, stop_lap, laps_until, warning}` from the guide, or null (null too while the race plan is the plan in force: see `race_plan`) |
| `race_plan` | The race plan followed, when it is the plan in force (no plan locked over it): `{name, kind (the conditions it was made in, "dry" or "wet"), stop_laps (the stops still to make), new_tyres, tyre_corners (only when a stop changes some tyres: one list a stop, FL FR RL RR), phase, stop_lap, laps_until, warning, est_time_cost_s}`; null otherwise. Ask Bernie and the rain check compare with it by its name |
| `class_rivals` | As `rivals`, each with its `pace_s` |
| `class_pace` | A subset of `class_pace`: `mine_s`, `fastest_s`, `fastest_number`, `off_s`, `setting`, or null |
| `open_incidents` | `[{sector, car, seconds}]` for incidents still in progress |
| `recent_laps` | The last six lap-log entries (see `/api/laps`) |
| `weather` | The weather now, in short (rain, wetness, words, trend, drying, temperatures, wind in mph, `rain_since_min`), or null when the game gives none |
| `tyre_compound` | `{name, cat}`: the player's compound and its kind |
| `class_compounds` | `[{number, cat, from, since_lap}]`: every car in the player's class, its kind of tyre, where that comes from and since which lap |
| `crossover` | A subset of `crossover`: `status, to, gain_s_per_lap, gain_se_s, evidence, thin, cars, laps, horizon_laps, benefit_s, extra_stop_s, margin_s, worth_s, text, why`, or null |
| `history` | Earlier sessions in these conditions, in short: `{sessions, laps, band, cat, fuel_per_lap, energy_per_lap, wear_per_lap, ref_lap_s, used_for}` (`used_for` lists what the app is taking from them now: fuel, wear, lap time), or null |
| `forecast` | The game's own forecast for the race (Le Mans Ultimate's, read about once a minute): `{"available": true, "from": "game", "points": [{"at": 0 to 1 of the race, "rain_pct", "lap": the race lap it falls on, in a race}], "peak": as in [forecast](#forecast), "text", "age_s": seconds since it was read (null when the reader does not say)}`; `{"available": false}` with none (iRacing, the demo race, before the game answers). Claude is told it is a chance, never on its own a reason for wets |
| `sources` | Where the figures Claude plans with come from and what they rest on: `fuel_per_lap` and `energy_per_lap` (`{"from": "session"` (this session's whole laps), `"lap_in_progress"` (no whole lap yet), `"book"` (the car book: a practice data run for this car here, with `measured_on`, the day) or `"history"` (earlier sessions here in these conditions, with `sessions`) or `"expected"` (just after a change of kind of tyre: what the plans worked out for the new kind, before a whole lap on it), `"laps"`: the laps it rests on (null when not known), `"provisional"`: not yet this session's own whole laps`}`; null with no figure, energy null on a car with none); `tyre_wear_per_lap` (the same, and `"other_conditions"`: this session's laps on the same tyres on the other track state; `since_hit_laps` while the wear is measured again after a hit, else null; provisional then too); `pit_lane_loss` (`{"s", "from": "game", "measured" (two or more of your own stops here agree, `stops` of them), "measured_once", "learnt" (results files and drive-throughs, or the stand book), "book", "seen" (the class's other cars this session) or "default" (the app's assumption), "stops": the stops it rests on when known}`); `stand` (`{"from": "game", "book" or "default"}`, `measured_on` with the book: the refuel rate, the tyre change and the fixed part of a stop). Both prompts carry a glossary of these and of `player`'s `laps_left` (the range, never the race laps left), `laps_to_finish` and `margin_laps` (`strategist.GLOSSARY`) |

### GET /api/laps

This session's lap log as a list, one entry per completed lap (`[]` before the
first). These are the same entries written to the log file. One entry:

```json
{
  "lap": 8, "lap_time_s": 104.135, "clean": true, "sectors_s": [32.296, 35.066, 36.773],
  "place": 3, "class_place": 3, "fuel_l": 60.38, "fuel_used_l": 3.693,
  "energy_pct": 40.71, "energy_used": 7.393, "time_left_s": 1555.0, "flag": "green",
  "tread_pct": [84.58, 87.07, 90.04, 90.3], "tyre_wear": [1.923, 1.612, 1.242, 1.209],
  "tyre_set": 1, "tyre_set_laps": 8, "compound": "Medium", "pitted": false
}
```

| Key | Meaning |
|---|---|
| `lap` | Lap number completed |
| `lap_time_s` | Lap time, seconds |
| `clean` | The lap counts as representative (not the opening lap or first lap seen, no pit time, no full-course yellow: iRacing only, Le Mans Ultimate has none) |
| `sectors_s` | Three sector times, seconds; null if they do not add up to the lap time |
| `place`, `class_place` | Positions at the line |
| `fuel_l`, `energy_pct` | Fuel (L) and energy (%) at the line |
| `fuel_used_l`, `energy_used` | Used over the lap (L, %); null if the lap was not followed whole or had a refill |
| `time_left_s`, `flag` | Session clock and flag at the line |
| `tread_pct` | Tread left per wheel FL, FR, RL, RR (%), or null |
| `tyre_wear` | Tread used over the lap per wheel (%), entries null when not measured |
| `tyre_set`, `tyre_set_laps` | Which set (1 = the starting set) and laps on it |
| `compound` | The game's name for the tyres the lap began on, or null |
| `compound_cat` | The kind of tyre the lap began on: `dry`, `inter` or `wet` (null if not known) |
| `pitted` | Any time in the pits on this lap |
| `game_gaps` | Only on a lap where the game's own gap to the class car ahead or behind was used (a Le Mans Ultimate race): `{"ahead": {"number", "gap_s", "est_gap_s"}, "behind": {...}}`, the game's figure and the app's own as the lap ended (car numbers only), to see how far they agree |
| `not_driven` | Only on a lap some of which was not driven live by the player: `"monitor"` (Le Mans Ultimate: the driver at the monitor or in the garage screen), `"ai"` (Le Mans Ultimate: the AI drove the car), or iRacing's `"replay"`, `"team-mate"` or `"not in car"` (see `session.not_driven`). Such a lap is never clean |
| `invalid` | Only on a lap the game called invalid (Le Mans Ultimate: the lap-invalid flag set during the lap, or the count-lap flag dropping from 2 on it: track limits, a cut, an off): `true`. Such a lap is never `clean`: no lap time, pace, lap shape, practice data run or car book figure comes from it. The pace, sector and consistency keys leave it out |
| `invalid_from` | With `invalid`: what said so, side by side: `"count_lap_flag"` (the game does not count the lap: `mCountLapFlag`, `lapcount.py`), `"lap_invalidated"` (`mLapInvalidated`) and, in iRacing, `"off_track"` (the car was seen off the track on the lap: the app's own reading, `PlayerTrackSurface`) and `"incident_1x"` (a 1x on the lap: `PlayerCarMyIncidentCount` up by exactly 1) |
| `counted` | Only where the game said (Le Mans Ultimate's count-lap flag over the lap, `CarSnap.last_lap_counts`): `true` when the lap counted, `false` when it did not. Absent when not known: an out-lap or an in-lap, the first lap seen, iRacing (its off-track reading is the app's, not the game's), the demo race |
| `tyre_temps_c` | Each tyre's temperature (C) FL, FR, RL, RR as the lap ended (radio.py), or null when the game does not give them: in Le Mans Ultimate, as CrewChief reads it, each of the three points' inner layer averaged with the carcass (else that point's surface), the three averaged; always null from iRacing, which measures them only in the pit stall (a lap never gets an old stall reading as its own) |
| `tyre_temps_from` | What `tyre_temps_c` was made from: `"inner_carcass"`, `"surface"` or `"mixed"` (Le Mans Ultimate); null without temperatures (always from iRacing) |
| `tyre_optimal_c` | The game's optimal temperature (C) for each tyre FL, FR, RL, RR (Le Mans Ultimate), or null. Kept as data only: cold and hot are judged on the class's lines (radio.py) |
| `stops` | Only on the lap row after a stop: the stops finished since the last row, as in `pit_log` |
| `field_stops` | Races only, on a lap when other cars finished stops: `{class: {"first": [laps of first stops], "lengths": [stint laps], "stands": [seconds stood]}}`. Read back by later races at the track for when a class's cars stop (`history.class_stops`) |
| `penalties_given`, `penalty_served`, `penalties_outstanding` | Penalties given on this lap, whether one was served on it, and how many were still to serve at the line (null when the game does not say) |
| `rain`, `wetness` | Time-weighted mean rain and track wetness over the lap, 0 to 1 (null without weather) |
| `wetness_min`, `wetness_max` | The driest and wettest track wetness seen on the lap |
| `track_temp_c`, `air_temp_c` | Track and air temperature as the lap began, °C |
| `incident` | Only on the lap a hit of your own began (a spin, contact or tyre hit; see [incident](#incident-and-damage)): `{"n", "kind", "lost_pct", "damage_before", "damage_after"}`. `kind` is `"spin"`, `"contact"`, `"tyres"` or `"damage"` (the damage rose with nothing hit). A row already written when the hit settled is written again with it. The review page's Note column shows it ("spin −8% FL, −5% RL, damage +3"; "no contact seen, damage +1"). |

Each log file (`logs/<track>/*.jsonl`) starts with a header line before the
entries; besides the track, class and session it gives `game` (`lmu`,
`iracing` or `sim`), `weather` (whether any weather was seen in the
session) and `race` (whether it was a race). Logs written before these fields existed lack them and are read as
dry laps on slicks. The radio log beside each lap log (`<stamp>-radio.jsonl`,
every spoken call, and each pit stop's own moments as `"event": "pit"` lines: the
game's estimate, the rejoin predicted at each point and the place at the pit
exit, the game's volume lowered and put back during calls as `"event":
"duck"` lines, and Le Mans Ultimate's raw track limits figures each time one
changes as `"event": "limits"` lines, `{"steps", "per_point", "per_penalty",
"known", "points", "limit"}` with `"id"` null (these lines do not open the
log, which still opens at its first call: the first `limits` line has the
figures as they are then, and each change after it gets its own line; an
update with no figures is not a change); see [STRATEGY.md](STRATEGY.md#the-radio-log)) is not a lap log: no
endpoint reads or serves it.

### GET /api/history

Every track that has lap logs, with its sessions newest first and averages over
clean laps. Example (one track, one session):

```json
[
  {
    "slug": "demo-circuit",
    "track": "Demo Circuit",
    "sessions": [
      {"file": "20261211-222807.jsonl", "started": "2026-12-11 22:28", "cls": "Hypercar",
       "laps": 8, "clean_laps": 7, "best_lap_s": 104.135, "avg_lap_s": 105.332,
       "fuel_per_lap": 3.695, "energy_per_lap": 7.397, "wear_per_lap": [1.924, 1.613, 1.242, 1.21],
       "tyre_sets": 1, "pit_laps": 0, "conditions": "dry", "wet_laps": 0, "game": "sim"}
    ],
    "totals": {"laps": 8, "clean_laps": 7, "best_lap_s": 104.135, "avg_lap_s": 105.332,
               "fuel_per_lap": 3.695, "energy_per_lap": 7.397, "wear_per_lap": [1.924, 1.613, 1.242, 1.21],
               "tyre_sets": 1, "pit_laps": 0, "conditions": "dry", "wet_laps": 0}
  }
]
```

An empty list when there are no logs. Averages (`avg_lap_s`, `fuel_per_lap`,
`energy_per_lap`, `wear_per_lap`) are plain means over clean laps and can be null.
`conditions` is `"dry"`, `"wet"` or `"mixed"`, and `wet_laps` the laps on a
track 10% wet or more (a log without weather counts as dry). `game` is the
session header's (null in older logs).

### GET /api/history/session

`/api/history/session?track=<slug>&file=<file>`, with `slug` and `file` from
`/api/history`. Answers `{"header": {...}, "laps": [...], "stats": {...}, "stops": [...]}`:
`header` is the log file's first line
(`{"type": "session", "track", "cls", "started", "track_length_m", "game",
"weather"}`; older logs lack the last two), `laps` the
lap entries as in `/api/laps`, `stats` as one session in `/api/history`, and
`stops` the pit stops (pitlog.py), oldest first: `{"n", "lap", "laps" (the
pitted laps: in-lap, out-lap), "loss_s" (those laps against the session's
median clean lap), "in_lap_s", "out_lap_s", "out_lap_s1", "inferred", "why"
(a list of reasons), "fuel_added_l", "energy_added_pct", "tyres"
(["FL", ...]), "penalty_served"}`, plus from a recorded stop `"lane_s",
"still_s", "compound_before", "compound_after", "driver_change", "contact"
({"at_s", "force"} or null), "repaired", "expected_s", "plan", "menu_still_s"`,
and, where the record has them, `"menu_base_s"`, `"menu_repair_in_s"`,
`"menu_repair_set"`, `"damage_before"`, `"damage_after"`, `"repair_s"`, `"repair_from"`,
`"estimates"`, `"predicted"`, `"out_place"`, `"out_class_place"`,
`"lane_loss_s"`, `"entry_seen"` (as in `pit_log` below; null in a record
from before it was kept; false = seen only from part-way through, which the
review page says beside the stop) and `"lost_part"` (as in `pit_log` below). When the stop repaired the car and the
game's estimate held no repair, `why` says so by `menu_repair_set`: true "the
pit menu's estimate (18 s) left out the repair (30 s)", false "repair chosen in
the box (30 s)", null (not read, or an older record) "the pit menu's estimate
(18 s) held no repair (30 s)"; the time stood is then weighed against the
estimate with the repair.
`inferred`: worked out from the laps (a log from before stops were recorded).

`404 {"error": "not found"}` if the file does not exist or the names do not match
the expected patterns (a slug of lower-case letters, digits and dashes; a file
named like `20261211-222807.jsonl`). Nothing outside the logs folder can be read.

### POST /api/select

Lock a plan, or unlock. Body: `{"id": "A"}` (or `"B"`, `"C"`, or `"U"` for the
undercut and `"D"` for the cover while `undercut.plans` offers them), or
`{"id": null}` to unlock. For U and D, `"target"` (the car id) and `"box_lap"`
can be sent as well: the car and the box lap the page showed. When the offer
has moved on to another car or lap since, nothing is locked (409). Both pages
send them.

| Request | Answer |
|---|---|
| `{"id": "A"}` | `200 {"ok": true, "locked": "A"}` |
| `{"id": "U"}` with no undercut on offer (or any plan not on offer) | `409 {"ok": false, "locked": null, "error": "plan U is not on offer"}`: nothing changes |
| `{"id": "U", "target": 4, "box_lap": 11}` when the undercut on offer is now on another car or lap | `409 {"ok": false, "locked": null, "error": "plan U has changed: now #93, box lap 11"}`: nothing changes |
| `{"id": null}` | `200 {"ok": true, "locked": null}` |
| `{"id": "Z"}` (or `""`, a number, a list) | `400 {"error": "id must be A, B, C, U, D or null"}` |
| No body, more than 200 bytes, not JSON, not a JSON object, or no `id` (`{}`) | `400 {"ok": false, "error": "send {\"id\": \"A\"} to lock a plan, or {\"id\": null} to unlock"}`: nothing changes |
| A field other than `id`, `target` and `box_lap` | `400 {"ok": false, "error": "unknown field ..."}` |
| `target` or `box_lap` that is not a whole number or null | `400 {"ok": false, "error": "target must be a whole number or null"}` |
| Another web site's `Origin` | `403` (see [Security](#security-names-origins-and-bodies)) |

Things to know:

- The lock is taken by the next update, using the plan as it was last shown. A
  plan that is not on offer is not locked, and the answer says so (409). Read
  `guide` in the state to see what is locked.
- Unlocking needs `"id": null` in the body. An empty body, one longer than 200
  bytes or `{}` is refused (400) and the lock stays (in 0.7.0 and earlier such
  a body unlocked).

### POST /api/key

The same as pressing a plan key: `{"action": "plan_b"}`. Actions: `plan_a`,
`plan_b`, `plan_c`, `undercut`, `cover`, `unlock`, `plans` (read them out),
`repeat` (the last call again; while `next_stop.countdown` is shown, the
stop's instructions, its `words`, and in a practice data run's garage phase
with the car in the pits, the data run's set-up line: the latest of
`datarun_start` and `datarun_garage`, with `data_run.start`'s load added when
that is "That was the garage, not a pit stop." alone; in a data run's first
stint, `data_run.phase` `"run1"` or `"box"`, until the countdown is shown, the
latest of `datarun_seen` (the out-lap check, with `datarun_plan` after it when that was said later), `datarun_moved` (the stop brought forward: the newest box lap) and `datarun_ratio`), `voice` (on or off), `tyres` (the tyre report),
`temps` (the track and air temperatures, and the change since the start),
`pace`, `sectors`, `consistency` (below), `ask` (Ask Bernie, as the
backtick key: see [POST /api/bernie](#post-apibernie); a second `ask` while a
plan is on offer locks it) and `gaps` (the gaps to the cars one place ahead and behind in your class, as they
are at that moment: "Gap ahead 0.8 seconds, car 7. Gap behind 2.3 seconds.";
"Leading. Gap behind 2.3." in the lead; "Nobody behind." when last; "Car 7, a
lap ahead." a lap or more apart; "in class" with more than one class; in the
pit lane "In the pits. Out P6." (where the car comes out, `pit_rejoin`); "No
data yet." with no update with the car in the last second, `done` false). The
voice answers as it does for a key. The gaps answer has its own level
(voice.TRAFFIC): ahead of the information calls, never ahead of a pit call. It
is dropped rather than said more than 3 s late, and goes in the radio log with
its figures.

Three more actions answer the same way (worked out from the laps done at that
moment, the same level, dropped rather than said late, "No data yet." with no
update with the car in the last second, `done` false), counting clean laps only
(no in-lap, out-lap, full-course yellow lap, opening lap or lap the game called
invalid; in iRacing, which gives no invalid flag, a lap with the car off the
track does not count, but a cut that stays on it does):

- `pace`: "Last lap 1:49.3. Last five average 1:49.8. Best 1:48.9. Car #12
  ahead is 3 tenths a lap quicker this stint. Class pace: you're 0.3 off the
  fastest." (the class pace in a race, once both have a race pace; ", best lap" when it was, from the second clean lap; "Last
  three average" from three clean laps; ", through the pits", ", invalid" or
  ", not counted" on a lap that does not count; the car ahead only in a race and
  out of the pit lane; "No lap time yet." before the first lap).
- `sectors`: "Last lap sector 1 31.4, 2 tenths off best. Sector 2 38.1, best.
  Sector 3 39.8, 1 tenth off. Ideal lap 1:48.7." (the bests and the ideal lap
  over the clean laps of the session; when the last lap did not count, the lap
  before by number, "Lap 37 sector 1 ...", never an older one: "No clean lap
  since lap 36."; "Sector times not known." when the game gives none, "Sector
  times not known for the last lap." when that lap has none; "No sector times
  yet." before the first lap; "No clean lap yet.").
- `consistency`: "Last five laps within 4 tenths. Sector 2 varies most, 3
  tenths." (fastest to slowest; "Not enough clean laps yet." with fewer than
  three).

`limits` (the track limits, Le Mans Ultimate) answers the same way, from the
state's [`track_limits`](#track_limits) at that moment: "Track limits, 2.5 of
4.", "Track limits, 3 of 4. Next one is a penalty." with one point or less
left, "Track limits, 4 of 4. Penalty reached.", "Track limits not known." when
the game does not say (iRacing, the simulator, zeros), "No data yet." with no
update with the car in the last second (`done` false). Its radio log line has
`figures` `{"points", "limit", "steps", "steps_per_point",
"steps_per_penalty"}` and the tag `limits_key`.

| Request | Answer |
|---|---|
| `{"action": "plan_b"}` | `200 {"ok": true, "done": true, "said": "Plan B locked. Box lap 30."}` (`done` is false when nothing changed: "No Plan B right now.") |
| From another PC | `403` |
| With an `Origin` header that is not this app's own page | `403` (another web site cannot press keys) |
| No body, more than 200 bytes, not JSON, or an unknown action | `400` |
| In Track Guide Mode (`/api/health` `mode` `"track-guide"`) | `voice` as ever. `repeat`: the guide's last line again, `200 {"ok": true, "done": true, "said": "<the line>"}`; before she has said one, `done` false and `said` `""`. Every other action: `200 {"ok": true, "done": false, "said": ""}`; nothing is said, locked or asked of Claude. |

### POST /api/bernie

Ask Bernie (bernie.py): the pit screen's **ASK BERNIE** and **Lock this plan**
buttons. `{"on": ...}` switches it on or off; no page sends it now (the start
window's tick and `--ask-bernie` set it at start). From any page of this app, on this PC or
another (a pit screen on a tablet with `--lan`); never from another web site:
a request with an `Origin` header that does not name the address it was sent
to is refused. At most 200 bytes.

| Request | Answer |
|---|---|
| `{"action": "ask"}` | `200 {"ok": true, "done": true, "said": "We are checking.", "bernie": {...}}`: as the backtick key. A plan for boxing next lap is worked out (Claude's when a key is loaded, its last call failed or not, else the app's own sums; the app's own after "Checking isn't possible right now, here is my data." when Claude takes more than 20 s or its answer is unusable; the app's own, worked out again, without those words, when the car went into the pit lane or took new damage while Claude answered) and said, then "Press lock within 15 seconds to keep this plan." While checking, `done` false ("Checking already."); while a plan is on offer, it locks it as `lock` does; with no fresh data, "No data yet." |
| `{"action": "lock"}` | `200 {"ok": true, "done": true, "said": "Bernie's plan locked. Box next lap.", ...}` ("Box this lap." once the car is on the lap of the stop): the plan on offer is locked like any plan (the state's `guide`, key `"ask"`, name "Bernie's plan") and the pit calls follow it |
| `{"action": "lock"}` with no plan on offer (never asked, lapsed, locked already) | `409 {"ok": false, "error": "no plan on offer", "said": "No plan on offer.", "bernie": {...}}` |
| `{"action": "lock"}` after the plan's box lap has gone by | `409 {"ok": false, "error": "that stop has gone by", "said": "That stop has gone by: ask again.", ...}`: nothing locked, and the engineer says so |
| `{"action": ...}` while switched off | `409 {"ok": false, "error": "Ask Bernie is off", ...}` |
| Any body in Track Guide Mode | `409 {"ok": false, "error": "Track Guide Mode is on: Ask Bernie is off.", "bernie": {...}}`: no check, no lock, and the switch stays off (nothing is saved) |
| `{"on": false}` or `{"on": true}` | `200 {"ok": true, "bernie": {...}}`; saved in `settings.json` (`ask_bernie`, and the start window's tick) for the next start |
| Another web site's `Origin` | `403` |
| No body, more than 200 bytes, not JSON, or anything else | `400` |

`bernie` is the state's [bernie](#bernie) block.

### POST /api/voice

Switch the spoken pit calls, test them, or pick the voice. The body is a JSON
object with any of these fields, together or alone:

| Field | Value | What it does |
|---|---|---|
| `on` | `true` or `false` | Switches the spoken calls (the pit screen's Voice button). Lasts until the app is closed. |
| `test` | `true` | Says "Race engineer voice check. Box this lap." (an urgent line) even if the voice is off, after any change in the same body. |
| `engine` | `"piper"` or `"windows"` | Which voice says the calls. `"piper"` only when the Piper voice is installed (it is in the state's `voice.engines`). |
| `speaker` | `"p254"`, `"p226"`, `"p232"` or `"p228"` | The Piper voice's VCTK speaker (or the one the app is using now, if it was started with another `--voice-speaker`). |
| `speed` | a number from `0.6` to `1.3` | How fast the voice speaks; rounded to 2 places. The Setup page offers 0.75, 0.85 and 1.0; the start window's slider sends any value in the range. |
| `traffic` | `true` or `false` | Switches the traffic calls (traffic.py): faster cars behind, slower classes ahead and the blue flag. Saved in `settings.json` (`traffic_calls`, and the start window's tick) for the next start. The reply has `"traffic"`. |

`engine`, `speaker` and `speed` take effect at once, and are saved in
`settings.json` (next to the logs folder) for the next start: only the fields
sent are written, on top of what was saved before. An option given on the
command line at the next start wins over them. Picking `"piper"` starts the
helper if it is not running.

Every field is checked before anything changes. One bad field and nothing
changes:

| Request | Answer |
|---|---|
| `{"on": false}` | `200 {"ok": true, "on": false, ...}`: `ok` and the [voice status](#voice) |
| `{"engine": "piper", "speaker": "p228"}` | `200`, the status with the new choice |
| `{"speed": 1}` | `200`, the status with `"speed": 1.0` |
| `{"test": true}` | `200`, the status; the test line is queued |
| An empty body, one longer than 200 bytes, or one that is not a JSON object | `400 {"error": "send on, test, engine, speaker or speed"}` |
| Another web site's `Origin` | `403 {"ok": false, "error": "not from another web site"}`: nothing changes (see [Security](#security-names-origins-and-bodies)) |
| An unknown field, for example `{"volume": 5}` | `400 {"error": "unknown field volume"}` |
| `{"on": "yes"}` | `400 {"error": "on must be true or false"}` |
| `{"test": false}` | `400 {"error": "test must be true"}` |
| `{"engine": "auto"}`, or null, a list or an object | `400 {"error": "engine must be piper or windows"}` |
| `{"engine": "piper"}` with no Piper voice installed | `400 {"error": "Piper voice not available: <why>"}` |
| `{"speaker": "p300"}`, or null, a list or an object | `400 {"error": "speaker must be one of p254, p226, p232, p228"}` |
| `{"speed": 2}`, `"0.85"`, `true`, null, NaN or Infinity | `400 {"error": "speed must be a number from 0.6 to 1.3"}` |

`available` is false on anything but Windows (unless the Piper helper is
installed). `last` is the last line given to the voice, as written on screen
(kept even while it is off, cleared when a new session starts).

### The race plan's endpoints

Six addresses serve the race plan and the practice data run: `GET /api/plans`
and `POST /api/plan` `{"use": id}` (Execute Race Plan on Main),
`GET /api/plan`, `GET /api/plan/figures`, `POST /api/plan/spreads`, the rest
of `POST /api/plan` (for scripts: the Race plan page that used them, `/plan`,
is gone and answers `404`) and `POST /api/datarun` (Main's Practice Session).
What they share:

- They run on the request's own thread, never on the update loop's. No answer
  carries a path, a folder or a person's name: the names in them are the
  track, the car **model** and the class.
- The three posts are taken from a tablet too (like `/api/select`), under the
  [same-site rule](#security-names-origins-and-bodies).
- A post must be sent as JSON with a length. In order: not
  `Content-Type: application/json` is `415 {"ok": false, "error": "Send JSON
  (Content-Type: application/json)"}`; no `Content-Length` is `411` ("Content-Length
  needed"); a body over the limit (4096 bytes for `/api/plan/spreads` and
  `/api/plan`, 100 for `/api/datarun`) is `413` ("Too much data"); an empty
  body, one that is not JSON or not a JSON object is `400` ("Send a JSON
  object"). Nothing is ever read as a default. A body over the limit is still
  read and dropped (up to 64 KB), so the page gets the refusal and not a broken
  connection.
- Every refusal is `{"ok": false, "error": "<plain words>"}`, and the page
  shows the words as they are. The words are fixed: what was sent is never
  said back.
- The wrong method gets `405` with an `Allow` header naming the method the
  address takes: `{"ok": false, "error": "Use GET for this address"}` for a
  post to `/api/plan/figures` or `/api/plans`, "Use POST for this address" for a get of
  `/api/plan/spreads` or `/api/datarun`. `/api/plan` takes both. A `PUT`,
  `DELETE` or `PATCH` to any of the five gets the same `405` ("Use GET or POST
  for this address" and `Allow: GET, POST` for `/api/plan`).
- A game is one of `"lmu"`, `"iracing"`, `"sim"`; a kind of tyre one of
  `"dry"`, `"inter"`, `"wet"` (left out: `"dry"`). A track, car or class is a
  short plain name of at most 80 characters: letters, digits, spaces and
  `- _ . ' & ( )` only, and never `..`. Anything else is `400`, for example "The track must be
  a short plain name: letters, digits, spaces and - _ . ' & ( ) only".

### GET /api/plans

Execute Race Plan's list on Main: the plans saved in the start window's Race
Day Brief (`race-plans.json` in the logs folder). It reads; it changes nothing.
While a session is live it lists the plans for this game, track and class
(the track compared with accents and marks off, the class as the live game
names it: "LMP2 (ELMS)" is "LMP2"; every class's while the class is not known
yet); with no session, every saved plan. Newest saved first.

```json
{"ok": true,
 "now": {"game": "lmu", "track": "Example Circuit", "cls": "GT3"},
 "plans": [{"id": "0123456789ab", "name": "ELMS Super 60 Example",
            "summary": "1 stop: box lap 17. Start 100%, ratio 0.92",
            "game": "lmu", "track": "Example Circuit", "car": "Example GT3", "cls": "GT3",
            "saved": "2026-12-22 18:04", "stop_laps": [17], "in_use": true}],
 "in_use": "0123456789ab", "problem": null}
```

| Key | Type | Meaning |
|---|---|---|
| `now` | object or null | The session the list is for; null before a session (every plan listed). `cls` null while the class is not known. |
| `plans` | list | The saved plans listed: `id` (12 hex digits), `name`, `summary` (its stops and start in a line), the game, track, car model and class it was made for, `saved` (local time), `stop_laps`, and `in_use` (it is the race plan now) |
| `in_use` | string or null | The id of the saved plan that is the race plan now; null with none, or a race plan not picked from the saved plans |
| `problem` | string or null | Plain words when the saved plans file cannot be read ("The saved plans file is damaged ...", "... from a newer version ...") or "Logs are off: there are no saved plans."; `plans` is then empty |

How many plans this list would have now is in the state as `saved_plans`
(see [Top-level keys](#top-level-keys)): Main shows its **Execute Race Plan**
button only when that is 1 or more.

### GET /api/plan

The session under way, the cars measured and the race plan in use, for a
script. It reads; it changes nothing.

```json
{"ok": true,
 "now": {"game": "lmu", "track": "Example Circuit", "car": "Example GT3",
         "cls": "GT3", "kind": "dry", "live": true,
         "sessions": {"60": "2026-12-20", "90": null}},
 "book": [{"game": "lmu", "track": "Example Circuit", "car": "Example GT3",
           "cls": "GT3", "kind": "dry", "at": "2026-12-20", "runs": 1,
           "car_known": true, "track_temp_c": 31.0, "air_temp_c": 22.0,
           "sessions": {"60": "2026-12-20", "90": null}}],
 "saved": null,
 "team": false,
 "book_problem": null}
```

| Key | Type | Meaning |
|---|---|---|
| `now` | object or null | The session under way: the game, the track, the car model (null when the game does not give it), the class, and the kind of tyre fitted. `live` is false once the game has gone: it is then the last session seen. `sessions`: the practice data run sessions completed for this game, track, car model (else class) and kind of tyre, as in `book` (both null when there is no entry); `sessions` is itself null with no car book (logs off) or when the game, the track or the car (model and class) is not known, and nothing is said about the sessions. Null before any session. |
| `book` | list | The cars measured in practice data runs (the car book, `logs\car-book.json`), newest first: `game`, `track`, `car`, `cls`, `kind`, `at` (the day of the last run, `YYYY-MM-DD`), `runs` (how many runs went into the entry), `car_known` (false when the car model was not known and the entry is kept under its class: `car` is then the class), `sessions`: `{"60": date or null, "90": date or null}`, the day each of the two practice data run sessions was last completed by its plan (the stop made and the second stint driven to the end; a run ended early leaves it as it was). `starts` (only when known): how each kind's start was loaded, `{"60": {"fill": "light", "full_called" or "full_driver", "ratio": the ratio the car read out of the garage, "ratio2": after the stop, "at": the day}}`, so whether a full 60 counts stays decidable. `track_temp_c` and `air_temp_c` (°C, the mean over the last run's counted laps; null when the game gave none). Every entry is kept for good. Empty with logs off. |
| `saved` | object or null | The race plan in use, as [POST /api/plan](#post-apiplan) keeps it; null with none. |
| `team` | bool | Team drivers are set: the plans are for one driver for now, and the page says so. |
| `book_problem` | string or null | Plain words when the car book's file could not be used, else null: "The car book was damaged: put aside as car-book.bad.json, a new one begun.", "The car book is from another version: put aside as ...", "... and could not be put aside: nothing is saved to it." or "The car book could not be read: nothing is saved to it for now." Only the name of the file put aside, never a path. |

### GET /api/plan/figures

`GET /api/plan/figures?game=lmu&track=Example%20Circuit&car=Example%20GT3&cls=GT3&kind=dry`

The figures a race is planned on for this car at this track. Every one of the
sixteen names is always there:

```json
{"ok": true, "known": true,
 "measured": {"at": "2026-12-20", "runs": 1, "track_temp_c": 31.0, "air_temp_c": 22.0},
 "practice_required": false,
 "fig": {"lap_s":           {"v": 104.2, "from": "measured", "n": 22,   "at": "2026-12-20"},
         "capacity_l":      {"v": 100.0, "from": "game",     "n": null, "at": "2026-12-20"},
         "wear_per_lap":    {"v": null,  "from": "assumed",  "n": null, "at": null},
         "fade_s_per_lap":  {"v": 0.03,  "from": "assumed",  "n": null, "at": null},
         "pit_lane_loss_s": {"v": 32.0,  "from": "assumed",  "n": null, "at": null}}}
```

(five of the sixteen shown.) `known`: the car book has this car at this track
on this kind of tyre. `measured`: that entry in short (the day of the last run,
how many runs, and the mean track and air temperature of its counted laps, °C,
null when not known), else null. `practice_required`: no practice data is
stored for this car at this track at all (no car book entry on any kind of
tyre, and no practice or test day session in the lap logs at this track in
this class with 3 clean laps or more); the page then says "Practice Track Data
Required". Both are worked out without the game running.

| Name | Unit | Assumed value |
|---|---|---|
| `lap_s` | s | none |
| `fuel_per_lap` | L a lap | none |
| `energy_per_lap` | % a lap | none (a car without virtual energy has none) |
| `fuel_ratio_lap` | L per 1% of energy | none |
| `fuel_ratio_max` | the top of the fuel ratio menu | 1.20 |
| `capacity_l` | L | none |
| `wear_per_lap` | % of tread a lap, the worst tyre | none |
| `tyre_limit_pct` | % of tread left | 25 |
| `fade_s_per_lap` | s a lap, for each lap on the set | 0.03 |
| `fuel_s_per_l` | s a lap for each litre carried | 0.02 |
| `cold_tyre_s` | s lost on the out-lap of a new set | 1.5 |
| `pit_lane_loss_s` | s | 32 |
| `stationary_s` | s, the fuel hose on and off (only when fuel goes in) | 8 |
| `refuel_l_per_s` | L/s | 2.2 |
| `energy_pct_per_s` | %/s | 2.5 |
| `tyre_change_s` | s, four new tyres | 18 |

Each figure is `{"v", "from", "n", "at"}`:

| Key | Meaning |
|---|---|
| `v` | The value; null when it is not known and nothing is assumed. |
| `from` | `"typed"` (only in [POST /api/plan/spreads](#post-apiplanspreads)' answer), `"measured"` (a practice data run in this car here; for `pit_lane_loss_s` also the player's own stops at this track), `"game"` (the game's own figure: its pit timing, the tank, the top of the ratio menu), `"history"` (earlier sessions at this track in this class on this kind of tyre; for the pit lane, other cars' stops here, timed live or learnt from the game's results files) or `"assumed"`. |
| `n` | What a measured or history figure rests on: laps, or stops for the pit figures. Null otherwise. |
| `at` | The day it was measured (`YYYY-MM-DD`), or null. |

They are layered best first: the car book's entry (the class stands in for a
car model that is not known); when the car and track are those of the live
session, the game's own pit figures, tank and top of the ratio, and the pit
lane as the engineer plans with it; earlier sessions' lap logs; else assumed.
A data run keeps the lap time a litre costs (`fuel_s_per_l`) and the tyre fade
(`fade_s_per_lap`) in the car book only when its laps pin them down (a small
enough give or take); otherwise the book keeps what an earlier run measured,
else those two stay assumed (0.02 and 0.03).
The car book keeps the fuel and energy a lap and the tyre wear at 1x (divided
by the multiplier its run was driven at, read from Le Mans Ultimate's
`/rest/sessions`). They are given here at the live session's multipliers when
the car and track are the live session's and the game says them, else as they
were driven (an entry from before is 1x). The answer's shape is unchanged.
A value left empty (`car=`) is not known. With no `game`, `track`, `car` and
`cls` at all, the live session's car is used.

| Request | Answer |
|---|---|
| A name that is not one of the five, or one given twice | `400 {"ok": false, "error": "Ask with game, track, car, cls and kind only, each once"}` |
| `game=rf2` | `400`, "The game must be one of lmu, iracing, sim" |
| `kind=slick` | `400`, "The kind of tyre must be one of dry, inter, wet" |
| A name with other characters, or over 80 | `400`, "The track must be a short plain name: ..." |
| More than 4096 characters after the `?` | `414 {"ok": false, "error": "The question is too long"}` |

### POST /api/plan/spreads

The pit spreads for a race, quickest first. It works the sums out and changes
nothing, on disk or in the app.

```json
{"game": "lmu", "track": "Example Circuit", "car": "Example GT3", "cls": "GT3",
 "kind": "dry", "race": {"laps": 61}, "typed": {"lap_s": 104.0},
 "tyre_sets": null, "formation_laps": 0}
```

| Field | Value | Meaning |
|---|---|---|
| `game`, `track`, `car`, `cls`, `kind` | as in [GET /api/plan/figures](#get-apiplanfigures); each may be left out | Whose figures to plan on |
| `race` | `{"laps": n}` (a whole number, 1 to 5000) or `{"minutes": n}` (1 to 6000) | The race length. Needed. |
| `typed` | `{name: number}`, names from the figures' table | Figures typed over what was found. One outside what the figure can be is not used: the figure found stays, and its `from` is not `"typed"`. |
| `tyre_sets` | a whole number 1 to 99, or null | The sets for the race, the set the car starts on counted; null (or left out) for no limit |
| `formation_laps` | 0 or 1 | A formation lap driven on the starting load (left out: 0) |

The answer:

```json
{"ok": true, "race_laps": 61, "timed": false, "extra_laps": 2, "fig": {"...": "the figures used"},
 "spreads": [
  {"key": "long_first", "name": "Long first",
   "idea": "Full stints from the start, then one short stint to the finish.",
   "start": {"energy_pct": 100, "energy_laps": 33.8, "fuel_ratio": 0.84,
             "fuel_l": 84.0, "fuel_laps": 34.3},
   "stints": [{"laps": 33, "tyres": "new", "tyre_laps_at_end": 33.0},
              {"laps": 28, "tyres": "new", "tyre_laps_at_end": 28.0}],
   "stops": [{"lap": 33, "in_laps": 33.0, "add_l": 69.9, "energy_to_pct": 87,
              "new_tyres": true, "est_stop_s": 90, "fuel_ratio": 0.84,
              "fuel_after_l": 73.1, "swap_to": null, "swap_extra_s": null,
              "compound": null, "compound_name": null, "compound_change": false,
              "energy_laps": 29.4}],
   "stop_laps": [33], "new_tyres": [true], "stop_count": 1, "tyre_sets_used": 2,
   "pit_time_s": 89.8, "track_time_s": 80.1, "total_s": 169.9, "vs_best_s": 0.0,
   "warnings": ["No tyre wear figure yet: the wear limit is not checked."]}]}
```

| Key | Meaning |
|---|---|
| `race_laps` | The laps planned. For a race in minutes: the laps a car alone does in the time, `floor(minutes x 60 / lap_s) + 1`. |
| `timed` | The race was given in minutes (`race_laps` is then a guess until it is run). It changes no spread: every spread, laps or minutes, has the room in `extra_laps`. |
| `extra_laps` | `raceplan.EXTRA_LAPS` (2): every spread, whether the race was given in laps or minutes, also fits the race up to this many laps longer, from the same start load and with the same stop laps, the last stint taking the extra laps (and still 0.3 lap inside its load). The last stint is never longer than a full load less this many laps; the stints that end at a stop are not cut short for it (Short first's first stint grows by a lap or two instead). The times listed are for `race_laps`. |
| `fig` | The figures used, as in [GET /api/plan/figures](#get-apiplanfigures), with what was typed marked `"typed"`. |
| `spreads` | The spreads, quickest first; those that run a set of tyres below the wear limit come last. Empty when there is no fuel use or tank size to plan on, or nothing fits. No stint is planned to the very edge of a load: each keeps 0.3 lap in hand over its reserve or margin (the start load too), and no stop is planned before the end of lap 3. "One more stop" is listed only when it comes within 30 s of the quickest. No spread counts on a cheap stop under a yellow. |

Each spread:

| Key | Meaning |
|---|---|
| `key`, `name` | `"long_first"` "Long first", `"short_first"` "Short first", `"even"` "Even split", `"tyres"` "Tyre life", `"even_more"` "One more stop", `"no_stop"` "No stop" |
| `idea` | One line in plain words |
| `start` | What to set in the garage. A car with virtual energy: `energy_pct` (whole percent), `energy_laps`, `fuel_ratio` and `fuel_l` (energy % x ratio, as the game shows it), `fuel_laps`. A car without: `fuel_l` (up to the next 0.1 L) and `fuel_laps`, the other three null. |
| `stints` | One for each stint: `laps`, `tyres` (`"new"` or `"kept"` at the stint's start; the first is `"new"`), `tyre_laps_at_end` (the age of the set when the stint ends) |
| `stops` | One for each stop, a stop object as in [plans](#plans) with `energy_laps` added (the laps the energy target reaches): `lap` (the stop is at the end of it), `add_l` (the litres to set, as the driver sets them: up to the next 0.1 L, never more than the tank has room for), `energy_to_pct`, `fuel_ratio`, `new_tyres`, `est_stop_s` (time lost at the stop, pit lane included) |
| `stop_laps`, `new_tyres` | The stop laps and the tyre choice at each, as lists: what [POST /api/plan](#post-apiplan) keeps |
| `stop_count`, `tyre_sets_used` | Stops, and sets of tyres used (the set the car starts on counted) |
| `pit_time_s` | Every stop's pit lane and time stood still, added up |
| `track_time_s` | Time lost on track against a car that never ages a tyre or carries fuel: tyre age, cold tyres and fuel carried |
| `total_s`, `vs_best_s` | The two added up, and how much slower than the quickest spread listed (0 for the quickest) |
| `warnings` | Plain words: "Needs 5 sets of tyres, you have 4.", "A set of tyres is run below the wear limit.", "No tyre wear figure yet: the wear limit is not checked." |

| Request | Answer |
|---|---|
| A race in minutes with no lap time in the figures | `409 {"ok": false, "error": "A race in minutes needs a lap time: type one in, or do a practice data run"}` |
| A race in minutes that comes to more than 5000 laps | `409`, "That race is too long to plan" |
| A field that is not one of the nine | `400`, "Unknown field: send game, track, car, cls, kind, race, typed, tyre_sets, formation_laps" |
| No `race`, or one that is not laps or minutes alone | `400`, `Give the race length as "race": {"laps": 94} or {"minutes": 60}` |
| `{"race": {"laps": 0}}`, `94.5`, `true` | `400`, "The race length is a whole number of laps, 1 to 5000" |
| `{"race": {"minutes": 7000}}` | `400`, "The race length is 1 to 6000 minutes" |
| `typed` that is not an object, or a name that is not a figure | `400`, "The typed figures must be numbers by the names of the figures" |
| A typed value that is not a number | `400`, "A typed figure is not a number" |
| `"tyre_sets": 0`, `100`, `2.5` | `400`, "Tyre sets: a whole number from 1 to 99, or null for no limit" |
| `"formation_laps": 2` | `400`, "The formation lap is 0 or 1" |

### POST /api/plan

Makes a saved plan the race plan, keeps one of the spreads as the race plan,
or clears it.

`{"use": "<id>"}` (Execute Race Plan on Main) takes the saved plan with this
id from the Race Day Brief's saved plans and makes it the race plan: written to
`race-plan.json` as the race follows it, with its own name (`title`), its id
(`plan_id`), the conditions it was made for (`kind`) and the dry tyre's name
(`tyre_name`); its stop laps; new tyres at each stop that changes any tyre
(`new_tyres` true), with the corners each stop changes (`tyre_corners`: one
list a stop in FL FR RL RR order, `[]` for none, all four for a new set) and
each corner's wear a lap with the multiplier in (`corner_wear`, FL FR RL RR),
for a plan made on each corner's wear; its start load as
its brief works it out; its race length, tyre sets and formation laps; and its
figures with the race's multipliers in. In practice, qualifying and warm-up its
brief then shows on Main and Bernie says it (each `use` says it again: see
[race_brief](#race_brief)). The answer is `200 {"ok": true, "saved": <the plan
as kept>, "brief": <its brief, as race_brief without the session keys, or
null>}`.

| `{"use": ...}` refused | Answer |
|---|---|
| Not 12 hex digits | `400`, `Send {"use": "<saved plan id>"}: the id is 12 letters and digits` |
| Logs are off | `409`, "Logs are off: the race plan cannot be kept." |
| The saved plans file cannot be read (damaged, newer, too big) | `409`, in plain words |
| No saved plan with this id | `404`, "That saved plan is not there any more: pick another." |
| A session is live and the plan is for another game, track or class | `409`, "This plan is for LMP2, not this session." (the class, the track, or "another game") |
| The file could not be written | `500`, "The race plan could not be saved: nothing changed" |

`{"plan": {...}}` keeps the plan in `race-plan.json` in the logs folder and
hands it to the session under way: a race at the plan's game and track, in its
class when it has one, takes it up at the next update (the car is not
compared). `{"clear": true}` forgets
it in both. The answer is `200 {"ok": true, "saved": <the plan as kept>}`, or
`"saved": null` after a clear.

The plan the page sends, and the plan as kept:

```json
{"v": 1, "saved": "2026-12-20 18:04",
 "game": "lmu", "track": "Example Circuit", "car": "Example GT3", "cls": "GT3",
 "race": {"laps": 61, "formation_laps": 0},
 "shape": "long_first", "name": "Long first",
 "stop_laps": [33], "new_tyres": [true],
 "start": {"energy_pct": 100, "energy_laps": 33.8, "fuel_ratio": 0.84,
           "fuel_l": 84.0, "fuel_laps": 34.3},
 "fig": {"lap_s": 104.2, "fuel_per_lap": 2.45, "energy_per_lap": 2.96}}
```

| Key | Meaning |
|---|---|
| `v`, `saved` | Written by the app: the file's version (1) and when it was kept (local time). The page need not send them; a `v` that is not 1 is refused. |
| `game`, `track` | The game and track the plan is for. Both needed. |
| `car`, `cls` | The car model and class it was worked out for (shown, not compared) |
| `race` | `laps` (a whole number) or `minutes` (one of them), with `formation_laps`, and `tyre_sets` (a whole number) only when the sets are limited: no limit is no `tyre_sets` key at all (null, like any value that is not a number in its range, is refused) |
| `shape`, `name` | The spread's `key` and `name` |
| `title`, `plan_id`, `kind`, `tyre_name` | Optional, a saved plan's (`use` sets them): its own name (a short plain name, said and shown in place of the shape's), its id in the saved plans (12 hex digits), `"dry"` or `"wet"`, and the dry tyre's name. Each is kept exactly as sent or refused (`400`, "The plan's title is not one it can keep"). |
| `stop_laps` | The stop laps, in order (empty for "No stop") |
| `new_tyres` | The tyre choice at each stop: true, false or null, one a stop |
| `start` | The spread's `start`, to show again |
| `fig` | The figures it was worked out from, as plain numbers by name (`{name: number}`) |

| Request | Answer |
|---|---|
| Not exactly one of `{"use": ...}`, `{"plan": ...}` or `{"clear": ...}` | `400`, `Send {"use": "<saved plan id>"}, {"plan": {...}} or {"clear": true}` |
| `{"clear": false}` | `400`, "clear must be true" |
| A plan with a field that is not in the table | `400`, "Unknown field in the plan" |
| No known shape, no race length, or stop laps out of order | `400`, "That is not a race plan: it needs a known shape, a race length, and stop laps in order" |
| No game or no track | `400`, "A race plan needs the game and the track it is for: join a session in the game first" |
| A name that is not its shape's, a number out of its range, a tyre choice that is not true, false or null | `400`, in plain words ("The plan's name is not its shape's name", "A number in the plan's fig is not a number in its range", "The tyre choices must be true, false or null, one a stop", ...) |
| A `v` that is not 1, or a `saved` that is not a time | `400`, "The plan is from another version" / "The plan's saved time is not a time" |
| A race in laps with a stop on or after its last lap | `400`, "Every stop lap must come before the race's last lap" |
| A formation lap that is not 0 or 1 | `400`, "The formation lap is 0 or 1" |
| Any JSON body in Track Guide Mode | `409 {"ok": false, "error": "Track Guide Mode is on: no race plan. Pick Race engineer in the start window to use one."}`: no plan is kept, picked or cleared |
| Logs are off (`--no-log`) | `409 {"ok": false, "error": "Logs are off: the race plan cannot be kept."}` |
| The file could not be written, or removed | `500`, "The race plan could not be saved: nothing changed" / "The race plan could not be cleared: nothing changed" |

A clear with logs off is `200`: the plan in the app's memory is forgotten.

### POST /api/datarun

Starts or stops the practice data run in the session under way. The body is
exactly `{"on": true}` or `{"on": false}`, with an optional `"minutes"`: `60`
or `90`, a whole number, the session length chosen on Main's **Practice
Session** button. It is also the kind of run: `60` starts light and fills to
100% at the stop, `90` starts full and tops up to 100% (see
[data_run](#data_run)). The run is planned on that length, counted from when
the car first leaves the pits (time in the garage before that does not
count); when the game's clock shows less time left the clock wins, and with no
clock it takes the place of the 60 minutes a run without a clock is planned on.
It is kept by that run only, never saved. Without `"minutes"` (the Race plan
page's button) the run is planned on the game's clock, as before, and is the
90 kind when the clock shows 75 minutes or more at the run's start (a minute
less is allowed for the moment since the press), else the 60 kind. `"minutes"` with `{"on": false}` changes nothing. `{"on": true}` with
a run that is done starts a new one (the answer can still show the old run
done for a moment: the next state has the new one).

| Request | Answer |
|---|---|
| `{"on": true}` or `{"on": true, "minutes": 60}` (or `90`) in a practice session | `200 {"ok": true, "data_run": {...}}`: the state's [data_run](#data_run) as it now stands. The app waits up to a second for the update loop to take the change up, so the answer shows the run started. |
| `{"on": false}` | `200 {"ok": true, "data_run": null}`. Always done: with no run on there is nothing to stop. |
| `{"on": true}` with no session on the screens | `409 {"ok": false, "data_run": null, "error": "No session yet: join a practice session in the game, then start the data run."}` |
| `{"on": true}` in a race or qualifying | `409`, "A data run is for a practice session: it cannot be started in a race or qualifying." |
| Any JSON body in Track Guide Mode | `409`, "Track Guide Mode is on: no practice data run. Pick Race engineer in the start window for one." Nothing starts or stops. |
| Anything but exactly one `on` that is true or false, and at most `minutes` beside it | `400 {"ok": false, "data_run": ..., "error": "Send {\"on\": true} or {\"on\": false}"}` |
| `minutes` other than the whole number 60 or 90 (`45`, `"60"`, `60.0`, `true`, `null`) | `400`, "The minutes must be 60 or 90" |
| A body over 100 bytes | `413`, "Too much data" |
| Something broke | `500`, "Something went wrong (ExceptionName)" |

Every refusal carries `data_run` as it stands, so the page can draw it.

## The /api/state JSON

### A real example, mid-race

From the run described at the top: lap 9 of a 40-minute simulated race, Plan A
locked. `cars` is cut to three of twenty rows, `incidents` to one of five,
`hot_spots` to one of two. This example was taken before stops carried `rejoin`,
`swap_to` and `swap_extra_s`, plans and the guide carried `drivers` and
`drivers_note`, the guide carried `stops`, `pit_times` carried the driver swap
keys, the state carried `undercut`, `team` and `fastest_sector`, `session`
carried `race`, `player` carried `best_sectors`, and each side of `rivals`
carried `laps_apart`. Each of those is described in its section below
([plans](#plans), with an example of `rejoin`; [guide](#guide);
[pit_times](#pit_times); [team](#team); [undercut](#undercut);
[session](#session); [player](#player); [rivals](#rivals)). In a solo race
`swap_to`, `swap_extra_s`, `drivers`, `drivers_note` and `team` are null. It
also predates the weather: the state's `weather`, `compounds` and `crossover`,
every car's `compound` keys, `player.burn_from`, the tyres' `wear_key`,
`wear_from` and `wear_by_condition`, and the plans' and stops' tyre-change keys
([weather](#weather), [compounds](#compounds), [crossover](#crossover),
[cars](#cars), [tyres](#tyres), [plans](#plans)). Without `--weather` the
simulator gives no weather, so `weather` is null and `crossover` says `"none"`.
It predates your own hits too: the state's `incident` and `damage` (null in a
clean race), the tyres' `rate_since_hit` and `uneven_pct`, and the call's
`rechecking` and `checked_incident` (both null here)
([incident and damage](#incident-and-damage), [tyres](#tyres), [call](#call)).

```json
{
  "session": {
    "elapsed_s": 846.0,
    "time_left_s": 1554.0,
    "flag": "green",
    "yellow_sectors": [false, false, false],
    "finished": false,
    "full_course_yellow": null,
    "track": "Demo Circuit",
    "track_rev": 0
  },
  "player": {
    "id": 2,
    "lap": 9,
    "laps_done": 8,
    "finished": false,
    "stopped_early": false,
    "race_laps": 24,
    "place": 3,
    "class_place": 3,
    "cls": "Hypercar",
    "in_pit": false,
    "fuel_l": 60.4,
    "fuel_capacity_l": 90.0,
    "energy_pct": 40.6,
    "fuel_per_lap": 3.69,
    "fuel_last_lap": 3.69,
    "energy_per_lap": 7.39,
    "burn_provisional": false,
    "burn_laps": 5,
    "avg_lap_s": 105.867,
    "avg_lap_from": "laps",
    "last_lap_s": 104.135,
    "best_lap_s": 104.135,
    "laps_left": 5.5,
    "laps_left_fuel": 16.35,
    "laps_left_energy": 5.5,
    "limiting": "energy",
    "laps_to_finish": 15.99,
    "fuel_to_finish_l": 59.04,
    "fuel_delta_l": 1.32,
    "margin_laps": -10.49,
    "status": "short",
    "pit_in_laps": 5,
    "stops_needed": 1,
    "fuel_to_add_l": 0.53,
    "advice": "Pit within 5 laps (energy limited).",
    "ratio_mode": false,
    "ratio_measured": null,
    "ratio_recommended": null,
    "ratio_set": null,
    "energy_target_set_pct": null,
    "ratio_status": null,
    "ratio_laps_short": null,
    "ratio_extra_l": null,
    "ratio_capped": null,
    "ratio_advice": null,
    "menu_fuel_mode": false,
    "menu_fuel_set": null,
    "menu_fuel_set_l": null,
    "menu_fuel_add": null,
    "menu_fuel_unit": null,
    "menu_fuel_need_l": null,
    "menu_fuel_rec": null,
    "menu_fuel_rec_l": null,
    "menu_fuel_rec_shown": null,
    "menu_fuel_rec_laps": null,
    "menu_fuel_status": null,
    "menu_fuel_short_l": null,
    "menu_fuel_extra_l": null,
    "menu_fuel_capped": null,
    "menu_fuel_ticked": null,
    "menu_fuel_advice": null
  },
  "tyres": {
    "wheels": ["FL", "FR", "RL", "RR"],
    "tread_pct": [84.6, 87.1, 90.0, 90.3],
    "wear_per_lap": [1.92, 1.61, 1.24, 1.21],
    "failed": [],
    "punctured": [],
    "puncture_by": {},
    "pressure_kpa": [181.4, 182.0, 171.6, 172.3],
    "worst_wheel": "FL",
    "laps_left": 31.0,
    "threshold_pct": 25.0,
    "set_laps": 8,
    "sets_used": 1,
    "sets_left": 3,
    "new_tyres_left": null,
    "allocation": 4
  },
  "tyre_compound": "Medium",
  "rivals": {
    "ahead": {"number": "5", "driver": "Devereux", "gap_s": 0.9, "closing_s_per_lap": 0.48,
              "stop_in_lap": null, "gap_from": "estimate", "pit_stops": 0, "in_pit": false},
    "behind": {"number": "28", "driver": "Brandt", "gap_s": 5.4, "closing_s_per_lap": -1.57,
               "stop_in_lap": null, "gap_from": "estimate", "pit_stops": 0, "in_pit": false}
  },
  "cars": [
    {
      "id": 1, "place": 1, "class_place": 1, "cls": "Hypercar", "number": "14", "driver": "Lindqvist",
      "laps": 8, "frac": 0.133, "x": 474.5, "y": 362.0, "speed_kph": 213, "in_pit": false, "pit_stops": 0,
      "last_lap_s": 103.684, "best_lap_s": 103.517, "sectors": [32.2, 34.9, 36.6], "sector_flags": ["", "", ""],
      "gap_laps": 0, "gap_s": 0.0, "int_laps": 0, "int_s": 0.0, "gap_from": "estimate", "int_from": "estimate"
    },
    {
      "id": 4, "place": 2, "class_place": 2, "cls": "Hypercar", "number": "5", "driver": "Devereux",
      "laps": 8, "frac": 0.0162, "x": 1006.9, "y": 54.7, "speed_kph": 177, "in_pit": false, "pit_stops": 0,
      "last_lap_s": 104.556, "best_lap_s": 104.238, "sectors": [32.4, 35.2, 36.9], "sector_flags": ["", "", ""],
      "gap_laps": 0, "gap_s": 11.7, "int_laps": 0, "int_s": 11.7, "gap_from": "estimate", "int_from": "estimate"
    },
    {
      "id": 2, "place": 3, "class_place": 3, "cls": "Hypercar", "number": "94", "driver": "You",
      "laps": 8, "frac": 0.0086, "x": 1039.7, "y": 30.8, "speed_kph": 162, "in_pit": false, "pit_stops": 0,
      "last_lap_s": 104.135, "best_lap_s": 104.135, "sectors": [32.3, 35.1, 36.8], "sector_flags": ["pb", "pb", "pb"],
      "gap_laps": 0, "gap_s": 12.5, "int_laps": 0, "int_s": 0.9, "gap_from": "estimate", "int_from": "estimate"
    }
  ],
  "incidents": [
    {
      "n": 5, "t": 817.0, "lap": 8, "car_id": 5, "number": "11", "driver": "Nakagawa", "cls": "Hypercar",
      "frac": 0.6978, "x": -106.7, "y": -346.0, "sector": 3, "duration_s": 26.0, "open": false
    }
  ],
  "incident_count": 5,
  "hot_spots": [
    {"count": 2, "frac": 0.5086, "x": -1051.7, "y": -208.2, "sector": 2}
  ],
  "plans": [
    {
      "key": "long",
      "name": "Run long",
      "idea": "Stay out as long as the car allows, then full stints.",
      "stops": [
        {"lap": 13, "in_laps": 5.0, "add_l": 4.2, "energy_to_pct": 92, "new_tyres": false, "est_stop_s": 67,
       "fuel_ratio": null, "fuel_after_l": null}
      ],
      "stop_count": 1,
      "save_pct": 0.0,
      "est_time_cost_s": 67.4,
      "tyre_risk": false,
      "tyre_sets_used": 0,
      "end_tread_pct": 53.8,
      "min_tread_pct": 53.8,
      "for_tyres": false,
      "id": "A",
      "vs_best_s": 0.0
    },
    {
      "key": "now",
      "name": "Pit now",
      "idea": "Stop at the end of this lap.",
      "stops": [
        {"lap": 9, "in_laps": 1.0, "add_l": 0.0, "energy_to_pct": 100, "new_tyres": false, "est_stop_s": 59,
         "fuel_ratio": null, "fuel_after_l": null},
        {"lap": 22, "in_laps": 13.0, "add_l": 4.2, "energy_to_pct": 26, "new_tyres": false, "est_stop_s": 42,
         "fuel_ratio": null, "fuel_after_l": null}
      ],
      "stop_count": 2,
      "save_pct": 0.0,
      "est_time_cost_s": 100.6,
      "tyre_risk": false,
      "tyre_sets_used": 0,
      "end_tread_pct": 53.8,
      "min_tread_pct": 53.8,
      "for_tyres": false,
      "wait_costs_s": 2.9,
      "id": "B",
      "vs_best_s": 33.2
    },
    {
      "key": "tyres",
      "name": "Fresh tyres early",
      "idea": "Same stops as running long, but take new tyres at the next one for pace.",
      "stops": [
        {"lap": 13, "in_laps": 5.0, "add_l": 4.2, "energy_to_pct": 92, "new_tyres": true, "est_stop_s": 85,
         "fuel_ratio": null, "fuel_after_l": null}
      ],
      "stop_count": 1,
      "save_pct": 0.0,
      "est_time_cost_s": 85.4,
      "tyre_risk": false,
      "tyre_sets_used": 1,
      "end_tread_pct": 78.9,
      "min_tread_pct": 75.0,
      "for_tyres": false,
      "id": "C",
      "vs_best_s": 18.0
    }
  ],
  "guide": {
    "key": "long",
    "name": "Run long",
    "phase": "run",
    "headline": "Box in 4 laps",
    "sub": "Pit at the end of lap 13.",
    "stop_lap": 13,
    "laps_until": 4,
    "take": {"lap": 13, "in_laps": 5.0, "add_l": 4.2, "energy_to_pct": 92, "new_tyres": false, "est_stop_s": 67,
       "fuel_ratio": null, "fuel_after_l": null},
    "then": [],
    "stop_count": 1,
    "tyre_risk": false,
    "warning": null,
    "alt": null,
    "save": null
  },
  "pit_times": {
    "source": "assumed",
    "refuel_l_per_s": 2.2,
    "energy_pct_per_s": 2.5,
    "tyre_change_s": 18.0,
    "stationary_s": 8.0,
    "pit_lane_loss_s": 32.0,
    "pit_lane_loss_source": "assumed",
    "menu_stop_s": null
  },
  "call": {
    "source": "calculated",
    "note": "Claude link switched off",
    "recommended": "A",
    "headline": "Plan A: Run long.",
    "plans": [
      {"id": "A", "verdict": "recommended", "reason": "Lowest estimated time cost."},
      {"id": "B", "verdict": "viable", "reason": "About 33 s slower on estimate."},
      {"id": "C", "verdict": "viable", "reason": "About 18 s slower on estimate."}
    ],
    "watch": "",
    "thinking": false
  },
  "claude_status": "Claude link switched off",
  "next_stop": {
    "source": "locked",
    "plan_id": null,
    "plan_name": "Run long",
    "phase": "run",
    "lap": 13,
    "laps_until": 4,
    "take": {"lap": 13, "in_laps": 5.0, "add_l": 4.2, "energy_to_pct": 92, "new_tyres": false, "est_stop_s": 67,
       "fuel_ratio": null, "fuel_after_l": null},
    "then": [],
    "stop_count": 1,
    "tyre_risk": false,
    "warning": null,
    "save": null,
    "in_pit": false,
    "setup": {"fuel": "Energy 92% · Fuel +4 L", "tyres": "Keep These Tyres",
              "words": "Energy to 92 percent. Fuel, 4 litres. Keep These Tyres."},
    "countdown": {"head": "BOX IN 4 LAPS", "laps_until": 4, "stop_lap": 13, "came_in_from": null,
                  "fuel": "Energy 92% · Fuel +4 L", "tyres": "Keep These Tyres", "repair": false,
                  "words": "Box in 4 laps. Energy to 92 percent. Fuel, 4 litres. Keep These Tyres."}
  },
  "server_time": 1797046087.9713619,
  "voice": {"on": false, "available": true, "last": null, "engine": "windows", "speaker": "p254",
            "speed": 0.85, "engines": ["windows"], "helper": "missing", "fallback": null,
            "piper_problem": "the Piper voice is not installed"},
  "claude": {"installed": false, "sdk_version": null, "credential": null, "status": "off",
             "model": "claude-opus-5-5", "last_error": null, "text": "Off (--no-claude)"}
}
```

In this example energy, not fuel, is the limit: `fuel_delta_l` is positive (fuel
alone would last) but `status` is `"short"` because `laps_left_energy` is 5.5 with
16 laps to go.

### A real example, after the finish

The same race 30 seconds after the flag (only the parts that change):

```json
{
  "session": {"elapsed_s": 2400.0, "time_left_s": 0.0, "flag": "finish",
              "yellow_sectors": [false, false, false], "finished": true, "full_course_yellow": null,
              "track": "Demo Circuit", "track_rev": 0},
  "player": {
    "id": 2, "lap": 22, "laps_done": 22, "finished": true, "stopped_early": false, "race_laps": 22,
    "place": 2, "class_place": 2, "cls": "Hypercar", "in_pit": false,
    "fuel_l": 11.7, "fuel_capacity_l": 90.0, "energy_pct": 23.0,
    "fuel_per_lap": 3.7, "fuel_last_lap": 3.71, "energy_per_lap": 7.41,
    "burn_provisional": false, "burn_laps": 5, "avg_lap_s": 104.809, "avg_lap_from": "laps",
    "last_lap_s": 104.437, "best_lap_s": 104.135,
    "laps_left": 3.1, "laps_left_fuel": 3.17, "laps_left_energy": 3.1, "limiting": "energy",
    "laps_to_finish": 0.0, "fuel_to_finish_l": 0.0, "fuel_delta_l": 11.73, "margin_laps": 3.1,
    "status": "finished", "pit_in_laps": null, "stops_needed": null, "fuel_to_add_l": null,
    "advice": "Finished: 22 laps. Fuel, energy and tyres are as the car crossed the line."
  },
  "plans": [],
  "guide": null,
  "call": {"source": "calculated", "note": "Claude link switched off", "recommended": null,
           "headline": "Finished: 22 laps.", "plans": [], "watch": "", "thinking": false},
  "next_stop": {"source": null, "plan_id": null, "plan_name": null, "phase": "none", "lap": null,
                "laps_until": null, "take": null, "then": [], "stop_count": null, "tyre_risk": null,
                "warning": null, "save": null, "in_pit": false},
  "voice": {"on": false, "available": true, "last": "Box, box. Box this lap.", "engine": "windows", ...}
}
```

Once the player's own race is over, `player.finished` is true, the fuel, energy,
tyre and lap figures stay as they were at the line, `plans` is empty, `guide` and
`next_stop` are empty, and no more pit calls are made. (`voice.last` still shows
the last call of the race.) A car that retired with the race still running shows
`stopped_early: true` and the pages say "Stopped" instead of "Finished".

### Top-level keys

| Key | Type | Meaning |
|---|---|---|
| `session` | object | Session clock, flags, track |
| `player` | object | The player's car: position, fuel, energy, rates, laps to go, status |
| `tyres` | object or null | The player's tyres; null until the source has given tread figures |
| `tyre_compound` | string or null | Compound name; "Front / Rear" if they differ |
| `weather` | object or null | The weather now, the trend and the last ten minutes ([weather](#weather)); null when the source gives none |
| `compounds` | object | The player's kind of tyre, the car's compound list and the pit menu's tyres ([compounds](#compounds)) |
| `crossover` | object or null | The lap-time crossover: when to box for wets, inters or slicks ([crossover](#crossover)); null once the race is over |
| `rivals` | object | The class cars directly ahead and behind |
| `class_pace` | object or null | In a race, the player's race pace against the class (`racepace.class_pace`): `cls`, `mine_s` (the player's `pace_s`), `fastest_s`, `fastest_number`, `fastest_id` (the fastest among the other cars of the class), `off_s` (`mine_s` less `fastest_s`, positive: slower), `setting` (the player is quicker than every other car of the class), `leader` (`{id, number, pace_s}`: the class leader) and `cars` (how many cars of the class have a pace). Null outside a race, or before the player and another car of the class each have a `pace_s` |
| `cars` | list | Every car, in order of place |
| `incidents` | list | The latest 12 incidents (cars stopped on track; none in iRacing's Lone Qualify, where the other cars are on their own track) |
| `incident_count` | int | All incidents this session |
| `hot_spots` | list | Up to 3 stretches of track with two or more incidents, busiest first |
| `incident` | object or null | Your own latest hit (a spin, contact or lump of tread off the tyres) while it still describes the car ([incident and damage](#incident-and-damage)); null otherwise |
| `damage` | object or null | The car's damage and what repairing it adds to the next stop ([incident and damage](#incident-and-damage)); null when there is none |
| `condition` | object or null | Le Mans Ultimate's car condition from its RepairAndRefuel screen's `wearables`: `{"aero", "suspension": [FL, FR, RL, RR], "brakes": [FL, FR, RL, RR]}`, each null when the game does not give it. The game's own figures as they come: their scale (and which way is worse) is **not known**, so the Pit screen shows them as they are, never as a percentage or a verdict. Read every 10 s. Null when not read, or another game. Not yet captured from the game |
| `plans` | list | Plan A/B/C; empty with no burn rate or race length yet, when the car cannot reach the pits again, or once the race is over |
| `forecast` | object or null | The game's weather forecast for the race ([forecast](#forecast)), in any session; null when the game gives none (iRacing, the simulator, Le Mans Ultimate before its web API answers) |
| `plan_pace` | object or null | What the plans are ranked on beyond their stops, measured figures only: `{"fade_s_per_lap", "fade_from", "tyre_age_laps", "fuel_s_per_l", "fuel_from", "cold_tyre_s", "cold_from"}` (each `_from` `"laps"`, this session, or `"book"`, the car book; a figure not measured is null). Null when none is measured or the race is over: the plans are then costed on their stops alone. See [STRATEGY.md](STRATEGY.md#time-on-track-fade-fuel-weight-and-the-cold-out-lap) |
| `traffic` | object | Faster cars behind (traffic.py): `on` (the spoken calls), `active` (a faster class is in the session), `cls` (yours), `faster_classes`, `order_from` (`"game"`, `"laps"` or `"names"`), `cars` (up to 6 faster cars within 8 s behind: `{"id", "number", "cls", "gap_s", "closing_s_per_s", "closing"}`, nearest first), `nearest` (the nearest closing one, or null), `blue_flag`, `blue_count`, `quiet` (why nothing is said now: `"pit"`, `"monitor"` (`session.in_car` false), `"lone qualify"` (iRacing's Lone Qualify: no car is followed or shown there, `cars`, `ahead` and `lapping` empty, and no call is made, the blue flag included), `"start"`, `"yellow"`, `"finished"`, or null) and `last_call`. The slower classes ahead: `slower_classes` (those your class is quicker than), `ahead` (up to 6 slower-class cars within 8 s ahead, never one stopped, in the pits or out: `{"id", "number", "cls", "gap_s", "closing_s_per_s", "closing", "called"}`, nearest first) and `ahead_wait` (why a due slower-cars call waits now: `"traffic"` (a faster car's call or the blue flag goes first), `"voice"` (the voice busy), `"radio"` (the radio's pause after its last info call), `"close"` (a car alongside or a pack), `"spacing"` (45 s, or 15 s, since the last of these calls), or null). `behind_wait`: why a faster car's call or the blue flag that is due waits now: `"urgent"` (an urgent line is being said or waits: it is made once that is over, if still true), or null. A car of your own class about to lap you (a race only): `lapping` (up to 6 cars of your class a lap or more up within 6.5 s behind on the road, never one in the pits, stopped or out, none with you in the pits: `{"id", "number", "gap_s", "laps_up", "leader", "called"}`, nearest first; `leader` P1 in the class, `called` its "He's lapping you." call made on this approach) and `lapping_wait` (why a due lapping call waits now: `"traffic"` (a faster car's call or the blue flag went this update), `"urgent"` (an urgent line is being said or waits), or null). |
| `radio` | object | The engineer's radio (radio.py): `busy` (the information calls must wait now: a car within about 0.6 s on the road, a pack, a pause after the last call, or not on a long straight), `fight` (a car within about 0.6 s or a pack now: the must-hear warnings wait 10 s at most), `alongside` (a car right alongside now, within about 10 m: no must-hear warning is said until it is not; false with the close calls off), `close` (the cars within about 0.6 s: `{"number", "cls", "gap_m"}`, + ahead, nearest first), `held` (calls waiting), `pack` (two or more cars within 1.5 s), `straight` (on a long straight now), `straights` (how many long straights the track has, learnt from your laps; null until known), `tyres` (null without temperatures, else `temps_c` (the temperatures now), `peak_c` (each tyre's peak over the lap being driven, as cold or hot is judged: over the first half of a lap the lap before's peak counts too; in the pit lane the temperatures now), `states` ("cold", "ok", "hot" or "cooking" (very hot) each, judged on `peak_c`), `window_c` (`[cold under, hot from]` each, C: 55 and 95 for GT3, GTE, LMP2 and Hypercar), `cooking_c` (very hot from: 140), `limits_from` (`"class"`, `"compound"` for another class on wets or inters, or `"usual"`) and `from` (what the temperature was made from: `"inner_carcass"`, `"surface"` or `"mixed"` in Le Mans Ultimate; null from the simulator); always null from iRacing, which gives no live temperatures), `tyres_stop` (iRacing's pit stall reading, `iracing_source.StallTyres`; null with none, from Le Mans Ultimate and the simulator, and 2 minutes after the car left the stall: `temps_c` (the hottest of each tyre's three carcass strips as measured in the stall, C), `states` (each `"new"` for a tyre changed since, else `"cold"`, `"ok"`, `"hot"` or `"cooking"` against the class's lines; never `"cold"` on an oval), `tread_pct` (as measured then, % left), `new`, `age_s`, `in_stall`, `oval`, `window_c` (`[cold under, hot from]`) and `cooking_c`), `brakes` (brakes.py; null when the game gives no brake temperatures, as iRacing never does; else `temps_c` (the four brakes now, C, FL FR RL RR, whole), `lap` (the last lap judged whole, null before one), `peak_c` (that lap's peaks), `states` (`"cooking"`, `"cold"` or `"ok"` each over that lap: cooking at or over `cooking_c` for a second or more, cold with its peak under `cold_c` while the car was above 75 mph for 30 s of the lap; null before a lap is judged), `kind` (`"iron"` or `"ceramic"`, CrewChief's brake types) and `cold_c`, `cooking_c` (150 and 1000 for LMGT3 and an unknown class, 150 and 1200 for GTE, LMP2, LMP3 and Hypercar)), `temps` (null without weather, else `track_c`, `air_c`, `track_start_c`, `air_start_c`), `out` (cars out of the race this session: `{"number", "cls", "reason", "at_s", "class_place", "mine"}`, `reason` `"dnf"`, `"dq"`, the game's words, or `"left"`), `pace` (the last stint pace call: `{"lap", "words"}`), `last_lap` (the last lap call: `{"lap", "words"}`), `trend` (the gap trend, `racepace.GapTrend`: `{"ahead", "behind"}`, each `{"number" (the class car on that side), "closing_s_per_lap" (what the gap closed over the last lap, positive: the gap shrinking, negative: growing), "steady" (the trend call may be made), "span_s" (seconds of samples kept)}`; a side is left out while no car there is followed or before a lap of samples), `incident_pending` (the `incident.n` whose radio call is waiting to be said, else null; the "Plans re-checked" call waits while it is that incident) and `incident_said` (the last incident n said, or dropped unsaid, else null). |
| `pit_log` | object | The pit-stop log (pitlog.py): `in_progress` (`{"n", "lap", "still_s"}` while in the pit lane, else null) and `stops`, the last 12 stops this session: `{"n", "lap", "in_s", "out_s", "lane_s", "still_s", "fuel_added_l", "energy_added_pct", "tyres", "compound_before", "compound_after", "driver_change", "penalty_served", "contact", "repaired", "expected_s", "plan", "expected_take", "menu_still_s", "why"}`, `"entry_seen"` (false when the car was standing still, under 5 km/h (3 mph), in the update it was first seen in the pit lane, or had been watched on the track for under 2 s before it: the app started, or a saved race resumed, with the car in its box or on its way down the lane. Its `in_s`, `lane_s` and `still_s` then run only from when it was first seen, and neither the pit lane nor a repair rate is learnt from it), `"lost_part"` (true when a wheel or the bodywork was off the car at any moment of the stop in the pit lane, Le Mans Ultimate's `mDetached` flags, `lostparts.py`: no repair rate a dent point is learnt from that stop, in this session or later from the saved logs), and what was predicted against what happened: `"menu_base_s"` (the game's estimate without its repair, as held through the stop: tyres or a bigger fill chosen in the box raise it, the work being done does not lower it; the repair a dent point is learnt against it), `"menu_repair_in_s"` (the repair the game's total held at the pit entry: 0 when it held none and the app added its own, as at Barcelona on 16 December 2026; null without a game estimate), `"menu_repair_set"` (the pit menu's DAMAGE item at the pit entry: true set to repair, false "Do Not Repair", null not read; it chooses the words in `why`), `"estimates"` (the game's estimate at the pit entry and at each change in the pit lane: `{"at_s" (after the pit entry), "total_s", "refuel_s", "tyres_s", "repair_s" (the game's), "app_repair_s", "app_repair_from"}`), `"damage_before"`, `"damage_after"`, `"repair_s"` and `"repair_from"` (the app's repair figure at the pit entry and where it came from), `"predicted"` (the rejoin at each point: `{"at": "one lap", "half a lap", "pit entry", "stopped" or "leaving", "place", "class_place", "t_s", "plan", "locked", "stand_from" ...}`), `"locked"`, `"box_at_s"` and `"box_left_s"` (first and last moment standing in the box), `"out_place"` and `"out_class_place"` (the place at the pit exit) and, once measured, `"lane_loss_s"`. |
| `pit_rejoin` | object or null | In the pit lane, any stop (locked or not): where the car comes out, worked out afresh on every update. `place`, `class_place`, `t_s` (the stop time still to lose from now: seconds until the car is back where it went in, as it would have been without the stop; not the time to the pit exit, and below 0 once that moment has passed on the way out), `cost_s` (the whole stop: lane and standing), `phase` (`"to the box"`, `"standing"`, `"leaving"`), `stand_s` and `stand_from` (the time to stand, in all: `"game"`, the game's estimate with the repair; `"plan"`; `"assumed"`; held from the pit entry so a figure counting down as the crew works does not shorten it, raised at once by anything added in the box), `stood_s` (stood so far), `lane_loss_s`, `after_box_s` (the lane still to come after the box), `repair_s` (the repair counted: the most seen in the pit lane), `rejoin` (as a stop's `rejoin`), `entry_seen` (false when the app did not see the car drive in: first seen in the pit lane or standing in its box, or watched on the track for under 2 s before it was in the lane. The drive in is then not charged again: what is still to come is the time left to stand plus the lane after the box, half the lane until a stop here has measured the drive to the box), `own_se_s` (how many seconds either way this stop's cost could be out: 6 for a lane only assumed, 2 for one seen in other cars' stops or measured once, 10 for a guessed time to stand, a quarter of the lane when where the box is in it is not known; combined as the root of the sum of squares; it widens the range, never the place), and, when a place is known, the range `lo`, `hi`, `class_lo`, `class_hi` and `unknown` (as a stop's `rejoin`). `place`, `class_place` and `rejoin` are null while the car was first seen moving in the lane and has not yet been seen standing: before its box or past it cannot be told. Null out of the pit lane. The pit screen shows "Out P14" from it ("Out P9 to P20" for a range). |
| `track_limits` | object | Le Mans Ultimate's track limits points ([track_limits](#track_limits)); `known` false when the game does not say. Always there. |
| `limiter` | object or null | The pit limiter ([limiter](#limiter)): whether it is on, and `show` while Main shows it (in the pit lane); null when the game gives none |
| `yellow_ahead` | object or null | Local yellows ahead ([yellow_ahead](#yellow_ahead)): the sector the car is in, the sectors lit, and those ahead; null when the game gives no sector flags |
| `car_ahead` | object | Stopped or slow cars on the road ahead ([car_ahead](#car_ahead)), nearest first, and whether the call may be made |
| `off_ahead` | object or null | iRacing: cars off the track ahead, its yellow ahead ([off_ahead](#off_ahead)); null in a game whose yellows are all local (Le Mans Ultimate, the simulator) |
| `penalty` | object or null | Penalties (penalties.py); null when the game says nothing about them (the simulator). `outstanding` (still to serve), and for the oldest of those `kind` (`"drive-through"`, `"stop-go"`, `"black flag"`, or null), `reason`, `stop_s`, `words` ("Drive-through penalty for speeding."), `since_lap`, `laps_since`; `events`: every penalty this session, `{"n", "kind", "reason", "stop_s", "lap", "at_s", "served_lap", "served_s", "how"}` with `how` null (still to serve), `"served"` (the count fell within 45 s of the pit lane) or `"cleared"`. |
| `slow_down` | object or null | iRacing's furled black flag (penalties.SlowDownWatch): `on` (a warning out now), `n` (its number this session, the last one's when none is out), `done` (the last warning that has gone, or null), `since_s`. A warning for a cut or a blocking move, never a penalty to serve and never a box call: "Slow down. Give the place back or lose the time." once, "Slow-down cleared." when it goes. Never in qualifying. Null when the game says nothing (Le Mans Ultimate, the simulator). Not yet seen live. |
| `pit_window` | object or null | The pit window for the next stop, from Plan A ("Run long"): `{"from": 25, "to": 33, "stops": 2}`. `from`: the earliest lap a stop keeps `stops` stops to the finish (never before the lap in progress); `to`: the latest lap the fuel and energy allow. Null with no stop. |
| `guide` | object or null | The locked plan's countdown; null when nothing is locked. Also the countdown of a race plan that is followed (`key` `"raceplan"`) and of a practice data run (`key` `"datarun"`), with nothing locked. |
| `baseline` | object or null | The race plan the engineer follows, or the practice data run's plan ([baseline](#baseline)); null with none. Always there, also in the waiting state. |
| `race_brief` | object or null | The race plan's brief in practice, qualifying and warm-up ([race_brief](#race_brief)): Main's RACE BRIEF card and Bernie's brief. Null with no race plan, in a race, on a test day and in the waiting state. |
| `data_run` | object or null | The practice data run ([data_run](#data_run)); null when none is on. Always there, also in the waiting state. |
| `chequered` | object or null | The player's own finish of a race, for the chequered flag on the Main and Pit screens: `{"id", "age_s"}`. `id` is the same on every update of one finish and new for the next (the wall clock at the line, in milliseconds); `age_s` the seconds since. Only for about 15 s after the line, then null; null before it. Never in practice, qualifying, warm-up or a test day, for the leader's finish, for a car out of the race (DNF, DQ, or iRacing's reason out), for a car that never crossed the line under the flag (`player_took_flag` false, iRacing's cool-down), for a car stopped early, or for a finish that happened before the app saw the car racing. The pages play the flag once per `id`. |
| `data_run_calls` | object or null | The practice data run's lines for the voice ([data_run_calls](#data_run_calls)); null before any run this session |
| `practice` | object | The practice data for this car at this track: `{"book", "at", "track_temp_c", "air_temp_c", "required"}`. `book` true when the car book has an entry for this car here on the kind of tyre fitted (the engineer then plans on it from lap 1, see [STRATEGY.md](STRATEGY.md#a-practice-data-run-in-the-race)), with its day (`YYYY-MM-DD`) and mean temperatures (°C), else false and nulls. `required` true when no practice data is stored for this car here at all (no car book entry on any kind of tyre, no practice or test day session in the lap logs here in this class with 3 clean laps, and none this session): the main screen says "Practice Track Data Required". |
| `data_run_sessions` | object or null | The two practice data run sessions for the session's own car ([data_run_sessions](#data_run_sessions)); null before the track and car are known, with logs off, or in the waiting state. Always there. |
| `pit_times` | object | Pit timing the plans use, and where it came from |
| `call` | object | The recommendation and a verdict per plan |
| `claude_status` | string | Claude link status text |
| `next_stop` | object | One answer: the next stop to drive to |
| `undercut` | object or null | Tyre fade, when the class cars around are due in, the undercut (plan U) and the cover (plan D); null once the race is over |
| `pit_cycle` | object | How the stops worked out against a class rival, for the radio to say once ([pit_cycle](#pit_cycle)) |
| `end_gap` | object | Catch or defend at the end: the gap to the class cars either side projected to the flag, for the radio to say once a race ([end_gap](#end_gap)) |
| `stops` | object | Every car's pit stops so far, in short ([stops](#stops)). No driver names. |
| `team` | object or null | Team races: who is driving, each driver's time, the swap rules; null with one driver |
| `fastest_sector` | object or null | The latest of the player's own session-best sector times that beat an earlier one by a hundredth or more (what the "Fastest sector" call says): `{sector, time_s, lap, at_s, previous_s}`. `sector` 1..3; `time_s` rounded half up to 0.01 s, as said; `lap` the lap it was set on; `at_s` session time it was taken; `previous_s` the best before it. Null until one is beaten. |
| `server_time` | number | Unix time (seconds) of this update, added by the app |
| `voice` | object | Spoken-call switch, last line, which voice says the calls and how its helper is doing |
| `claude` | object | The Claude link's status: [GET /api/claude](#get-apiclaude) without `can_set_key` (which depends on who asks), and `tick`, the "Key loaded" tick as `claude_key` in [GET /api/health](#get-apihealth). Also in the waiting state. |
| `bernie` | object | Ask Bernie ([bernie](#bernie)). Also in the waiting state. |
| `rain_check` | object or null | Claude's re-check of the race plan in the wet ([rain_check](#rain_check)); null in the waiting state |
| `saved_plans` | int | How many plans [GET /api/plans](#get-apiplans) would list now: the saved plans for this game, track and class in a session, every saved plan in the waiting state. Main shows **Execute Race Plan** only when it is 1 or more (hidden at 0, and until the first state arrives). 0 with logs off or a saved plans file that cannot be read. The file is looked at (its time and size) at most once a second and read again only when they have changed. Also in the waiting state. |
| `track_guide` | object or null | Track Guide Mode ([track_guide](#track_guide)): what its screens show. Null in race engineer mode (not there at all in its waiting state); always an object in Track Guide Mode, the waiting state included. |
| `error` | string | Only there when the loop has failed since the last good update: the state is stale ("Data stopped" on the pages) |
| `error_log` | string or null | With `error`: the name of the file in the log folder that holds the error's details (`errors.log`), or null when none was written |

`session.track_rev`, `server_time`, `voice`, `claude`, `bernie`, `saved_plans`, `track_guide` and `error` are added by `App`; a state made
by calling `Engineer.update()` directly (as the tests do) does not have them.

### session

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `elapsed_s` | number | s | Session time |
| `time_left_s` | number | s | Time left on the session clock. In a race with a lap limit the live reader estimates it from the leader's laps left, or uses the clock if that is shorter. |
| `flag` | string | | `"green"`, `"yellow"` or `"finish"`, as the source gives it. For show only: it never says a full-course yellow by itself (see `full_course_yellow`). iRacing sends `"yellow"` under a caution; Le Mans Ultimate sends it only in the game's phase 6 (rFactor 2's full-course yellow, which slows nobody there); the simulator also sends it for a local yellow. |
| `yellow_sectors` | list of 3 bool | | Yellow in sectors 1, 2, 3. All three true is a full-course yellow only when `full_course_yellow` is true; otherwise it is three local yellows |
| `full_course_yellow` | bool or null | | True while the game has the whole field slowed (iRacing's caution, with its pace car): a stop made this lap is cheap, no undercut or cover is offered, the laps do not count and the traffic and radio calls are quiet. False when the game has full-course yellows and none is out. **Null when the game has none: always null with Le Mans Ultimate** (no safety car and no working full-course yellow, only local yellows that do not slow the field) and with the simulator. Only the source says it (`model.full_course_yellow`); it is never worked out from `flag` or `yellow_sectors`. New in 0.7.2: up to 0.7.1 `"yellow"` with all three sectors true counted as one |
| `pits_closed` | bool or null | | iRacing's pits closed under its caution (`PitsOpen` false with `full_course_yellow` true; `model.pits_closed`): no stop is cheap, no call says "box" but a fuel or energy emergency ("Pits closed. Fuel won't last: box as soon as they open."), "Pits open." when they open with a call held, and Main and the Pit screen show "Full course yellow · Pits closed" and **PITS CLOSED** for a box-this-lap call. False with the pits open. Null where the game gives no full-course yellow or no `PitsOpen` (Le Mans Ultimate, the simulator). Not yet seen live. |
| `finished` | bool | | The session is at its finish: the chequered flag is out. The player may still be on their last lap; `player.finished` says when the player is done. In practice, qualifying and warm-up (Le Mans Ultimate and iRacing) it turns true only once the lap the player was on as the clock ran out is finished at the line (from the update after that crossing), or the car is back in the pits or the garage (iRacing: or the cool-down); until then the session goes on as normal. |
| `track` | string | | Track name |
| `track_rev` | int | | Compare with `/api/track` `rev`; reload the map when it differs |
| `race` | bool | | A race session (not practice, qualifying or warm-up). The simulator's session is a race. The gap call is made in races only. |
| `kind` | string | | The session in a word: `"Practice"`, `"Qualifying"`, `"Warm-up"`, `"Race"` or `"Test day"` (`model.session_kind`, from the game's session number). The simulator's session is `"Race"`. The lap log's and the radio log's headers carry the same word as `session_kind`, and `/api/history` gives each saved session's as `kind` (`"Race"` or `"Not a race"` for a log from before the word). |
| `in_car` | bool or null | | Le Mans Ultimate: true with the driver in the car, false at the monitor or in the garage screen (`mInRealtime` 0). While false no lap counts and no driving call is made (the radio, traffic and pit calls are quiet; a practice data run's lines and the race brief are still said, the pit menu is read, the repeat key answers). iRacing: false while you are not driving the car (`not_driven` `"replay"`, `"team-mate"` or `"not in car"`), with no call in the pit lane either; null otherwise. Null when the game does not say (iRacing driving, the simulator) |
| `not_driven` | string or null | | Why the car is not driven live by the player now (`model.not_driven`): `"monitor"` (`in_car` false) or `"ai"` (the AI is driving your car, Le Mans Ultimate's `mControl` 1: its laps are not clean ones, and nothing is said about it); iRacing (`model.NOT_IN_CAR`, from `extra["not_driving"]`): `"replay"` (a replay playing, at live time too), `"team-mate"` (a team race, your car on the track with `IsOnTrack` false) or `"not in car"` (the same outside a team race): as `"monitor"`, the standings go on, and Main shows "Replay playing", "Team-mate driving" or "Not in the car" beside the flag; null otherwise |

Pages: the flag chip reads "Finished", "Full course yellow" (only when
`full_course_yellow` is true), "Yellow: sector 2", "Yellow: sectors 1, 2, 3"
(every lit sector is named) or "Green".

### player

| Key | Type | Unit | Meaning | Null when / pages show |
|---|---|---|---|---|
| `id` | int | | The player's car id in `cars` | |
| `lap` | int | | Lap in progress (laps done + 1); once finished, laps completed | |
| `laps_done` | int | | Laps completed | |
| `finished` | bool | | The player's own race is over | |
| `stopped_early` | bool | | It ended with the race still running (retired) | |
| `race_laps` | int | laps | Laps in the player's race, completed plus still to do, held steady | Null until there is a lap time to go on. Not drawn by the pages. With iRacing it allows for the white-flag rule: a lap more after the clock until the white flag is out, then the leader's last lap as a fact (STRATEGY.md). |
| `race_laps_most` | int | laps | The most laps the player's race can still run, completed plus still to do (`racelength.most`: the forecast with twice its band of doubt), never fewer than `race_laps` | The radio's quiet end of a race goes by it (`radio.end_laps`: the last 3 laps, surely so). Equal to `race_laps` in a lap race; null with `race_laps`. Not drawn by the pages. |
| `place`, `class_place` | int | | Overall and class position | |
| `cls` | string | | Class, e.g. `"Hypercar"`, `"LMP2"`, `"LMGT3"` | |
| `in_pit` | bool | | In the pit lane or garage | |
| `fuel_l` | number | L | Fuel in the tank (frozen at the line once finished) | |
| `fuel_capacity_l` | number | L | Tank size | |
| `energy_pct` | number | % | Virtual energy left, 0..100 | Null for a car without virtual energy (always with iRacing): "n/a" / "This car has no virtual energy" |
| `fuel_per_lap` | number | L/lap | Burn rate: median of up to 5 representative laps, or a provisional figure from the lap in progress | Null before a quarter-lap of racing: "–" / "measuring" |
| `fuel_last_lap` | number | L | Used on the last whole lap | Null if that lap was not followed whole |
| `energy_per_lap` | number | %/lap | As `fuel_per_lap`, for energy | Null as above, or no energy |
| `burn_provisional` | bool | | No whole lap measured yet: the rate is an early estimate | Pages add "provisional" / "(early estimate)" |
| `burn_laps` | int | | How many laps the fuel rate rests on (0..5) | Under 3: "from N laps" |
| `burn_from` | string or null | | `"laps"` (this session), `"book"` (the practice data run for this car here, the car book, until this session has a sample lap of its own; above `"history"`), `"history"` (earlier sessions in these conditions, until this session has a sample lap of its own; see [STRATEGY.md](STRATEGY.md#earlier-sessions-in-matching-conditions)) | Null with no rate. "from earlier sessions" |
| `avg_lap_s` | number | s | The reference lap the race is planned on | Null with no lap time at all |
| `avg_lap_from` | string | | `"laps"` (own recent laps on the kind of tyre fitted), `"expected"` (just after a change of tyre kind, before a clean lap on the new kind: the lap time the plans expected on it; see [STRATEGY.md](STRATEGY.md#a-change-of-tyre-kind)), `"book"` (the practice data run for this car here), `"history"` (saved logs at this track and class in the same conditions: wetness band and kind of tyre), `"class"` (the class's best so far), `"own"` (your only lap) | Null with no lap time |
| `last_lap_s`, `best_lap_s` | number | s | Player's last and best lap | Null before one |
| `best_sectors` | list of 3 | s | The player's best valid time in each sector this session (none in the pit lane, under a full-course yellow (iRacing), before the racing started, or on a lap Le Mans Ultimate marks invalid or does not count), 3 decimals | Entries null until set. Main page: "Your best sectors a / b / c" after the rivals line in the Timing panel |
| `laps_left` | number | laps | Laps left on the limiting resource | Null with no rate |
| `laps_left_fuel`, `laps_left_energy` | number | laps | Laps left on each | Null with no rate (energy: or no energy) |
| `limiting` | string | | `"fuel"` or `"energy"` | Null with no rate |
| `laps_to_finish` | number | laps | Rest of this lap plus whole laps after it | Null before a rate and a lap time; 0 once finished |
| `laps_to_finish_likely` | number | laps | `laps_to_finish` as the race most likely runs: with the race length's plain forecast (`racelength.RaceLength.plain`, no doubt in it), where `laps_to_finish` is held a lap long while the extra lap could still come (the fuel goes by that). The tyre warning goes by this one (`pitcalls.tyres_pass_limit`) | Null as `laps_to_finish`; the same as it when the two forecasts agree, and once the flag is out |
| `fuel_to_finish_l` | number | L | Fuel needed to finish at the current rate | Null as above |
| `fuel_delta_l` | number | L | Fuel in the tank minus fuel to finish (fuel only, energy not counted) | Null as above |
| `margin_laps` | number | laps | `laps_left` minus `laps_to_finish` | Null as above. Not drawn. |
| `status` | string | | `"unknown"` (no data), `"ok"` (0.5 lap or more in hand), `"tight"` (0 to 0.5 lap in hand), `"short"` (not enough to finish: a stop is needed), `"finished"` | Main page chip: "OK", "Tight", "Stop needed", "No data", "Finished" |
| `pit_in_laps` | int | | Line crossings you can still reach; 0 = cannot reach the pits | Null when no stop is needed |
| `stops_needed` | int | | Stops still needed | Null when unknown or finished |
| `fuel_to_add_l` | number | L | A simple fill for the next stint from the fuel sums | Not drawn: the screens show the plans' `add_l` |
| `advice` | string | | One line of plain advice, e.g. "No stop needed. 9.1 laps in hand on fuel.", "Pit within 5 laps (energy limited).", "In the pits.", "Collecting data: need one clean lap." | |

Numbers from the fuel sums are rounded to 2 decimals.

The fuel ratio (only for a Le Mans Ultimate car with virtual energy whose pit
menu has no fuel item, as the game's web API reports it; see
[STRATEGY.md](STRATEGY.md#the-fuel-ratio)). For any other car `ratio_mode` is
false and the rest are null:

| Key | Type | Unit | Meaning | Null when / pages show |
|---|---|---|---|---|
| `ratio_mode` | bool | | The tank is filled to energy target x fuel ratio at a stop | Main page: the "Fuel ratio" line only when true |
| `ratio_measured` | number | L per 1% | Litres per 1% of energy: the middle of the last five counted laps (the ratio of the two rates before the first) | No rates yet |
| `ratio_recommended` | number | | The ratio the next stop asks for (its `fuel_ratio`); with no stop ahead, what a full stint would need | No rates yet. "needs 0.95" |
| `ratio_set` | number | | The ratio set in the game's pit menu now | "set 0.90" |
| `energy_target_set_pct` | int | % | The energy target set in the game's pit menu now | Not drawn |
| `ratio_status` | string | | `"ok"`, `"low"` (below what the next stop asks for) or `"high"` (2 L or more carried beyond need) | Null with no stop ahead, or no rates |
| `ratio_laps_short` | number | laps | At the set ratio, laps of energy left when the fuel runs out (negative: fuel lasts that much longer) | As `ratio_status` |
| `ratio_extra_l` | number | L | At the set ratio, litres in the tank beyond what the recommended ratio gives (negative when low) | As `ratio_status` |
| `ratio_capped` | bool | | The ratio needed is above the menu's top or a full tank: fuel runs out before energy | No rates yet |
| `ratio_advice` | string | | The warning in words, e.g. "Fuel runs out 1.6 laps before energy. Set the fuel ratio to 0.95." | Null when all is well. Main page, in red when low |

The pit menu's fuel item (only for a Le Mans Ultimate car without virtual energy
whose pit menu has a `FUEL:` item, as the game's web API reports it, and for
iRacing, whose `PitSvFuel` is the litres to add, a "+" setting with no steps:
`extra["pit_menu_fuel"]`; see [STRATEGY.md](STRATEGY.md#the-pit-menus-fuel-item)).
For any other car `menu_fuel_mode` is false and the rest are null. Only the
setting is given in the pits, after the flag and with no stop to come:

| Key | Type | Unit | Meaning | Null when / pages show |
|---|---|---|---|---|
| `menu_fuel_mode` | bool | | The car's fuel is set by the pit menu's `FUEL:` item | Main page: the "Pit menu fuel" line only when true |
| `menu_fuel_set` | string | | The setting as the menu shows it, e.g. "45L/4 laps", "+30L/3 laps", "12.0gal/4 laps" | "set 45L/4 laps" |
| `menu_fuel_set_l` | number | L | That setting in litres (gallons turned into litres) | |
| `menu_fuel_add` | bool | | A "+" setting: the litres to add (the game's relative fuel strategy); false: the level the tank is filled to | |
| `menu_fuel_unit` | string | | `"L"` or `"gal"`, as the menu shows it | |
| `menu_fuel_need_l` | number | L | What the menu should show for the next stop: the fuel on arrival plus what the stop puts in (a "+" setting: what it puts in) | No stop with fuel ahead, no burn yet |
| `menu_fuel_rec` | string | | The setting to make: the first the menu offers that is at least that, else its top | As `menu_fuel_need_l`. "needs 51L/5 laps" |
| `menu_fuel_rec_l` | number | L | That setting in litres | As `menu_fuel_need_l` |
| `menu_fuel_rec_shown` | number | L or gal | That setting's figure as the menu shows it (the voice says it) | As `menu_fuel_need_l` |
| `menu_fuel_rec_laps` | int | laps | The laps the menu puts beside that setting | As `menu_fuel_need_l`, or the menu gives none |
| `menu_fuel_status` | string | | `"ok"`, `"low"` (the setting is below `menu_fuel_rec`) or `"high"` (the stop puts in 2 L or more beyond need; for a stop with no fuel, not when the setting is already the menu's lowest) | Null with no stop ahead, in the pits, no burn yet |
| `menu_fuel_short_l` | number | L | The litres the stop as set puts in too few | Not low (or capped) |
| `menu_fuel_extra_l` | number | L | The litres the stop as set puts in beyond need | Not high |
| `menu_fuel_capped` | bool | | Even the top of the menu is short of what the stop needs | As `menu_fuel_need_l` |
| `menu_fuel_ticked` | bool | | iRacing: fuel is ticked in the pit menu (`PitSvFlags` FuelFill); false: no fuel goes in, and the warning says so ("Pit menu fuel not ticked. Set plus 42 litres.") | Le Mans Ultimate (its menu has no tick) |
| `menu_fuel_advice` | string | | The warning in words, e.g. "The pit menu puts in 6 L too little. Set 51L/5 laps." | Null when all is well. Main page, in red when low; the pit screen's warning row says "Pit menu fuel too low: set 51L/5 laps" |

### tyres

| Key | Type | Unit | Meaning | Null when / pages show |
|---|---|---|---|---|
| `wheels` | list | | Always `["FL", "FR", "RL", "RR"]` | |
| `tread_pct` | list of 4 numbers | % | Tread left, 100 = new | |
| `wear_per_lap` | list of 4 | %/lap | Wear rate per wheel for the condition now (needs two representative laps in it; see `wear_from`) | Entries null: "wear rate: measuring". Always null with iRacing, which measures wear in the pits only. |
| `wear_key` | string or null | | The condition the rate is for: the kind of tyre and the track state, e.g. `"dry-dry"` (slicks, dry track), `"wet-wet"`, `"wet-dry"` (wets on a dry track) | |
| `wear_from` | string or null | | `"laps"` (this session in this condition), `"book"` (the practice data run for this car here on this kind of tyre), `"history"` (earlier sessions in it), `"other conditions"` (this session, the same tyres on the other track state) | Null with no rate. Tyres header: "wear from earlier sessions", "wear from other conditions" |
| `wear_laps` | int or null | laps | The laps the wear rate in use rests on (`tyres.TyreTracker.rate_laps`): this session's counted laps in the condition, the fewest of any wheel (the laps since a hit once the rate is measured again from them alone); the other track state's the same; the car book's or earlier sessions' own laps for a figure from them. Claude is told it (`/api/summary`'s `sources`) | Null with no rate, or a borrowed figure whose laps are not known. Not shown |
| `wear_by_condition` | object | %/lap | This session's own rate per wheel for every condition seen: `{"dry-dry": [..4], "wet-wet": [..4]}` | Not drawn |
| `failed` | list | | Wheels with less than 2% tread: punctured or destroyed | Empty when none. Pages and voice call "Box this lap". |
| `punctured` | list | | Le Mans Ultimate: the wheels punctured now (`punctures.py`: the game's flat flag, under 30 kPa, or 30 kPa lost against the other tyres), FL FR RL RR order, until the tyre is changed | Empty when none (always with iRacing and the simulator). Main: the headline "Box this lap: puncture, front left.", the wheel marked "PUNCTURE", "Puncture: FL is down. Box this lap."; Pit: "BOX THIS LAP" with "Puncture, front left." (not in the pit lane); the voice "Puncture, front left. Box this lap." once. |
| `puncture_by` | object | | How each wheel in `punctured` was found: `{"FL": "flat"}` (the game's flag) or `"pressure"` | Not drawn |
| `pressure_kpa` | list of 4 or null | kPa | The tyre pressures last read, FL FR RL RR | Null when the game gives none (iRacing, the simulator) or the figures cannot be read (all the same, none at 60 kPa or more). Not drawn |
| `worst_wheel` | string | | The wheel that reaches the limit first | Null until there is a wear rate |
| `laps_left` | number | laps | Laps until `worst_wheel` reaches the limit | Null until there is a wear rate |
| `threshold_pct` | number | % | The wear limit (25) | |
| `set_laps` | int | | Laps on the current set | |
| `sets_used` | int | | Sets used, 1 = the set the car started on, and one for each stop that fitted any new tyre | |
| `tyres_fitted` | int | tyres | New tyres fitted since the start, one by one (a stop for the fronts: 2) | Not drawn |
| `sets_left` | int | | New sets left: the game's count divided by 4 if it gives one, else the allocation less the tyres fitted, four to a set (two stops for the fronts are one set) | Null = unlimited or unknown: "Sets used: N" |
| `new_tyres_left` | int | tyres | Unused single tyres: from Le Mans Ultimate's web API, or from iRacing when the series limits tyres | Null without it: falls back to `sets_left` |
| `allocation` | int | sets | `--tyre-sets` | Null = unlimited (`--tyre-sets 0`) |
| `rate_since_hit` | int or null | laps | After a hit that took 2% or more off a wheel: the wear rate is being measured again from the laps after it, and this is how many laps that rests on so far (0 or 1, the fewest of any wheel). The rate is provisional meanwhile: with one lap since, each wheel's rate is the higher of the rate before and that lap. | Null with no such hit on this set, and once every wheel has 2 laps since the hit (the rate is then theirs alone). Main page Tyres heading: "re-measuring since the hit" while not null |
| `uneven_pct` | number | % | The most worn wheel's tread against the least worn's, now. Claude is told the most worn corner decides how long the set lasts. | Not drawn (the main page's incident line uses `incident.uneven_pct`) |

When `tyres` itself is null the pages show "No tyre data".

### rivals

`{"ahead": ..., "behind": ...}`: the cars one place ahead and behind in the
player's class, worked out on every update. Each side is null when there is no
such car (leading the class, or last): the page shows "Class ahead: none".

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `number`, `driver` | string | | Car number and driver |
| `gap_s` | number or null | s | Time gap to that car. Null when not known yet (shown as a dash). Outside a race (practice, qualifying, warm-up) the difference in best laps, to a thousandth, never below 0; null while either car has no lap time. |
| `gap_from` | string | | Where `gap_s` came from: `"estimate"` (the app's own, from each car's pace and the lap shape), `"game"` (a race in Le Mans Ultimate: the game's own `mTimeBehindNext` / `mTimeBehindLeader`, the two cars on the same lap; see [STRATEGY.md](STRATEGY.md#gaps-and-rivals)) or `"best_lap"` (outside a race). |
| `est_gap_s` | number | s | Only with `gap_from` `"game"`: the app's own figure, for comparison (the lap log keeps both as `game_gaps`). |
| `laps_apart` | int or null | laps | Whole laps between the two cars (0 = on the same lap). Null when not known. The gap call leaves out a side 1 lap or more away. Always 0 outside a race. |
| `closing_s_per_lap` | number or null | s/lap | Change in the gap over the last lap; positive = the gap is shrinking. Null until the same car has been there for two crossings of the line with its gap from the same place both times (`gap_from`: the game's figure is never compared with the app's own), and always null outside a race. |
| `stop_in_lap` | string or null | | Whose stop is in the lap between the last two crossings of the line: `"rival"` (that car was in the pit lane at any update of it, at either crossing too, or its stop count went up), `"player"` (you were), null for none. With one, `closing_s_per_lap` is null: a stop is not pace (the radio says "they boxed" for the rival's, Main shows "boxed"). Kept until the next crossing; null when another car is on that side, and always null outside a race. |
| `pit_stops` | int | | Its pit stops so far |
| `in_pit` | bool | | It is in the pits now |
| `pace_s` | number or null | s | Its recent race pace: the middle of its last five laps that count for pace (from three; `rivallaps.py`, `racepace.py`), to a thousandth. Null before three such laps |

### cars

One row per car, sorted by place.

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `id` | int | | Car id from the source |
| `place`, `class_place` | int | | Overall and class position |
| `cls`, `number`, `driver` | string | | Class, car number (a string), driver |
| `laps` | int | | Laps completed |
| `frac` | number | 0..1 | How far round the current lap |
| `x`, `y` | number | m | World position, same frame as the track outline |
| `speed_kph` | int | km/h | Speed (the map tooltip shows mph) |
| `in_pit` | bool | | In the pit lane or garage |
| `pit_stops` | int | | Stops so far |
| `last_lap_s`, `best_lap_s` | number or null | s | Lap times; null before one. In Le Mans Ultimate `best_lap_s` is never a lap the game did not count (`lapcount.py`) |
| `last_lap_counts` | bool or null | | The game counted the car's last lap (Le Mans Ultimate's `mCountLapFlag`): `false` for a lap it took away (track limits, a cut), which is no pace, best lap or sector best for the car; in iRacing `false` for a lap on which the car was seen off the track (the app's own reading: `PlayerTrackSurface`, else `CarIdxTrackSurface` two readings in a row), null otherwise; null when not known (an out-lap or an in-lap, the demo race) |
| `pace_s` | number or null | s | The car's recent race pace: the middle of its last five laps that count for pace (from three, by the rule for other cars' laps, `rivallaps.py`; the player's car too), to a thousandth. Null before three such laps. Main's **Pace** column |
| `sectors` | list of 3 or null | s | Last lap's sector times |
| `sector_flags` | list of 3 or null | | Per sector: `"best"` (class best), `"pb"` (the car's own best) or `""`; null for a lap the game did not count (`last_lap_counts` false), which sets no best |
| `gap_laps`, `gap_s` | int, number or null | laps, s | Behind the leader: whole laps, and seconds when less than a lap. `gap_s` is null when the car is a lap or more down, or when the gap is not known (a dash, never 0.0). The leader has `0, 0.0`. In a race `gap_s` is never smaller than that of the car one place ahead, so the column runs in the order of the places (each gap is at that car's own pace, and a car on new tyres just behind a slower one read nearer the leader: P6 +42.0, P7 +40.9 at Barcelona, now +42.0 both). Not in practice, qualifying or warm-up, where the places go by best lap: there `gap_s` is the difference between the car's best lap and the fastest car's, to a thousandth (never below 0, null without a lap time), and `gap_laps` is 0. |
| `int_laps`, `int_s` | int, number or null | laps, s | The same, to the car one place ahead. Not drawn by the pages. |
| `gap_from`, `int_from` | string | | Where `gap_s` and `int_s` came from: `"estimate"`, `"game"` (a race in Le Mans Ultimate, for a car of the player's class on the same lap as the leader, or as the car one place ahead, when that car is of the player's class too) or `"best_lap"` (outside a race). The Main page heads the column "Best gap" and shows thousandths for `"best_lap"`. |
| `compound` | string or null | | The kind of tyre: `"dry"` (slicks), `"inter"`, `"wet"` or `"unknown"`. Timing panel's Tyre column: S, I, W or ? |
| `compound_name` | string or null | | The game's name for it, when it gave one |
| `compound_from` | string or null | | `"game"` (the game says), `"mapped"` (iRacing, a car of another model in the player's class, through the player's tyre list), `"inferred"` (worked out at its pit exit, checked against lap times) or `"assumed"` (first sight). Anything but `"game"` is drawn in grey italics |
| `compound_since_lap` | int or null | | The car's lap count when it went onto this kind of tyre |

### weather

The weather now and over the last ten minutes (`weather.py`; see
[STRATEGY.md](STRATEGY.md#weather-tyres-and-the-crossover)). Null when the
source gives no weather (the simulator without `--weather`). **Simulated only:**
not yet seen in rain in either game. The weather now only: the game's forecast
is apart, in [forecast](#forecast).

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `rain` | number or null | 0..1 | How hard it is raining (iRacing's `Precipitation` scaled to 0..1) |
| `rain_words` | string or null | | "Drizzle", "Light rain", "Rain", "Heavy rain" while raining; null otherwise |
| `raining` | bool | | Rain has held at 5% or more for 20 s, and not yet under 2% for 45 s |
| `rain_since_s` | number or null | s | How long it has been raining |
| `wetness` | number or null | 0..1 | Mean track wetness (iRacing's seven steps mapped to 0 .. 0.92) |
| `wetness_min`, `wetness_max` | number or null | 0..1 | The driest and wettest parts (Le Mans Ultimate); null from iRacing |
| `wet_words` | string or null | | "Dry", "Mostly dry", "Very lightly wet", "Lightly wet", "Moderately wet", "Very wet", "Extremely wet" |
| `words_from` | string | | `"game"` (iRacing's own words) or `"app"` (from the figure) |
| `band` | string or null | | `"dry"` (under 10%), `"damp"` (under 35%), `"wet"` (under 65%), `"very wet"` |
| `track_temp_c`, `air_temp_c` | number or null | °C | Temperatures |
| `wind_mph` | number or null | mph | Wind speed |
| `clouds` | number or null | 0..1 | Cloud |
| `declared_wet` | bool or null | | iRacing's declared-wet flag; null from other sources |
| `trend` | string or null | | `"wetter"`, `"drying"`, `"steady"`; from a line through the last three minutes of wetness; null until there are six readings over 90 s |
| `trend_per_min` | number or null | /min | The wetness slope |
| `drying` | bool | | Drying for 60 s with no rain, on a track at least 5% wet |
| `dry_line` | bool | | The driest part under 10% wet while the wettest is 30 points wetter |
| `episodes` | object | | `{rain, rain_stop, drying}`: how many times each has begun (the voice says each once) |
| `history` | list | | Up to 40 points `[session time s, wetness, rain]`, one per 15 s: the sparkline |
| `source` | string | | `"lmu"`, `"iracing"` or `"sim"` |

Pages: the main screen's header chip and Weather panel; the pit screen's one
chip ("Light rain · track 40% ↑", "Drying 25%", "Dry").

### compounds

The player's tyres, the car's compounds and the game's pit menu
(`compounds.py`).

| Key | Type | Meaning |
|---|---|---|
| `player` | object | `{name, cat}`: the game's name for the player's compound and its kind (`"dry"`, `"inter"`, `"wet"`, `"unknown"`) |
| `available` | list or null | The compounds the car has, from the game (Le Mans Ultimate's web API, iRacing's `DriverTires`) |
| `new_by_compound` | object or null | New tyres left per compound, when a source counts them so (none does yet) |
| `new_offered` | list or null | Le Mans Ultimate: the compounds offered as new sets |
| `pit_menu` | string or null | The tyres set in the game's pit menu ("No Change", "Medium", "Wet"); null when not known |
| `pit_menu_cat` | string or null | Their kind |
| `pit_menu_mixed` | bool | The pit menu has different tyres on different wheels |

Every car's kind is in `cars` (`compound`, `compound_from`).

### crossover

The lap-time crossover (`crossover.py`; see
[STRATEGY.md](STRATEGY.md#the-decision)). Frozen while the player is in the
pits. **Simulated only.**

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `status` | string | | `"none"`, `"watch"`, `"next_stop"`, `"box"` or `"no_sets"` |
| `call` | string or null | | `"box"` when the screens and the voice say box for the other tyres; null otherwise, and null when a locked plan stops later (then `status` stays `"box"` and `locked_stop_lap` is set) |
| `fitted` | string | | The player's kind of tyre now |
| `to`, `to_word` | string or null | | The kind compared with, and its word: "wets", "inters", and the dry kind by the car's own dry compound in the plural ("Mediums" for a GT3 in Le Mans Ultimate: the compound on the car when it is a dry one, else the first dry one in the car's list); "slicks" only when the car's dry compound is not known. The headline "BOX FOR MEDIUMS" and every call are made from it |
| `gain_s_per_lap`, `gain_se_s` | number or null | s | What the other kind gains a lap (negative: loses), and its standard error |
| `evidence` | string or null | | `"rivals"` (class cars' sector or lap times), `"history"` (your laps against earlier sessions), `"assumed"` (your laps against your dry pace) or `"switched"` (at least two class rivals already on slicks, the track drying and the planned stop too close for their lap times: `next_stop` with no gain; or the other way, at least two class rivals already on wets, raining on a track 30% wet or more and the planned stop this lap or next: then your own laps on slicks do not overrule it) |
| `thin` | bool | | Thin evidence: your own laps only, rivals whose tyres were worked out, or `"switched"` |
| `cars`, `laps`, `sectors` | list, number, int | | The car numbers on the other kind, the laps of running and the sectors the gain rests on |
| `horizon_laps` | number or null | laps | The laps the gain counts over (the laps to the finish, at most 5 against the trend) |
| `benefit_s`, `extra_stop_s`, `margin_s`, `worth_s` | number or null | s | The sum: `worth_s = benefit_s − extra_stop_s − margin_s` |
| `text` | string or null | | The evidence in words, e.g. "Wets 4.2 s a lap quicker (cars #7, #12, 2 laps)" |
| `why` | string or null | | The sum in words, e.g. "Worth 38 s over 9 laps against 25 s for stopping now + 7 s margin." |
| `episode` | int | | Counts each new call (the voice says each call once per episode) |
| `menu_warning` | string or null | | "Pit menu: set New Wet" while the game's pit menu is not set to those tyres |
| `locked_stop_lap` | int or null | | A locked plan's stop lap when it overrides the box call |

Pages: the main screen's Strategy panel (the crossover line and `why`), the pit
screen's big call ("BOX FOR WETS" with `text`) and its warning row.

### incidents and hot_spots

An incident is a car (never the player's) that stayed below 25 km/h (about 16 mph) for 3 s, not
in the pits.

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `n` | int | | Incident number this session |
| `t` | number | s | Session time it first slowed |
| `lap` | int | | Its lap at the time |
| `car_id`, `number`, `driver`, `cls` | | | The car |
| `frac`, `x`, `y` | number | 0..1, m | Where it first slowed |
| `sector` | int | | 1, 2 or 3 (real sector ends if known, else thirds) |
| `duration_s` | number | s | How long it has been, or was, stopped |
| `open` | bool | | Still stopped |

`hot_spots`: `{count, frac, x, y, sector}`: a 5% stretch of the lap with two or
more incidents, averaged.

### incident and damage

Your own car's hits (`hits.py`; see
[STRATEGY.md](STRATEGY.md#your-own-spin-contact-or-tyre-hit)): a spin, contact
or a lump of tread off the tyres. These are not in `incidents`, which lists the
other cars only.

`incident` is the latest hit while it still describes the car, the one still
settling included; null with none. It stays while the car is on the same tyres
and, if the hit did damage, until the damage is repaired. New tyres end it.

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `n` | int | | Hit number this session (1 = the first) |
| `open` | bool | | Still settling: the tread is still going, or the damage or points still changing. It closes once nothing has changed for 8 s beyond ordinary wear, 40 s after it opened at the latest, or at the line once it has been open 8 s. |
| `kind` | string | | `"spin"` (the car stopped on track, below 25 km/h, about 15 mph, during it or in the 10 s before), `"contact"` (the damage rose; on iRacing, also 4 or more incident points within 3 s), `"damage"` (the damage rose with nothing hit: the source gives an impact reading, Le Mans Ultimate's, and it shows no impact, of any size, in the 5 s before the hit opened or while it was open, and no wheel lost 1% of tread; the pages say "Body damage", the radio "Body damage, 1 point."), or `"tyres"` (a lump of tread alone, or a few incident points) |
| `lap` | int | | The lap it began on, numbered as `player.lap` |
| `at_s`, `ago_s` | number | s | Session time it opened, and how long ago that was |
| `before_pct` | list of 4 or null | % | Tread per wheel (FL, FR, RL, RR) just before it. Null on iRacing, which measures tread only in the pit stall |
| `after_pct` | list of 4 or null | % | Tread per wheel when it settled. Null while open, and on iRacing |
| `lost_pct` | list of 4 or null | % | Tread each wheel lost in it, beyond ordinary wear. Null while open, and on iRacing: no tyre loss is claimed there |
| `damage_before`, `damage_after` | int or null | points | The damage level (0 to 16) before and after; null when the game gives none (iRacing) |
| `points` | int or null | | iRacing: the incident points it brought; null elsewhere |
| `uneven_pct` | number or null | % | The most worn wheel against the least, now (null on iRacing). The main page shows "uneven 61–70% left" (the tread left on the lowest and highest wheel) from 5 |
| `stops_before` | object | | Each plan's stop laps when it opened, by plan key: `{"long": [31], "now": [12, 40]}`. Claude uses it to say what changed. |
| `current` | bool | | Always true here (a record no longer current is not sent) |
| `impact` | bool or null | | Whether the game recorded an impact with it (Le Mans Ultimate's last-impact time and size). Null when the source has no impact reading (iRacing, the simulator): a rise in damage is then `"contact"`, as before 0.7.2 |
| `minor` | bool | | Kind `"damage"` with a rise of one point at most on a car that had no damage before it (`damage_before` 0). The pit screen shows a minor one for 60 s only and does not hold it for its repair |

`damage` is the car's damage now, or null when there is none: no damage level
(or level 0), no repair time above 0, no optional repair above 0 and nothing
off the car. A clean iRacing car that sends a repair time of 0 shows no damage.
A wheel or the bodywork off the car (Le Mans Ultimate, `lostparts.py`) makes
it major damage with the four `lost` keys below, even with no dents at all.

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `level` | int or null | points | The damage level, 0 to 16 (Le Mans Ultimate's dent severity added up; the simulator with a spin); null when the game gives none (iRacing) |
| `repair_s` | number | s | What repairing it adds to the next stop. Le Mans Ultimate: the game's figure when it is above 0 (the pit estimate's `damage` part, else the seconds in the pit menu's DAMAGE text, "Repair Body (30s)"); with dents on the car and the game saying 0 or nothing, or the menu set to "Do Not Repair", the 0 is not trusted (it read 0 with 3 dents and the stop stood 33 s longer): the dent level times the seconds a dent (`per_dent_s`). iRacing and the simulator: 0 when the pit menu is set not to repair; else the game's own figure whenever it gives one, 0 included; else, with no figure, 11 s a damage point; else 0. Added to the first stop of every plan (its `repair_s`). |
| `repair_from` | string or null | | `"game"` (the game's figure) or `"estimate"` (the app's, from the dents); null when there is nothing to repair. The pages and the voice say "about" for the estimate. |
| `per_dent_s`, `per_dent_from` | number, string | s | Le Mans Ultimate only: the seconds a dent point takes, `"learnt"` (from stops that repaired the car, in this class: (time stood - the game's figure without the repair) / dents; this session's stops, then the saved logs) or `"assumed"` (11 s) |
| `game_repair_s` | number or null | s | Le Mans Ultimate only: the game's own repair figure when above 0, else null |
| `repair_set` | bool or null | | Le Mans Ultimate's pit menu DAMAGE item: true (set to repair), false ("Do Not Repair"), null (not read, or another game) |
| `optional_s` | number or null | s | iRacing's optional repair (`PitOptRepairLeft`). Not shown on the pages and not added to the plans; above 0 it makes `damage` non-null |
| `major` | bool | | Only with a wheel or the bodywork off (Le Mans Ultimate's `mDetached` flags, `lostparts.py`): always true. Found only out on the track with the car driven live by the player (never in the pit lane, at the monitor, with the AI driving or in a replay); gone once the repair puts it back (the flag read off in the pits; on the track, off for 10 s). With no repair figure above 0 from the game, `repair_s` is then at least 4 dent points (`per_dent_s` x 4, `"estimate"`). Main: the headline "Box this lap: front left wheel lost." ("Box this lap: bodywork off, heavy damage."), the wheel marked "WHEEL LOST", the damage line, "Repair" in the stop box; Pit: "BOX THIS LAP" with "Front left wheel lost." (not in the pit lane); the tabs: "BOX NOW"; the voice "You've lost the front left wheel. Box." or "Bodywork off: heavy damage. Box this lap." once |
| `lost_wheels` | list | | With `major`: the wheels off, FL FR RL RR order (may be empty) |
| `lost_bodywork` | bool | | With `major`: the bodywork (a part of the car) is off |
| `lost_n` | int | | With `major`: one more each time something more is lost; the call is said once for each |
| `cost` | object | | Le Mans Ultimate only, once the damage level has gone up out on the track (`damagecost.py`): what the damage costs a lap and whether repairing it at the next stop pays. `n` (one more each time the damage changes), `status` (`"measuring"`; `"measured"`; `"no_pace"`: fewer than 2 clean laps with no damage on these tyres before it; `"pitted"`: a stop came before the laps were measured), `before_s` (the pace before the hit: the median of the last 5 clean undamaged laps on these tyres), `laps` and `of` (clean laps measured since, of 2), `cost_s` (the median of those 2 laps less `before_s`, never below 0; null until measured), `advice` (null until given; in a race only, once a damage episode: `{"repair", "cost_s", "repair_s", "laps_after"` (the laps after the next stop), `"laps_left", "gain_s"` (cost x laps after the stop), `"words"`, `"stop_made"` (true once the car has been in the pits since it was given)`}`: `repair` true when `gain_s` is more than `repair_s`). The voice says `words` once ("Damage costs 0.8 a lap. 20 laps after the stop: repair at the stop." or "... not worth repairing."), and never once `stop_made` is true (a call held until the stop it was about is dropped; the plans still follow the advice). With `repair` false the plans put no repair in the next stop (its `repair_s` absent) and `next_stop.take.repair` is false ("No repair." in the box calls); with it true the take's `repair` is true ("Repair the damage."). The time to stand from the game's estimate (`pit_times.game_stand_s`, the stop under way, the take a lap out) leaves the repair out only with `repair` false and `repair_set` false. Absent with no damage episode, and never given for `major` damage (always repaired) |

Where the figures come from (the snapshot's `extra`, from the game readers; all
optional, left out when not known; the full list is in
[DEVELOPMENT.md](DEVELOPMENT.md#snapshotextra-keys-the-app-reads)):

| `extra` key | Le Mans Ultimate | iRacing | Simulator |
|---|---|---|---|
| `damage` | the sum of `mDentSeverity`, 0 to 16 | no | with `player_spins` (`--demo-spin`) |
| `impact_s`, `impact_force` | `mLastImpactET`, `mLastImpactMagnitude` | no | after a spin |
| `pit_repair_s` | the pit estimate's `damage` part, whenever it gives one, **0 included** (0 = nothing to repair, so a finished repair clears the old figure); an estimate with a total and no damage part (or a null one) is 0 too, so a part that drops out after the repair clears it at once | `PitRepairLeft`, whenever the build publishes it, 0 included | 5 s a damage point, 0 with none |
| `pit_menu_repair_s` | the seconds in the pit menu's DAMAGE text ("Repair Body (30s)" = 30; "Do Not Repair" = 0) | no | no |
| `pit_menu_estimate` | the pit estimate's parts: `{"total", "fuel", "ve", "tires", "damage", "driverSwap"}` (those it gives) | no | with `game_estimate` (the stop as the plan would make it) |
| `pits_open` | no | `PitsOpen` (null when not published); false: no undercut or cover, and with the caution out the pits closed (`model.pits_closed`) | no |
| `slow_down` | no | a furled black flag (the Furled bit 0x80000 in the player's `CarIdxSessionFlags` or `SessionFlags`), never in qualifying; a black flag with it is not a penalty | no |
| `pit_opt_repair_s` | no | `PitOptRepairLeft`, 0 included | no |
| `repair_set` | the pit menu's DAMAGE item (null until read) | no | true |
| `incident_points` | no | `PlayerCarMyIncidentCount`, points so far | no |
| `tread_live` | absent (tread measured on track) | always false: tread is measured only in the pit stall | absent |
| `tyre_stall` | no | the last pit stall tyre reading (`iracing_source.StallTyres`): `{"seq", "at_s", "age_s", "temps_c" (the hottest of each tyre's three carcass strips), "tread_pct" (as read then), "new" (tyres changed since), "lap", "in_stall"}`; null with none and 2 minutes after leaving the stall. No `tyre_temps_c` from iRacing: it measures them only there | no |
| `tyre_change` | no | the tyre fittings so far, `{"n", "wheels"}` (the wheels of the last; one a stall visit): a tyre's `PitSvFlags` change bit clearing in the stall with Servicible set and `PitRepairLeft` 0, or a garage visit (`IsInGarage`, all four); the tyre tracker counts the set at once, the pit stop log names the tyres | no |
| `oval` | no | `WeekendInfo` `TrackType` is an oval or a super speedway | no |
| `condition` | the RepairAndRefuel screen's `wearables`: `{"aero"` (`wearables.body.aero`), `"suspension"`, `"brakes"` (each `[FL, FR, RL, RR]`, from a list of four or an `{FL, FR, RL, RR}` object)`}`, each null when not given; read every 10 s, kept 30 s; absent until read or when it gives none. Scale not known | no | no |

**Seen live once.** Le Mans Ultimate's `damage` was seen live at Barcelona on
16 December 2026 (LMGT3): 0 to 1 in a spin on lap 1, 1 to 2 and 2 to 3 in
contact on laps 3 and 6, down at the lap-15 stop that repaired it (51.0 s
stood still). In that race the stop estimate the app read at the pit entry
(`pit_menu_stop_s`, 18.2 s) held no repair; whether the DAMAGE item was set to
repair at that moment is not known (the driver's screen showed 48.2 s with the
repair).

**Not yet seen live.** Le Mans Ultimate's repair figure (`pit_repair_s`) and
DAMAGE item (`repair_set`) have not been seen as the app reads them with damage
on the car (the DAMAGE item's settings come from a GT3 pit menu captured on 11
December 2026); iRacing's
`PitRepairLeft`, `PitOptRepairLeft` and `PlayerCarMyIncidentCount`, and the
rules on incident points, are tested only on made-up readings. The menu's
"Repair Body (30s)" text was seen live on 16 December 2026 (the estimate's
`damage` part was not: whether the estimate's total holds the repair when the
menu is set to repair is not yet known, so both are handled, never counting it
twice). The 11 s a point estimate
is the app's figure for when the game gives none and no stop has taught it
better.

### track_limits

Your track limits points (limits.py), from three figures in Le Mans
Ultimate's shared memory: `mTrackLimitsSteps` (your car's telemetry) and
`mTrackLimitsStepsPerPoint` and `mTrackLimitsStepsPerPenalty` (the session's
scoring). **Not yet seen live.**

```json
"track_limits": {"known": true, "points": 2.5, "limit": 4.0, "steps": 5,
                 "steps_per_point": 2, "steps_per_penalty": 8, "left": 1.5,
                 "level": "", "next_penalty": false, "over": false}
```

| Field | Meaning |
|---|---|
| `known` | False when the game does not say: iRacing and the simulator (no figures), steps a point 0 or less (zeros, as with track limits off), or steps a penalty below steps a point. Then `points`, `limit` and `left` are null, `level` is `""` and the flags false; the raw figures are kept when there are any. |
| `points` | `steps / steps_per_point`, to 3 decimal places (2.5) |
| `limit` | The points at which the penalty comes: `steps_per_penalty / steps_per_point` (4.0) |
| `steps`, `steps_per_point`, `steps_per_penalty` | The game's own figures, as read |
| `left` | Points left before the penalty, never below 0 |
| `level` | `""` (grey), `"amber"` from one point before the penalty (two points before it when a point is a single step, so amber still comes before red), `"red"` at the last step before it and from the penalty on |
| `next_penalty` | One point or less left, the penalty not reached: the call adds "Next one is a penalty." |
| `over` | The penalty reached (`steps >= steps_per_penalty`) |

The pit screen's track limits gauge and the main page's top bar show it while
`known` is true. The radio says it when `steps` goes up (radio.py, tag
`limits`, info level, dropped when the count goes down or reaches the penalty
before it is said; an update with `known` false leaves the count as last known,
so the next rise after a short gap is still said); the `limits` key says it at
once. The main page's top bar shows only the flag and "2.5 / 4" (its tooltip
says "Track limits: ..."), so the bar stays on one row at 1280 px.

### limiter

The pit limiter (limiter.py), from the game: Le Mans Ultimate's
`mSpeedLimiter`, `mSpeedLimiterAvailable`, `mInRealtime` and the player's
`mControl`; iRacing's `EngineWarnings` pit speed limiter bit (none on ovals),
`IsOnTrack` and `PlayerTrackSurface`; the simulator's driver has it on in the
pit lane. Null when the game gives none (an iRacing build without
`EngineWarnings`). **Not yet seen live.**

```json
"limiter": {"available": true, "on": false, "live": true, "near_pits": false,
            "in_pit": true, "speed_kph": 58, "show": true}
```

| Field | Meaning |
|---|---|
| `available` | The car has a limiter (iRacing: not on an oval) |
| `on` | The limiter is switched on |
| `live` | The car is being driven live: Le Mans Ultimate not at the monitor and not the AI driving; iRacing in the car |
| `near_pits` | iRacing: on the approach to the pit lane. Always false with Le Mans Ultimate |
| `in_pit` | The car is in the pit lane (as `player.in_pit`) |
| `speed_kph` | The car's speed, whole km/h |
| `show` | `in_pit`, `available` and `live`: the main page's top bar shows "Limiter on" (green) or "LIMITER OFF" (red) beside the flag |

The pit calls (pitcalls.py, tag `limiter`, urgent, dropped rather than said
late) say "Limiter." on the update the car comes into the pit lane with it off
and moving, and "Limiter off." 2 s after the pit exit with it still on (iRacing:
once past the approach to the pits); each at most once every 30 s, never while
`available` or `live` is false, and nothing after the flag.

### yellow_ahead

Local yellows ahead (yellows.py), from the game's sector flags (`session.yellow_sectors`)
and the sector the player's car is in. Null when the game gives
no sector flags. **The call is not yet seen live.**

```json
"yellow_ahead": {"sector": 2, "lit": [3], "ahead": [3], "lap": 7, "slow": false, "watch": true}
```

| Field | Meaning |
|---|---|
| `sector` | The sector the car is in, 1 to 3: the game's own sector number for the car where the source gives one (Le Mans Ultimate's `mSector`), else from the sector times of the lap in progress (the demo race) |
| `lit` | The sectors lit, 1-based |
| `ahead` | Those of them the car is in or comes to next, in that order (sector 3's next is sector 1) |
| `lap` | The laps the car has done |
| `slow` | The car is nearly stopped out on the track (under 30 km/h, about 19 mph: a spin, an off) |
| `watch` | Calls may be made: a game whose yellows are all local (`session.full_course_yellow` null: Le Mans Ultimate, the simulator), the car driven live, the race under way (not the formation or the first seconds), not in the pit lane |

The pit calls (pitcalls.py, tag `yellow`, urgent, after the limiter, dropped
rather than said late) say "Yellow in sector two." when a sector in `ahead`
is lit: "Yellow in sectors two and three." for two at once, "Yellow in all
three sectors." with every sector lit. At most once a lap for each sector
(the lap the car passes it on), never twice within 20 s, nothing when it
clears, nothing while `watch` is false, nothing while the car is `slow`, nothing
on that lap for the sector it was `slow` in when that is lit then or within
10 s of the car getting going again (its own stop lit it), and nothing after
the flag. News
only: no plan, stop or box call changes for it.

### off_ahead

iRacing gives no place for a local yellow, so the yellow ahead is a car off the
track ahead (yellows.CarsOffAhead, the idea from CrewChief V4), worked out every
update. Null unless the source sends `full_course_yellow` (iRacing). **The call
is not yet seen live.**

```json
"off_ahead": {"watch": true, "quiet": null,
              "cars": [{"id": 12, "number": "23", "cls": "GT3", "dist_m": 720, "sector": 2,
                        "speed_kph": 8.0, "off_s": 3.4, "episode": 1412.6, "due": true}]}
```

| Field | Meaning |
|---|---|
| `watch` | Calls may be made |
| `quiet` | Why not, when `watch` is false: `"no car"`, `"finished"`, `"pit"`, `"not driven"`, `"lone qualify"`, `"oval"`, `"caution"`, `"start"`, `"slow"` (your car under 31 mph), `"field slow"` (most cars slow at once) |
| `cars` | The other cars off the track (`CarIdxTrackSurface` 0) and under 37 mph (60 km/h) for a second (never one in the pits, its garage, out of the race, approaching the pits or out of the pit lane under 10 s ago), nearest first: `dist_m` ahead on the road (0 to a lap), `sector` (1 to 3 by `extra["sector_ends"]`, else null), `speed_kph`, `off_s` (how long), `episode` (the session time this off began; a new one only after 5 s back on the track), `due` (400 to 1000 m ahead, no more than half a lap; false while `watch` is false) |

The pit calls (pitcalls.py, tag `yellow`, urgent, dropped rather than said late)
say "Yellow in sector two, car off the track." ("two cars off the track." for
two; "Yellow ahead, car off the track." without a sector) once for each off
that is `due`, never twice within 60 s. A car seen while `watch` is false counts
as said. News only.

### car_ahead

Stopped or slow cars on the road ahead of the player (hazards.py), worked out
every update. **The call is not yet seen live.**

```json
"car_ahead": {"watch": true, "quiet": null, "length_m": 5000.0, "usual_from": "laps",
              "cars": [{"id": 12, "number": "12", "cls": "LMGT3", "kind": "stopped", "dist_m": 380,
                        "lap_frac": 0.512, "speed_kph": 0.0, "usual_kph": 241.3, "side": "left",
                        "off_track": false, "reach_s": 5.5, "due": true}]}
```

| Field | Meaning |
|---|---|
| `watch` | The call may be made now (`quiet` is null) |
| `quiet` | Why not: `"no car"`, `"finished"`, `"pit"` (the player in the pit lane), `"not driven"` (at the monitor, the AI driving), `"lone qualify"` (iRacing's Lone Qualify: `extra["lone_qualify"]`), `"start"` (the grid, the formation lap, the first seconds: `no_racing`), `"slow"` (the player under 31 mph, 50 km/h), `"field slow"` (most of the cars on the track under 37 mph, 60 km/h, at once) |
| `length_m` | The lap in metres |
| `usual_from` | Where the speed normally done at a spot comes from: `"laps"` (the player's own laps, `hazards.SpotSpeeds`), `"profile"` (the lap profile), null (nothing yet: no car is called slow) |
| `cars` | Up to four cars, nearest first, each stopped or slow for 0.5 s and up to 500 m ahead on the road. Never the player's car, a car in the pit lane or its garage, or one out of the race |
| `cars[].kind` | `"stopped"` (under 10 km/h, 6 mph) or `"slow"` (under 55% of `usual_kph` and at least 50 km/h, 31 mph, under it; never on its way into the pits, under 10 s out of the pit lane, or under a full-course yellow) |
| `cars[].dist_m`, `cars[].lap_frac` | How far ahead on the road (metres, round the lap), and where it is on the lap |
| `cars[].speed_kph`, `cars[].usual_kph` | Its speed, and the speed normally done at its spot: the lowest of the piece of the lap it is in and the pieces either side (null: not known) |
| `cars[].side`, `cars[].off_track` | `"left"`, `"right"`, `"middle"` or null (Le Mans Ultimate only), and off the track (both games; null when not known) |
| `cars[].reach_s` | Seconds until the player reaches it at the rate it is closing (null: not closing at 3 m/s) |
| `cars[].due` | It is said now: 40 m to 400 m ahead, reached within 8 s, with `watch` true |

The pit calls (pitcalls.py, tag `hazard`, urgent, first of the urgent calls,
dropped unless said within 1.5 s) say "Stopped car ahead, on the left." for a
car `due` ("Slow car ahead, off track on the right.", "Stopped car ahead, in
the middle.", "Stopped car ahead, off track." with iRacing, "Stopped car
ahead." with no side known). Several at once (the cars due, and any within
100 m beyond the nearest) are one call: "Stopped cars ahead, ...". Once for
each car, again only 30 s on; a car said slow that stops is said at once as
stopped; a car stopped off the track where it was said is not said again.
News only: no plan, stop or box call changes for it.

### plans

Up to three plans, labelled A, B, C. Plan A is always "Run long" (or "Run to the
finish" when no stop is needed). The empty list means no burn rate or race
length yet, a car that cannot reach the pits again (`next_stop` then says "Box
now"), or the race is over.

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `id` | string | | `"A"`, `"B"`, `"C"` |
| `key` | string | | Kind of plan: `"long"`, `"now"`, `"save"`, `"tyres"` |
| `name` | string | | "Run long", "Run to the finish", "Pit now", "Save to cut a stop", "Stop for tyres", "Fresh tyres early" |
| `window` | object | | Plan A (`"long"`) only: the pit window, as `pit_window` |
| `idea` | string | | One line saying what the plan is. The main page shows the reason from `call` instead, and falls back to this when `call` has no reason for the plan. |
| `stops` | list | | The stops, in order (below); empty = no stop |
| `stop_count` | int | | Number of stops |
| `save_pct` | number | % | Fuel and energy saving per lap the plan needs |
| `est_time_cost_s` | number | s | Rough time lost to stops and saving, and on track where that is measured (`pace_cost_s`), used only to rank plans |
| `vs_best_s` | number | s | Slower than the cheapest plan by this much (0 = cheapest) |
| `tyre_risk` | bool or null | | A set goes past the wear limit on this plan; null with no wear rate |
| `tyre_sets_used` | int | | New sets fitted on this plan, four tyres to a set (a stop for the fronts is half a set, rounded up) |
| `end_tread_pct`, `min_tread_pct` | number or null | % | Tread at the finish, and the lowest any set reaches |
| `for_tyres` | bool | | Stops are timed by the tyres as well as the fuel |
| `wait_costs_s` | number or null | s | "Pit now" only: what waiting one more lap would cost. Null = the car cannot wait a lap. |
| `drivers` | list or null | | Team races only (null with one driver): each driver's time on this plan, `{name, driving, driven_s, planned_s, target_s}` (below) |
| `drivers_note` | string or null | | Team races: a rule this plan breaks, e.g. "Test Driver 3 is 12 min short of the minimum." or "A stint goes over the maximum: not enough stops to swap." The main page shows it in red under the plan. |
| `change_to` | string or null | | The kind of tyre this plan changes to (`"wet"`, `"inter"`, `"dry"`) when the crossover says change; null otherwise |
| `compound_cost_s` | number | s | What the laps still run on the old kind of tyre cost (the gain a lap times the laps to the first stop, up to the crossover's horizon); part of `est_time_cost_s`. 0.0 with no change |
| `pace_cost_s` | number | s | Only once a tyre fade, a fuel effect or a cold out-lap has been measured (`plan_pace`): what the plan loses on track to them, against a car with no tyre age and no fuel in it; part of `est_time_cost_s`, `vs_best_s` and `wait_costs_s`. Absent otherwise. See [STRATEGY.md](STRATEGY.md#time-on-track-fade-fuel-weight-and-the-cold-out-lap) |
| `pace_parts_s` | object | s | With `pace_cost_s`: `{"fade", "fuel_weight", "cold"}`, each term in seconds, null for one not measured (the fade and the cold out-lap are null in a plan that changes the kind of tyre) |
| `change_blocked` | bool | | Only with a change: no new set of that kind is left, so nothing is changed |
| `crossover_box` | bool | | Only on the plan the crossover's box call follows: the stop this lap, renamed "Box for wets" (or "Box for Mediums", "Box for inters": `crossover.to_word`). It is the calculated pick |
| `rain_now`, `rain_text` | object or null, string | | Only in a Le Mans Ultimate race with the game's forecast (`weather.mark_plans`; absent otherwise): the forecast mark of the stint from now to the first stop (or the flag), `{"pct", "from_lap"}` or null, and the plan's one line for its card, its most likely stint: "Forecast rain 60% from lap 21, after the lap 20 stop" ("before the first stop", "to the flag"; "" with none marked). Main shows it in teal with "(game's forecast)". A mark only: nothing in the plan changes for it |

See [STRATEGY.md](STRATEGY.md#a-change-of-tyre-kind).

Each stop:

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `lap` | int | | Pit at the end of this lap |
| `in_laps` | number | laps | Distance from now (or the last stop) to this stop |
| `add_l` | number | L | Fuel to add |
| `energy_to_pct` | int or null | % | Fill virtual energy to this; null for a car without energy |
| `new_tyres` | bool or null | | Fit new tyres; null with no wear rate |
| `corners` | list | | Only on a stop of a saved race plan that changes some tyres: the corners, FL FR RL RR (`["FL", "FR"]`: "Front Mediums. Keep Rears."). Never on a change of kind (All New Wets). Absent: all four when `new_tyres` |
| `est_stop_s` | int | s | Estimated time lost at this stop, pit lane included |
| `fuel_ratio` | number or null | | The fuel ratio to set for the stint after this stop (fuel-ratio cars only; see `player.ratio_mode`). The pit screen then shows "Energy to 85% · ratio 0.95" instead of litres. |
| `fuel_after_l` | number or null | L | Fuel in the tank after the stop: energy target x ratio, capped at the tank (fuel-ratio cars only) |
| `rejoin` | object or null | | Where the car comes out after this stop (below). Null with no lap time to go on yet. Worked out again on every update. |
| `swap_to` | string or null | | Team races: the driver who gets in at this stop; null when it is not a driver swap (always null with one driver). The main page lists "Lap 44: swap to Test Driver 2"; the pit screen shows "DRIVER CHANGE"; the voice adds "Driver change." |
| `swap_extra_s` | number or null | s | Team races: what the swap adds to this stop (0 when hidden under the refuelling; already in `est_stop_s`). Null when not a swap. |
| `compound`, `compound_name` | string or null | | With a change of tyre kind: the kind and the game's name fitted from this stop on; null before it, or with no change |
| `compound_change` | bool | | This is the stop that changes the kind (new tyres of it). The plan card says "new tyres (Wets)", the pit screen and the voice "All New Wets" (`setup.tyres`): by `compound_name`, else as the plans name the kind with no name ("Mediums" for slicks, never "Slicks"). |
| `repair_s` | int | s | Only on a plan's first stop, and only while there is damage to repair (`damage.repair_s` above 0): the seconds the repair adds, whole. Already in `est_stop_s` and the plan's `est_time_cost_s`. Absent otherwise. The plan card shows "repair +25 s" before "about N s". |
| `rain` | object or null | | Only in a Le Mans Ultimate race with the game's forecast (absent otherwise): the forecast mark of the stint after this stop, `{"pct": the highest chance of rain in it, 20 or more, "from_lap": the first lap it covers}`, or null |

`rejoin` (see [STRATEGY.md](STRATEGY.md#where-you-come-out-after-a-stop)): a car
in the pit lane now is counted with its stop, a car due in before then (the
rival-stop model: its stints, its class's stops, earlier races here; never your
plan) is taken to stop at the end of that lap with its own stand, and the others
are taken to stay out, so it is an estimate and the pages mark it "est.".

| Key | Type | Unit | Meaning |
|---|---|---|---|
| `place` | int | | Overall place on leaving the pit lane |
| `class_place` | int | | Place in the player's class |
| `ahead`, `behind` | object or null | | The cars one place up and one place down then (by race order, so a lapped car alongside on the road is behind): `{id, number, cls, gap_s}`. Null when there is none (leading, or last). |
| `class_ahead`, `class_behind` | object or null | | The same within the player's class |
| `t_s` | number | s | Seconds from now until the car comes out (to the line of the stop's lap) |
| `lo`, `hi`, `class_lo`, `class_hi` | int | | The range of the place (overall and in class): a car is counted surely ahead or behind only if it is so however early or late in its range it stops and however long it stands (its stand -/+ its spread). Equal to `place` when every car is sure. Said "Rejoin P6 to P9." (two places or more), "Rejoin about P7." (one) |
| `unknown` | int | | Cars of the class counted ahead whose next stop is not known (taken to stay out) and that a stop would put behind. Above 0: "Rejoin P7 if the cars ahead stay out." |
| `fill_extra_s`, `fill_from` | number, string | s | Only without a game stop estimate (iRacing) and no plan locked, from a lap out: how much longer the stop stands with what the pit menu may put in than with the plan's fill, and what that is: `"menu"` (iRacing's `PitSvFuel` with fuel ticked) or `"full"` (a full tank: the menu not read). `hi` and `class_hi` then reach the place after that fill. Absent otherwise |
| `cycle` | object or null | | On a plan's stop: the place once the cars counted ahead as the car comes out, and due in before its next stop, have stopped: `{place, class_place, lo, hi, class_lo, class_hi, unknown, class_unknown, t_s, cars (their numbers), estimate: true}`. Every car out of its stop laps quicker by its fade x the age of the tyres its pace was measured on, and slower each lap after; every car is slower than its pace on the way to its stop by its fade. `lo`, `hi`: over the stands -/+ their spread and the earliest and latest stop laps, and better by the cars ahead with no stop known. The same sum as the undercut's `after`. Null unless better than `place`. Said "Rejoin P14, about P4 after the stops." ("P3 to P6 after the stops" with a range of two places or more) |
| `gap_s` (in each of those) | number | s | The time the car behind needs to reach where the car ahead is: at the player's pace for `ahead`, at that car's pace for `behind` |

Example, from `Simulator(race_minutes=40, seed=3)` on lap 9, Run long's stop at
the end of lap 13 (about 67 s):

```json
"rejoin": {"place": 7, "class_place": 7,
           "ahead": {"id": 3, "number": "42", "cls": "Hypercar", "gap_s": 68.0},
           "behind": {"id": 7, "number": "40", "cls": "LMP2", "gap_s": 18.4},
           "class_ahead": {"id": 3, "number": "42", "cls": "Hypercar", "gap_s": 68.0},
           "class_behind": null}
```

Pages: each plan card shows where its first stop comes out, here "out P7 (P7 in
class) est." (the simulated race has three classes; with one class, "out P7
est."), and "Comes out 68.0 s behind #42 · 18.4 s ahead of #40". The pit screen
shows "Out P7 (P7 in class)" in big type for `next_stop.take`, with a small
"est.".

### guide

The locked plan, re-worked on every update; null when nothing is locked.

| Key | Type | Meaning |
|---|---|---|
| `key`, `name` | string | The locked plan (after its stop, "Pit now", an undercut, a cover and some tyre plans become "Run long") |
| `phase` | string | `"run"` (counting down), `"box"` (pit this lap, or now), `"pit"` (in the pits), `"done"` (no more stops) |
| `headline` | string | "Box in 4 laps", "Box next lap", "BOX THIS LAP", "BOX NOW", "In the pits", "No more stops" |
| `sub` | string | One line under it, e.g. "Pit at the end of lap 13." |
| `stop_lap`, `laps_until` | int or null | The next stop and laps until it |
| `take` | object or null | What to take at that stop (a stop object, as in plans). In the pits (`phase` `"pit"`) it is the stop under way, and its `rejoin` is where the car comes out of it. |
| `then` | list of int | Later stop laps |
| `stops` | list | Every stop to the finish on the locked plan, as in plans, each with its `rejoin`; `take` is the first. Empty in the pits, at "BOX NOW" and when no stop is left. |
| `stop_count` | int | Stops left on the plan |
| `tyre_risk` | bool or null | As in plans |
| `warning` | string or null | e.g. a missed stop, or "Cannot reach lap 13 on the fuel you have. Box by the end of lap 12."; with a race plan followed, "No wets after all." ("No Mediums after all." back to the dry kind) through the lap after the crossover's call for the other tyres at the next stop dropped before that stop |
| `alt` | object or null | `{id, name, gain_s}`: another plan has been at least 10 s quicker on estimate (beyond what was accepted when locking) for 8 s. The main page offers a switch. When the crossover says box for other tyres and the locked plan stops later, the "Box for wets" plan is offered here at once. |
| `save` | object or null | For a saving plan: `{fuel_target (L/lap), energy_target (%/lap or null), still_to_find_pct}` |
| `drivers`, `drivers_note` | list or null, string or null | As in plans, for the locked plan; null with one driver |

With nothing locked, a race plan that is followed gives the same guide with
`key` `"raceplan"` and `name` `"Race plan: Long first"`, and a practice data
run one with `key` `"datarun"`, `name` `"Practice data run"` and `headline`
`"Data run"` (its `sub` is the run's note). The pages tell them from a locked
plan by the key, and show no Unlock button for them.

### track_guide

Track Guide Mode (trackguide.py; the start window's **Mode**, `--mode
track-guide`). Null in race engineer mode (and not in its waiting state at
all). In Track Guide Mode it is always an object, in the waiting state too
(`status` `"waiting"`, `warmup` at "Out lap", `corners` 0, the rest null).
While it is an object with `on` true, Main and Pit draw only the track guide,
and Stops, Review and Setup a cover.

```json
{"on": true, "status": "guiding", "reason": null,
 "warmup": {"crossings": 4, "label": "Done"},
 "layout": "Fuji Speedway - Grand Prix Circuit",
 "next": {"n": "1", "name": "TGR Corner", "say": "TGR Corner", "dir": "right",
          "tip": "Brake hard, trail the brakes to the apex.",
          "line": "TGR Corner. Brake hard, trail the brakes to the apex.",
          "dist_m": 412, "key": true},
 "last": "Track guide on.", "corners": 16}
```

| Key | Type | Meaning |
|---|---|---|
| `on` | bool | Always true: the app was started in Track Guide Mode |
| `status` | string | `"waiting"` (no run yet: the car has not left the pits, or it is back in the garage), `"warmup"` (the out-lap and 3 laps), `"learning"` (the warm-up is done but the corners are not lined up with the driver's laps yet), `"guiding"` (tips are said), `"disabled"`, or `"no_data"` (no guide for this layout, or the layout is not known) |
| `reason` | string or null | With `"disabled"`: "It works in Le Mans Ultimate only for now.", "It works only in practice or a test day." or "Another car is on track.", kept for the rest of the session. With `"no_data"`: "No track guide for this layout yet." Else null |
| `warmup` | object | `crossings`, 0 to 4: the car's own crossings of the start line on track since it left the pits (never the game's lap number). `label`: "Out lap", "Lap 1 of 3", "Lap 2 of 3", "Lap 3 of 3", then "Done" |
| `layout` | string or null | The circuit and layout in words (the packed file's `title`); null when the layout is not known |
| `next` | object or null | Only while `"guiding"`: the nearest corner ahead. `n` (its number as said, "1", "8A"; null with none), `name` (the research name, or null), `say` (as she calls it: the short name, else "Turn n"), `dir` (the word: "left", "right", "kink", "chicane", "right then left", "left then right"; null with none), `tip` (this lap's tip without the name; null with none), `line` (the whole line as it would be said; null for a corner that is not spoken), `dist_m` (metres to the corner: its slowest point on the driver's laps, or its place from the research when no slow-down was found for it) and `key` (one of the lap's main braking corners) |
| `last` | string or null | The last guide line given to the voice this session: the opening call, "Track guide on.", "Track Guide Mode disabled." or a tip |
| `corners` | int | The layout's corners placed on the lap once the line-up with the driver's laps is accepted; 0 before |

The lines themselves go to the voice as info calls with the one tag `guide`.
Every other line is stopped before the voice in this mode (the radio log has
it as dropped, why "track guide mode"), but the pit limiter's calls, a
puncture, a lost wheel or bodywork and a failed tyre in their short words
(the warning and "Box this lap."), and the voice key and the voice test.

### baseline

The race plan the engineer was given ([POST /api/plan](#post-apiplan), in a
race at the plan's game and track, in its class), or in practice the data run's own plan.
Null with no plan, and null for a race plan outside a race or a data run's
plan in one.

```json
{"key": "raceplan", "name": "Long first", "shape": "long_first",
 "status": "following", "stop_laps": [16, 46, 76], "next_lap": 16,
 "changed": {"n": 1, "at_lap": 14,
             "why": "Cannot reach lap 22 on the fuel you have.",
             "from": [22, 52, 82], "to": [16, 46, 76]},
 "note": null, "n": 1}
```

| Key | Type | Meaning |
|---|---|---|
| `key` | string | `"raceplan"` (the race plan: picked with Execute Race Plan, or given to POST /api/plan) or `"datarun"` (the practice data run's one stop) |
| `name`, `shape` | string | The plan's name (a saved plan's own, "ELMS Super 60 Spa", else the spread's, "Long first") and the spread's key (`"long_first"`) |
| `status` | string | `"waiting"` (no burn figure to work it on yet: the first clean lap has not been driven), `"following"`, `"suspended"` (a plan the driver locked comes first; unlocking goes back to it) or `"done"` (let go, with `note` saying why, or the session is over) |
| `stop_laps` | list of int | The planned stops still to make |
| `next_lap` | int or null | The first of them; null with none left or when `status` is `"done"` |
| `changed` | object or null | The latest time the plan was placed again: `n` (which change, counted over the session), `at_lap`, `why` (plain words, for example "Cannot reach lap 22 on the fuel you have.", "Not enough energy to reach the finish without another stop.", "A stint is now longer than the car can go on a full load.", "The race is shorter than planned.", "Stopped for wets on lap 10.", "Stopped for Mediums on lap 26.", "The tyres will not last to the finish." or "The tyres will not last to lap 33." (the tyres on the car will not reach the next tyre stop or the flag inside the wear limit at the wear this set has measured: a stop for new tyres is made, brought forward or added), "Lap 22 went by with another plan locked."), `from` and `to` (the stop laps before and after). Null until it has changed. The pages show it on `at_lap` and the lap after. |
| `note` | string or null | Why it was let go: "Race plan no longer fits: back to the engineer's own plans" ("Data run plan no longer fits: ..." for a data run's) |
| `n` | int | Which plan this is of those given this session (a new plan, or a clear, starts the calls afresh) |
| `kind` | string | Only when the plan says the conditions it was made in: `"dry"` or `"wet"` (a saved plan's own `kind`) |
| `wet_start` | bool | With `kind` only: true when a plan made dry is followed in a race that started on a wet track (10% wet or more on lap 1). The voice says so once |

A race 1 or 2 laps longer than the race plan was made for (laps or minutes)
is followed as given: every plan has room for `raceplan.EXTRA_LAPS` (2) laps
more in its last stint, so `changed` stays null. One 3 or more laps longer can
have the plan spread again with a short extra stop; `changed` says so and the
voice says "Plan changed" (rarely, about once in 93 simulated races to the
clock, a race only 2 laps longer reads 3 until its stops are made and does the
same). In the rain, with only a race plan followed,
"Box for wets" goes through as with no plan, and the plan is then spread again
over the rest of the race ("Stopped for wets on lap 10."). Once the weather has
changed, a plan as saved can be spread to fewer stops ("Fewer stops are needed
now.").

### forecast

Le Mans Ultimate's own forecast for the race (`GET /rest/sessions/weather`,
about once a minute: `lmu_source.parse_forecast`, `weather.forecast_view`).
Only ever a chance of rain, marked as the game's: it marks plan stints
(`plans[].rain_text`, `race_brief.stops[].rain`) and gives Bernie's race brief
one line; it never changes a plan or makes a call. **Not yet seen live:** the
field names are other tools' reading of the game.

```json
{"from": "game", "points": [{"at": 0.0, "rain_pct": 0}, {"at": 0.25, "rain_pct": 10},
 {"at": 0.5, "rain_pct": 40}, {"at": 0.75, "rain_pct": 40}, {"at": 1.0, "rain_pct": 20}],
 "peak": {"pct": 40, "at": 0.5, "words": "at half distance"},
 "text": "Game's forecast: rain 40% at half distance", "line": "Rain 40 percent forecast at half distance."}
```

| Key | Type | Meaning |
|---|---|---|
| `from` | string | Always `"game"`: the game's own forecast |
| `points` | list | The race's points that read, in order: `at` (0 to 1 of the race: the start, a quarter, half, three-quarter distance, the finish) and `rain_pct` (the chance of rain, 0 to 100). A point's chance holds to the next point |
| `peak` | object or null | The first point with the highest chance, when that is 20% or more: `pct`, `at`, `words` ("at half distance"); null for a forecast with no rain in it |
| `text` | string | For the cards: "Game's forecast: rain 40% at half distance", or "Game's forecast: no rain" |
| `line` | string | What Bernie's race brief says: "Rain 40 percent forecast at half distance."; "" with no rain in it |

### race_brief

The race plan as Main's RACE BRIEF card shows it and Bernie says it, in
practice (sessions 1 to 4), qualifying (5 to 8) and warm-up (9) only: null
with no race plan, for a plan for another game, in a race, on a test day (0)
and in the waiting state. It is worked out again from the figures the plan was
saved with (`raceday.brief`), the start load held and the tyres as saved, so
its fills are what the race will call; a race plan whose saved plan has gone
(or was given in full) is worked out from the plan alone, with all four tyres
or none at each stop and the worst tyre's wear.

```json
{"status": "ok", "session": 6, "asked": 1, "car_words": null,
 "id": "0123456789ab", "title": "ELMS Super 60 Example", "letter": "A", "plan_name": "Fewest stops",
 "game": "lmu", "track": "Example Circuit", "car": "Example GT3", "cls": "GT3", "kind": "dry",
 "race": {"laps": null, "minutes": 60.0}, "race_laps": 27, "timed": true, "formation_laps": 1.0,
 "stop_laps": [17], "ok": true, "reasons": [], "wear": "corners",
 "start": {"energy_pct": 100, "energy_laps": 19.2, "fuel_ratio": 0.92, "fuel_l": 92.0,
           "fuel_laps": 32.1, "tyres": "All New Mediums"},
 "stops": [{"n": 1, "lap": 17, "window": [15, 19], "energy_pct": 60, "energy_laps": 11.5,
            "fuel_ratio": 0.92, "fuel_l": 55.2, "fuel_laps": 19.2, "add_l": 14.9,
            "wear": {"FL": 43.2, "FR": 45.9, "RL": 31.5, "RR": 32.4},
            "left": {"FL": 57, "FR": 54, "RL": 68, "RR": 68},
            "corners": [], "tyres": "Keep These Tyres",
            "wet": {"energy_pct": 60, "energy_laps": 11.5, "fuel_ratio": 0.92, "fuel_l": 55.2,
                    "fuel_laps": 19.2, "laps": 9, "tyres": "All New Wets", "estimate": true}}],
 "flag": {"lap": 27, "wear": {"FL": 67.2, "FR": 71.4, "RL": 49.0, "RR": 50.4},
          "left": {"FL": 33, "FR": 29, "RL": 51, "RR": 50}}}
```

| Key | Type | Meaning |
|---|---|---|
| `status` | string | `"ok"`; `"wrong_track"` or `"wrong_class"` for a plan made for another track or class, with only `title` and `words` ("Race plan ELMS Super 60 Example is for Spa, not this track.", "... is for LMP2, not this class."), said once |
| `session` | int | The game's session number now |
| `asked` | int | Execute Race Plan's presses this session (0 none): each one says the full brief again |
| `car_words` | string or null | The same class in another car: "Plan made in the Example GT3; you're in the Other GT3: fuel figures may differ." (said once) |
| `id`, `title`, `letter`, `plan_name` | | The saved plan's id and name, and A, B or C with its name ("Fewest stops"); `letter` null for a plan from the race plan file alone |
| `race`, `race_laps`, `timed`, `formation_laps` | | The race length given, the laps it comes to (a race in minutes, on the plan's lap time), whether it is timed, the formation laps |
| `ok`, `reasons` | bool, list | Whether the plan works on its figures, and up to three lines why not |
| `wear` | string or null | `"corners"` (each corner's wear), `"worst"` (the worst tyre's only) or null (no wear figure) |
| `start` | object | The load to start on, in the game's order: `energy_pct`, `energy_laps`, `fuel_ratio`, `fuel_l` (the litres the cockpit shows), `fuel_laps`; then `tyres` |
| `stops` | list | Each stop: `n`, `lap`, `window` (`[earliest, latest]` or null), the fill in the game's order (`energy_pct`, `energy_laps`, `fuel_ratio`, `fuel_l` after it, `fuel_laps`, `add_l` put in), `wear` when it boxes (`{"FL", "FR", "RL", "RR"}`, or `{"worst"}`: % WORN, for the sums only, never shown), `left` (the same as whole % LEFT, a new tyre 100, as the game shows tread: what Main's card shows, "Tyres left" over "FL 57%  FR 54%", and Bernie says, "Tyres about 54 percent left, front right the lowest."; past the limit never the limit: 75.4% worn is 24), `corners` (the tyres changed, FL FR RL RR), `tyres` (the exact words: "All New Mediums", "Front Mediums. Keep Rears.", "Just Front Left.", "Keep These Tyres"), `why` (why those tyres, clauses split by ", ": "Rears 70% left: kept, 55% left at the flag", "All four kept, front right 43% left at lap 18", "Rears 50% left: new, 19% left at the flag if kept", "Rears 70% left: new as well, 7 s quicker"; "" when not known) and `wet` |
| `start.rain`, `stops[].rain` | object or null | Only with the game's forecast for the race (`raceday.brief_forecast`; absent with none): the forecast mark of the stint after the start or the stop, `{"pct", "from_lap"}` (the highest chance of rain forecast in it, 20 or more, and the first lap it covers), or null. Placed by laps of the race from its own start, never by this session's clock. Main draws it in teal over the stop's "if wet" fill, "Forecast rain 40% from lap 18" |
| `forecast` | object | Only with the game's forecast for the race (absent with none): as [forecast](#forecast). Main's card note says its `text`; Bernie's brief says its `line` |
| `stops[].wet` | object or null | The stop's "if wet" fill: All New Wets there and the fill for the stint to the next stop (or the flag), in the game's order: `energy_pct`, `energy_laps`, `fuel_ratio`, `fuel_l` (null where the car has no virtual energy), `fuel_laps`; `laps` the stint, `tyres` ("All New Wets", by the car's own wet tyre name) and `estimate`: false when worked on wet figures (the car book's, kept with the saved plan as `wet_fig`, or the plan's own when it was made from wet practice), true when on the dry burn with the lap 10% slower. Null for a car without wets, a race without them, or a plan that could not be worked out. Main draws it in teal under the stop's tyre call ("If wet: Energy 55% · 10 laps", "Ratio 0.92 · 51 L (estimate)") |
| `flag` | object or null | The flag's lap, the wear there (`wear`, % worn), the same as whole % left (`left`), the corners new since the last stop (`new`, FL FR RL RR; [] with no stop or none changed at the last) and the line saying so (`text`: "Flag: new fronts FL 64% FR 58% · rears RL 61% RR 55%", "Flag: all four new FL ...", "Flag: tyres left FL ..."; "" with no wear figure). Main draws `text` on two lines ("Flag: new fronts FL 64% FR 58%" over "rears RL 61% RR 55%") under "FLAG L27"; a brief from before it was kept: "Tyres left" over "FL 33%  FR 29%" from `left` |

Main's RACE BRIEF card draws each stop's `why` under its tyre call, one clause
a line, in grey.

What Bernie says from it (pitcalls.py `brief_calls`), each once a session: the
full brief on joining at the plan's track in the garage or the pits, and at
each press, wherever the car is; the reminder with 5 minutes (between 300 and
240 s) and 2 minutes (120 to 60 s) left in practice and qualifying, not
warm-up; the one line for another track, class or car. The repeat key says
the short brief: the start load and the box laps. The full brief ends with the
first stop's wet fill, once and short: "If it rains, the first wet stop is
about 55 percent." ("... about 23 litres in the tank." for a car on litres;
with the game's forecast, the first stop it marks, after its one line "Rain 40
percent forecast at half distance.", and a later stop by its lap: "If it rains,
the wet stop on box lap 18 is about 55 percent.");
not with no wet fill, and never in the short brief or the reminders.

### data_run

The practice data run ([POST /api/datarun](#post-apidatarun)); null when none
is on. There are two kinds of run, and both are needed for each car, track
and kind of tyre: `"60"` starts light (the first stint's laps and a margin)
and fills to 100% at the stop; `"90"` starts full and tops up to 100% at the
stop. Both stops take four new tyres. This one is in the garage of a 60
minute session, before driving out:

```json
{"on": true, "phase": "garage",
 "session": "60", "minutes": 60, "session_done": false,
 "sessions": {"60": null, "90": "2026-12-18"},
 "start": {"energy_pct": 53, "energy_laps": 17.7, "fuel_ratio": 0.99,
           "fuel_l": 52.5, "fuel_laps": 20.2, "ratio_from": "menu",
           "fill": "light", "margin_laps": 1.5, "fill_why": null, "seen": null},
 "stop": {"energy_to_pct": 100, "energy_laps": 33.3, "fuel_ratio": 0.99,
          "fuel_l": 99.0, "fuel_laps": 38.1, "ratio_from": "menu",
          "new_tyres": true, "fill": "full", "lap": 16, "made": false},
 "laps": {"done": 0, "clean": 0, "plan": [16, 16]},
 "checks": [{"key": "fuel_ratio_lap", "label": "Fuel ratio", "state": "waiting",
             "v": null, "unit": "", "n": null, "need": "5 clean laps"},
            {"key": "capacity_l", "label": "Tank size", "state": "game",
             "v": 100.0, "unit": "L", "n": null, "need": "Read from the game"}],
 "note": "Set the car as shown, then drive out.",
 "car": "Example GT3", "car_known": true}
```

(two of the twelve `checks` shown.)

| Key | Type | Meaning |
|---|---|---|
| `on` | bool | A run is on. It stays true once the run is done (`phase` `"done"`), until it is switched off. |
| `phase` | string | `"garage"` (set the car, drive out), `"run1"` (first stint), `"box"` (the stop is due or under way), `"run2"` (second stint), `"done"` |
| `session` | string or null | The kind of run: `"60"` or `"90"`: the `minutes` posted, else worked out from the game's clock (74 minutes or more, 75 less a minute for the moment since the press: `"90"`; less, or no clock: `"60"`). With no clock read yet it shows `"60"` and is not fixed: a clock read while the car is still in the garage decides it; it is fixed once a clock is read, the start line is said (it waits up to 5 seconds for a clock) or the car leaves the pits. Null before the run's first update. |
| `minutes` | int or null | The minutes posted (60 or 90); null for a run started without them |
| `session_done` | bool | The run was completed by its plan (the stop made, the second stint driven to the end of the plan). A `"60"` that started full counts when Bernie called the full start (`start.how` `"full_called"`, `start.fill_why` set); one the driver took out full against her light call (`start.how` `"full_driver"`) counts only when it measured the lap time per litre all the same. Only then does the car book count the session as done. False for a run stopped early or cut short by the session's end (in Le Mans Ultimate a stint 2 that the clock left one lap short of its plan, with that last lap finished at the line, is not cut short: it is the end of the plan), and for a driver's full `"60"` with no lap time per litre: its end line says "A full start against my light call is not the 60 minute session." |
| `sessions` | object | `{"60": date or null, "90": date or null}`: the sessions completed for this car here, from the car book when the run began, with this run's own day once `session_done` |
| `start` | object or null | Null until the run has read the car (its first update). Then what to set in the garage, in the game's order: `energy_pct`, `energy_laps`, `fuel_ratio`, `fuel_l` (energy % x ratio: what the game should show), `fuel_laps`. A car without virtual energy has `fuel_l` and `fuel_laps` only, the rest null. `ratio_from`: `"measured"` (an earlier run in this car here), `"menu"` (what the pit menu is set to now) or null. `fill`: `"light"` (the 60 kind: the first stint's laps and `margin_laps` more) or `"full"`. `margin_laps`: 1.5 when the burn is known (the car book's measured figures, or this session's own laps), 4.5 on a first run (earlier sessions' figures only); null for a full start. The light start is a quarter lighter than a full load at least (and 15 litres or more): the first stint (`laps.plan`) is cut shorter than half the session for that, to 7 laps at the least. Until this session has a counted lap of its own the burn planned on is the car book's measured one when there is one, not earlier sessions'. `fill_why`: for a 60 kind that has to start full, the words said: no lap time or no burn known yet ("Not enough known yet for a light start: start full."), or a light start would leave a first stint under 7 laps ("A light start would leave too short a first stint here: start full."); else null. The garage `note` starts with it too. A `"menu"` ratio is never said as the car's: the start line says "I will read the fuel ratio from the car and measure it." in place of the ratio and the litres, and the pit screen shows "Fuel Ratio: read from the car". `seen`: null in the garage, then the load as the car reads it out of the pits, once moving at 10 m/s or more on the out-lap (read again there when the fuel rises by more than 1 L): `{"energy_pct", "fuel_l", "fuel_ratio"` (litres over energy %), `"set_ratio"` (the ratio Bernie gave, else the pit menu's, or null), `"set_from"` (`"said"`, `"menu"` or null)`}`. `how`: null until `seen`, then `"light"`, `"full_called"` (Bernie called the full start: every `"90"`, and a `"60"` with `fill_why`) or `"full_driver"` (she called a light start and the car left more than 5% of energy heavier, and no longer light). A figure that is not known yet (the laps, before the burn is known) is null. |
| `ratio_on` | number or null | The ratio the car is on now, as the car reads it (stint 2's `stop.seen` once read, else `start.seen`); never the pit menu's. Null until read. |
| `stop` | object or null | The one stop: `lap` (box at the end of it), `energy_to_pct` (always 100 for a car with virtual energy), `energy_laps`, `fuel_ratio`, `fuel_l` (in the tank after it: the full load), `fuel_laps`, `ratio_from`, `new_tyres` (always true), `fill` (always `"full"`: a fill to 100%, so fuel always goes in), `made`. Once made it also has `still_s` (time stood still, measured), `game_s` (the game's own estimate for it), `fuel_added_l` and `energy_added_pct`, and once the car is read out of the pits after it, `seen` (as `start.seen`, with `set_from` `"said"`: the ratio the stop asked for). Stint 1's `start.seen` is never written over by it. Null when there is no time for a stop. When the laps show the load will not reach the planned stop, `lap` is brought earlier and Bernie says so (`datarun_moved` in [data_run_calls](#data_run_calls)). The box call's take for it carries `full_tank: true` for a car without virtual energy, said "Fuel, full tank." |
| `laps` | object | `done` (laps completed in the run), `clean` (of those, counted), `plan` (the two stints' lengths) |
| `checks` | list | The checklist, one row a figure: `key`, `label`, `state` (`"waiting"`, `"measured"`, `"game"`, or `"assumed"` once the run is done without it), `v`, `unit`, `n` (the laps it rests on), `need` (what it takes, in plain words). Twelve rows for a car with virtual energy, nine for one without (no fuel ratio, energy per lap or top of the ratio menu). Keys: `fuel_ratio_lap`, `fuel_per_lap`, `energy_per_lap`, `lap_s`, `wear_per_lap`, `fade_s_per_lap`, `fuel_s_per_l`, `cold_tyre_s`, `pit_lane_loss_s`, `stand`, `capacity_l`, `fuel_ratio_max`. |
| `note` | string | Where the run is, in plain words ("Stint 1 of 2. Box at the end of lap 17."). Once the run is done it ends with what became of the figures: "Saved in the car book.", "The car book could not be written: these figures are not saved." or "Not saved: the app has no logs folder to keep a car book in." The figures are written to the car book as the run goes too (once the first are measured, after every lap and at the stop: one run in the book however often written, never a session done until the run is completed by its plan), so a run cut off by the app being closed or stopped has them up to its last lap. |
| `car`, `car_known` | string, bool | The car model the figures are kept under; `car_known` false when the game gave none and the class is used |

### data_run_calls

The lines of this session's latest data run for the voice. It stays after the
run is switched off, so the last line is still said. Null before any run.

| Key | Type | Meaning |
|---|---|---|
| `n` | int | Which run of the session |
| `lines` | list | `{"key", "text", "at_s"}`: `key` is `"datarun_start"` ("Practice data run, 60 minutes. Virtual energy 50 percent, 16 laps. Fuel ratio 0.99. You should see 50 litres. One stop, I will call it."; with only the pit menu's ratio known, "I will read the fuel ratio from the car and measure it." in place of the ratio and the litres), `"datarun_seen"` (the out-lap check, once the car is read out of the pits: "The car reads virtual energy 100 percent. Fuel ratio 0.60. 60 litres. The fuel runs out first. Box at the end of lap 14.", with "Not the 0.60 in the pit menu: the run follows the car." or "Not the 0.82 I gave: ..." when the car reads another ratio; out again after a return to the garage it is `"datarun_seen_g2"`, and so on), `"datarun_plan"` (the lap to box on, when the out-lap check could not say it yet because no lap time or burn was known: "The fuel runs out first. Box at the end of lap 14.", said once the stop is first planned; after a return to the garage `"datarun_plan_g2"`), `"datarun_seen2"` (the same after the stop, only when the car does not read the ratio the stop asked for), `"datarun_ratio"` ("This car needs fuel ratio 0.82. You are on 0.60: the fuel runs out before the energy. Set 0.82 at the stop. All New Mediums.": the ratio needed, the ratio the car reads (`ratio_on`), "the energy runs out before the fuel" when that is higher, "You are on 0.82: right." within 0.02, that sentence left out when not known, "The car reads 0.85, not the 0.60 in the pit menu" (or "not the 0.82 I gave") in place of "You are on" when the car's ratio is not the one set, then the stop's ratio and tyres while the stop is still to come), `"datarun_moved"` ("Box earlier, at the end of lap 11: the energy will not last to lap 14."; a second move is `"datarun_moved2"`, and so on), `"datarun_garage"` ("That was the garage, not a pit stop."; a second return is `"datarun_garage2"`, and so on), `"datarun_wait"` ("Data run: box to start it.", for a run turned on out on the track) or `"datarun_done"` ("Data run complete. ..." after both stints, "Data run ended. ... Kept in the car book." when it ended early (the stop, the flag, the game gone, the app closed; "Kept in the car book." left out when the car book could not be written), then which sessions are done: "60 minute session done. 90 minute session still to do." or "Both practice sessions done."); `text` the words; `at_s` the session time the line was made. Each is said once a run. The litres in these lines are whole litres; the plan counts on the 0.1 L the driver sets. |
| `note` | string or null | What became of the run's figures, or of the run after a fault, in plain words |

### data_run_sessions

The two practice data run sessions for the session's own car, track and kind
of tyre, from the car book, whether or not a run is on. For a screen that
wants to say what is still to do (a warning before a race, for example).
Read again at most every 10 seconds and straight after a run is saved; a run
of this session that is done and completed its session counts at once.

```json
{"track": "Example Circuit", "car": "Example GT3", "car_known": true,
 "kind": "dry", "sessions": {"60": "2026-12-20", "90": null},
 "missing": ["90"], "both_done": false,
 "done_words": "60 minute session done", "todo_words": "90 minute session still to do"}
```

| Key | Type | Meaning |
|---|---|---|
| `track`, `car`, `car_known`, `kind` | string, string, bool, string | The entry looked up: the car model, else the class (`car_known` false) |
| `sessions` | object | `{"60": date or null, "90": date or null}`: the day each session was last completed by its plan (`YYYY-MM-DD`). A `"60"` that started full counts when Bernie called the full start; one the driver took out full against her light call leaves `"60"` as it was, unless it measured the lap time per litre ([data_run](#data_run) `session_done`) |
| `missing` | list | The sessions still to do, `"60"` first: `[]` when both are done |
| `done_words` | string | What is done, as Main's large green line says it: `"60 minute session done"`, `"90 minute session done"`, `"60 and 90 minute sessions done"`, or `""` |
| `todo_words` | string | Only what is still to do, as Main's amber line says it: `"90 minute session still to do"`, `"60 minute session still to do"`, `"60 and 90 minute sessions still to do"`, or `""` when both are done |
| `both_done` | bool | Both sessions are done |

### bernie

Ask Bernie: the switch, where an ask has got to, and the plan on offer.

| Key | Type | Meaning |
|---|---|---|
| `on` | bool | Switched on (the start window's tick, `--ask-bernie`) |
| `phase` | string | `"idle"`, `"checking"` (asked: being worked out, Claude perhaps asked; meanwhile, at most 20 s from asking Claude, the routine calls wait and the safety calls go: below) or `"offered"` (said, waiting for the lock) |
| `claude` | bool | Claude will work the plan out (a key loaded, `"ready"` or `"failed"`: a failed link is tried again; not `--no-claude`): the pit screen's "✓ API" beside the ASK BERNIE button's name (never under it, where only the state words go). |
| `key` | object | The "Key loaded" tick, as `claude_key` in [GET /api/health](#get-apihealth) |
| `plan` | object or null | The plan on offer: `box_lap`, `box_words` ("Box next lap", or "Box this lap" once the car is on that lap: worked out on the lap in progress), `fuel_l` (litres to add; null with a fuel ratio), `fuel_ratio`, `energy_to_pct`, `new_tyres`, `corners` (`["FL", "FR", "RL", "RR"]`, some or none), `compound` (`"dry"`, `"inter"`, `"wet"` when it changes, else null), `damage`, `repair`, `repair_s`, `stop_s` (the whole stop: `lane_s` + `stand_s` + the repair), `lane_s`, `stand_s`, `rejoin` (`{"place", "multi" (the place is in class), "lo", "hi", "t_s", "ahead": {"car", "gap_s"}, "behind": {...}}` or null), `stops_after`, `next_stop_lap`, `compare` (`{"name": "plan A", "delta_s", "est_time_cost_s"}`, + slower than the plan in force; a locked plan that is not A, B or C is "the locked plan, <name>", compared as it is followed now), `source` (`"claude"`, `"calculated"` or `"fallback"`), `headline` (the app's: its box words; Claude's: its own words, as it gave them, when every figure in them is the plan's own or the race picture's (`claudewords.py`), else the app's own for Claude's choices, the box words and the tyres as the box calls say them: "Box next lap. All New Mediums."), `reason` (the sentences of Claude's short reason that agree with the plan's figures, never said; null when none does, and for the app's own plan), `tyres` (the tyres in the words the plan is said in, `bernie.tyre_words` without its last full stop: "All New Mediums", "Front Mediums. Keep Rears", "Keep These Tyres"; a change of kind by the car's own compound name, never "Slicks"; the Pit screen shows it) and `head`, the line both pages show: the box words first, then Claude's headline when it adds something, with Claude's own word on when to box taken out, so it never says "Box next lap" after the line ("Box this lap · Two lefts"). Null when nothing is on offer. |
| `source` | string or null | Where the plan on offer came from |
| `lock_left_s` | number or null | Seconds left to lock it; null while it is still being said |
| `window_s` | number | The time to lock: 15 |
| `last` | object or null | How the last offer ended: `{"what": "locked", "how", "source", "box_lap"}`, `{"what": "lapsed", "source", "box_lap"}` or `{"what": "missed", "how", "source", "box_lap"}` (a lock after the box lap had gone by: nothing locked) |

What of Claude's words did not agree with the plan's own figures (a place, a lap, a car, litres, percent, seconds,
the fuel ratio, the stops left or tyres the plan does not have, or the opposite direction: quicker or slower than
the plan in force, ahead or behind at the rejoin, places gained or lost, box or stay out) is in the radio log: a
`bernie` line with `"what": "reworded"`, `source`, `box_lap`, `headline` (`"app"` when Claude's headline gave way
to the app's own, else `"claude"`) and `dropped`, a list of `{"part": "headline" | "reason", "words", "why"}`
(`tools/radio_log.py` shows each).

An answer that no longer fits is dropped: when Claude's answer is ready (or the call failed, or 20 s are up)
and since Claude was asked the car has gone into the pit lane or made a stop, or has new damage (the damage
level or the repair seconds up by 1 s or more, a new puncture, a wheel or the bodywork off), the app's own plan
is worked out again on the car as it is now and said with `source` `"calculated"`, without "Checking isn't
possible right now, here is my data." (in the pit lane: "In the pits: ask again on the out-lap.", no plan). The
radio log has a `bernie` line `"what": "changed"` with `source` (the answer dropped: `"claude"` or
`"fallback"`), `box_lap` (its box lap), `changes` (what changed, for example `["in the pit lane"]`,
`["damage 0 to 3", "repair 0 s to 25 s"]`, `["puncture RL"]`, `["wheel off FR", "bodywork off"]`),
`lap_now` and `claude_why` (why Claude gave no answer, a failed call or `"no answer in 20 s"`, else null: the
reason stays in the radio log, never said); the `answer` line after it has `why` "the car's situation changed: ..." (`tools/radio_log.py`
shows both).

While the plan is worked out (`phase` `"checking"`, at most 20 s from the moment Claude is asked) the routine
calls wait so the plan cuts none off: the gaps, the lap time, the tyre reports and temperatures, the pace, a new
best sector, the plans read out. The safety calls go as ever: traffic and faster cars, blue flags, yellows,
penalties, the box countdown and the box calls with the rejoin, the pit limiter, a stopped car ahead, punctures,
lost parts, an incident's damage and what it costs, the track limits. Each call that waits has a radio log line
`"event": "held"`, `"why": "Ask Bernie answering"`; once the plan is said it goes if still true (worded again
with the figures of then), or is dropped (`"event": "dropped"`, the lap time `"why": "too old after Ask Bernie"`
when past its 15 s). When the wait ends a `bernie` line `"what": "quiet"` gives `held_s` (how long) and `ended`
(`"plan said"`, `"20 s up"` or `"no plan"`).

Ask Bernie's plan never names a tyre the car does not have (`plan.ask.tyre_kinds` and `tyre_list`, from the
game's list; a GT3 with none is Medium and Wet): Claude's answer that does, in its compound or its
headline, or that changes three tyres or two across the car, is refused and the app's own plan said
(`source` `"fallback"`). With the race plan followed and nothing locked, `compare.name` is
`"your race plan, <name>"`.

Claude makes the call, every number comes from the app: with `source` `"claude"` the plan's choices
(`fuel_l` or `energy_to_pct`, `corners`, `compound`, `repair`, `next_stop_lap`) are Claude's, and
`stop_s`, `stand_s`, `rejoin` (its `lo` and `hi` range kept), `stops_after` and `compare.delta_s` are
the app's own sums for those choices (`bernie.app_sums`: the race walked again by `plans.fixed_plan`
with those choices, the rejoin from the rejoin field of the same update). Claude's answer has no stop
time, rejoin or comparison of its own; one that still carries them is used for its choices only. Where
Claude's choices are the app's own, the app's figures are the plan's as they are. Choices whose fill
does not reach the next stop Claude gives (or the finish, when it gives none) by the app's sums are
refused (`source` `"fallback"`). A `headline` of Claude's that still gives a place or a number of
seconds (`bernie.gives_figures`: "P4", "3rd place", "position 4", "48 s", "8 seconds") is not used: the
plan's `headline` is the app's box words then, and `head` shows only those.

### rain_check

Claude's re-check of the race plan while it is wet (claudecheck.py; section 8 decisions 3 and 4 of the
Race Day Brief plan). Only with the Claude link up (a key, the start window's "Ask Claude to pick
between the plans" tick, not `--no-claude`) and the race plan followed; asked when it turns wet (raining,
or `weather.wetness` 0.10 or more), every 5 laps while wet, on each Ask Bernie press while wet, and once
when it has dried. An answer is taken only through the race plan's own checks (`plans.fixed_plan`).

| Key | Type | Meaning |
|---|---|---|
| `on` | bool | Claude re-checks the plan now (the link up and the race plan followed in a race) |
| `wet` | bool | Raining, or the track 10% wet or more |
| `checking` | bool | A check is with Claude now (30 s at most) |
| `n` | number | Checks asked so far this race |
| `every_laps` | number | 5 |
| `last` | object or null | The last check's outcome: `{"lap", "what", "words", "watch", "n"}`. `what`: `"kept"`, `"changed"` (the plan's stops moved: `"Bernie re-checked the plan: box lap 11."`), `"refused"` (the engine could not drive it: "Bernie's change did not work out: plan kept."), `"failed"` (no usable answer), `"late"` or `"dropped"` (the race moved on) |
| `note` | string or null | Main's line under the plan, on the check's lap and the next: `words` and "Watch: ..." |
| `swing_n` | number | Weather swings said so far (the call `rain_swing` is said once per new one) |
| `swing_words` | string or null | "The rain is building: Wets may be needed soon." or "The track is drying: Mediums may be needed soon." (the car's own compound name, never "Slicks") |

The radio log has a `bernie` line for each ask (`"what": "rain_ask"`) and each outcome (`"rain_kept"`,
`"rain_changed"` with `to`, the new stops, and the rest).

### pit_times

| Key | Unit | Meaning |
|---|---|---|
| `source` | | `"game"` when Le Mans Ultimate's web API gave its pit timing, `"book"` when one or more of these figures is the practice data run's for this car here (the car book: what the game does not give now, or a time stood still the run measured; the pit times learnt are still seeded with the game's own figures as given), else `"assumed"` |
| `refuel_l_per_s` | L/s | Refuelling rate |
| `energy_pct_per_s` | %/s | Virtual energy refill rate |
| `tyre_change_s` | s | Four-tyre change: on top of refuelling, or alongside it with `tyres_with_fuel` |
| `tyres_with_fuel` | | true in iRacing: the tyres are changed while the fuel goes in, so a stop with both stands the longer of the two (the stop model's rule); false (Le Mans Ultimate, the simulator): on top |
| `stationary_s` | s | Fixed time for the fuel hose, only when fuel goes in |
| `pit_lane_loss_s` | s | Time lost driving the pit lane: measured from your own stops at this track in this class, else the practice data run's (the car book), else learnt from the game's results files, else seen in other cars' stops, else 32 s |
| `pit_lane_loss_source` | | `"game"` only if a source sends this figure itself (the simulator with `exact_pits`); `"measured"` from your stops here once two agree within 4 s (in-lap + out-lap - 2 ordinary laps - the time stood, kept in the track file, `tracks\<track>.json`, under `"pit_lane"`; a stop with a yellow, a hit, a spin or an off on its in-lap or out-lap is not used); `"learnt"` from Le Mans Ultimate's results files (three or more results and drive-through samples that agree, kept in the track file, else the pit times learnt for this track and class, `logs\stand-book.json`); `"book"` (the practice data run's for this car here, the car book: until a stop of your own here, ahead of `"learnt"` and `"seen"`); `"measured once"` (one stop of your own, until a second agrees); `"seen"` (the middle of what the lane cost your class's other cars this session, in whole seconds); else `"assumed"` |
| `pit_lane_loss_n`, `pit_lane_loss_how` | | With `"learnt"`: how many samples carry it, and what they were (`"results and drive-throughs"`, or the stand book's own word); null otherwise |
| `to_box_s` | s | The drive from the pit entry to your box, measured from your stops; null until then (the lane is split at the box by this stop's own drive in) |
| `entry_frac`, `entry_from` | | Where the pit lane begins, as a share of the lap (0 to 1): `"measured"` from your stops, `"game"` from other cars seen going in, or `"assumed"` (0.95) |
| `menu_stop_s` | s | The game's estimate for the stop as its pit menu is set now; null without the web API |
| `game_stop` | object or null | The game's estimate (Le Mans Ultimate): `{"total_s", "refuel_s", "tyres_s", "swap_s", "repair_in_total_s", "base_s"}` (`base_s`: the total without any repair it holds; a driver swap's part is not taken for the repair) |
| `game_stand_s` | s | The time stood still that makes: `base_s` + `damage.repair_s`. From a lap before the stop the next stop's `est_stop_s` is the pit lane plus this (its `stand_from` `"game"`, the plan's own figure kept as `plan_stop_s`) |
| `driver_swap_s` | s | Time for a driver swap (team races). 20 s assumed, or the game's own figure while its pit menu has a swap set |
| `driver_swap_source` | | `"game"` or `"assumed"` |
| `swap_with_fuel` | | true: the swap runs alongside the refuelling (only the part longer than the refuelling adds to the stop); false: on top |
| `swap_with_fuel_source` | | `"game"` (read from Le Mans Ultimate's estimate) or `"assumed"` |

### team

Team races only (see [STRATEGY.md](STRATEGY.md#driver-swaps-team-races)); null
with one driver or no team. The main page draws it as the Drivers panel.

| Key | Type | Meaning |
|---|---|---|
| `drivers` | list | One row per driver, in team order: `name`, `driving` (in the car now), `driven_s` (time in the car this race), `planned_s` (by the finish on the plan in `plan`; null with no plans; after the finish, what was driven), `target_s` (the fair share by `--share`; null with no plans) |
| `current` | string or null | The driver in the car |
| `current_from` | string or null | `"game"` (the game names them), `"plan"` (the plan's swap at the last stop) or `"assumed"` (the first driver, before any swap) |
| `roster_from` | string | `"game"` (Le Mans Ultimate's pit menu) or `"options"` (`--drivers`) |
| `stint_s` | int | The current driver's time in the car since getting in |
| `max_stint_s`, `min_drive_s` | number or null | `--max-stint-min` and `--min-drive-min`, in seconds |
| `share` | string | `"set"` (`--share` used) or `"equal"` |
| `plan` | object or null | The plan the planned times are on: `{source ("locked" or "recommended"), id, name}` |
| `note` | string or null | That plan's `drivers_note`, or "--share does not match the team: driving is shared equally." |
| `menu_driver` | string or null | The driver set in Le Mans Ultimate's pit menu (DRIVER item); null without it |
| `menu_advice` | string or null | Within 3 laps of the stop, when the pit menu does not match the plan: "Set DRIVER to Test Driver 2 in the pit menu." or "The pit menu has DRIVER set to Test Driver 2: no swap is planned at this stop." Shown on both screens. |

### call

The recommendation. Without the Claude link it is the calculated pick
(`"source": "calculated"`): the cheapest plan on estimate, with ties within 10 s
going to the plan that stops latest. Keys: `source` (`"calculated"` or
`"claude"`), `note` (why it is calculated, e.g. the link status, or "Waiting for
Claude"), `recommended` (plan id or null), `headline`, `plans`
(`[{id, verdict, reason}]`, verdict `"recommended"`, `"viable"` or, from Claude,
`"avoid"`), `watch` (from Claude: what would change the call; else empty) and
`thinking` (a Claude request is in progress).

An answer from Claude also has `age_s` (seconds since it arrived) and `_at` (an
internal timestamp; ignore it). It is only shown while the plans' stop laps are
unchanged.

After your own hit the Engineer may ask Claude to re-check the plans at once
(see [STRATEGY.md](STRATEGY.md#your-own-spin-contact-or-tyre-hit)). These keys
say how that is going:

| Key | Type | On | Meaning |
|---|---|---|---|
| `rechecking` | int or null | every call | The `incident.n` whose re-check is waiting to be sent or running now; null otherwise, and always null with no Claude link. The main page says "After the spin: Claude is re-checking the plans…" while it is the incident on show. |
| `checked_incident` | int or null | every call | The highest incident n Claude has answered this session. It stays when that answer goes stale, or a later ordinary answer replaces it, even on the calculated fallback. Null until Claude has re-checked an incident; a new session starts it again. A re-check answer that arrives after the plans moved, and is sent again, counts only once its second answer comes. |
| `trigger` | string or null | Claude's answers only | The plain-words reason it answered (null when the plans changed with no event): "player completed lap 12", or for a re-check "incident 1: spin on lap 12; tread lost FL 8.0 RL 5.1; damage 0 -> 3; repair 15 s (estimate)" |
| `incident` | int or null | Claude's answers only | The incident n it re-checked; null for an ordinary call |

The calculated call has no `trigger` or `incident` key: treat a missing key as
null.

With no plans yet the headline is "No plans yet: need one clean lap." It is
replaced in these cases: "Finished: 22 laps." or "Stopped: N laps." once the
player is done; "Chequered flag. Finish this lap." once the flag
is out; "In the pits." standing in the pits with nothing to plan on; "Box this
lap: front left wheel lost." or "Box this lap: bodywork off, heavy damage." with a
wheel or the bodywork off (`damage.major`, on track); "Box this
lap: puncture, front left." with a puncture (`tyres.punctured`, on track); "Box this
lap: the front left tyre has failed." with a failed tyre; "BOX NOW" whenever
`next_stop` says the car cannot get round to the pits again (`phase` `"box"`,
`laps_until` null), a plan locked or not; "BOX FOR WETS" (or "BOX FOR MEDIUMS", "BOX FOR INTERS": `crossover.to_word`)
while `crossover.call` is `"box"` and the car is not in the pits. The order is
the pit screen's, so the two always say the same thing.

### next_stop

One answer to "when is the next stop?", used by the pit screen and the voice:
the locked plan's if one is locked, else the recommended plan's.

| Key | Type | Meaning |
|---|---|---|
| `source` | string or null | `"locked"`, `"recommended"`, `"puncture"` (a puncture's stop with no plan to follow yet), `"damage"` (a lost wheel's or bodywork's stop with no plan to follow yet), or null when there are no plans. With no plans the pit screen shows "No plan yet" with `player.advice`, except when the car cannot get round to the pits again: then `phase` is `"box"` with a warning such as "Not enough fuel to complete another lap." and it shows "BOX NOW". |
| `plan_id` | string or null | Recommended plan's id (null when locked) |
| `plan_name` | string or null | Plan name |
| `phase` | string | `"none"`, `"run"`, `"box"`, `"pit"`, `"done"` |
| `lap`, `laps_until` | int or null | Stop lap and laps until it. `phase` `"box"` with `laps_until` null means "Box now", with a plan locked or not. |
| `take` | object or null | What to take (a stop object, with its `rejoin`) |
| `then` | list of int | Later stop laps |
| `stop_count` | int or null | Stops on the plan |
| `tyre_risk` | bool or null | As in plans |
| `warning` | string or null | As in guide |
| `save` | object or null | `{fuel_target, still_to_find_pct}` when the plan needs fuel saved |
| `in_pit` | bool | The player is in the pits |
| `entry_frac` | number or null | Where the pit lane begins (as `pit_times.entry_frac`) |
| `to_entry_laps` | number or null | Laps to go to that stop's pit entry; null in the pits or when not known. The rejoin is said one lap and half a lap before it. |
| `puncture` | list | Only while a tyre is punctured (`tyres.punctured`) and the car is on track: the corners down. The stop is then this lap (`phase` `"box"`, `laps_until` 0) and `take` fits new tyres on each punctured tyre's axle at least (`corners` `["FL", "FR"]`: "Front Mediums. Keep Rears"; all four when tyres are down on both axles). A take with `fuel_unknown` true (no burn figure yet) says no fuel: only the tyres. In the pits with the tyre still down (`phase` `"pit"`), `puncture` is there too and `take` fits the same tyres. A locked plan's `guide` is made the same stop while the car is on track (`phase` `"box"`, `headline` `"BOX THIS LAP"`, `stop_lap` this lap, its `take`), and in the pits its `take` fits the tyres. |
| `lost` | object | Only while a wheel or the bodywork is off (`damage.major`): `{"wheels": ["FL"], "bodywork": false}`. On track the stop is then this lap (`phase` `"box"`, `laps_until` 0) and `take` repairs the car: `repair` true ("Repair the damage." in `setup.words`) with the repair's seconds in `repair_s` and `est_stop_s`; a stop this lap already (a puncture's) is kept with the repair added; with no burn figure, `fuel_unknown` true. In the pits with the part still off (`phase` `"pit"`) `take` repairs it too. A locked plan's `guide` is made the same stop on track, and in the pits its `take` repairs it. |
| `setup` | object or null | The stop's set-up as the voice says it and the screens show it, from `take`: `fuel` (the game's order, what the car lacks left out: `"Energy 100% · Ratio 0.82 · 82 L"`, `"Energy 85% · Fuel +45 L"`, `"Fuel +45 L"`, `"Fuel: full tank"`, `"No fuel"`), `tyres` (`"All New Mediums"`: the compound the game gives the car, plural, never one it does not have; `"All New Tyres"` with no name; `"All New Wets"` for a change of kind; `"Keep These Tyres"`; for Ask Bernie's plans and a saved race plan's part stops `"Front Mediums. Keep Rears"`, `"Just Front Left"`, `"Front Left, Front Right and Rear Left Mediums. Keep Rear Right"`; empty when not known) and `words` (the spoken set-up: `"Energy to 100 percent, 33 laps. Fuel ratio 0.82. 82 litres. All New Mediums."`). Null with no `take`. |
| `countdown` | object or null | Main's stop box: from 5 laps before the stop (`phase` `"run"` or `"box"`, `laps_until` 0 to 5) until the car leaves the pit lane after it. `head` (`"BOX IN 5 LAPS"` to `"BOX IN 2 LAPS"`, `"BOX NEXT LAP"`, `"BOX THIS LAP"`, `"IN THE PITS"`), `laps_until` (null in the pits), `stop_lap`, `came_in_from` (in the pits: how many laps before the stop the car came in, 0 on its lap; null on track), `fuel` and `tyres` (as in `setup`), `repair` (true when the stop repairs the car: a wheel or the bodywork off, Ask Bernie's plan says so, or the damage's measured cost says to repair at the stop, `damage.cost.advice`; Main adds "Repair" to the tyres line) and `words` (the countdown call with the set-up: `"Box in 3 laps. ..."`, `"In the pits. ..."`; what the repeat key says). In the pits it keeps the stop it counted down to (a locked plan's take in the pits wins). Null otherwise, and once the car or the session has finished. |

### undercut

See [STRATEGY.md](STRATEGY.md#tyre-fade-and-the-undercut). Null once the race is
over. In the pits, with no next stop, or at "BOX NOW", only `fade` is filled
(`attack` and `defence` null, the lists empty).

| Key | Type | Meaning |
|---|---|---|
| `fade` | object | The player's tyre fade (below) |
| `attack` | object or null | The undercut on the class car ahead (below) |
| `defence` | object or null | The risk from the class cars behind (below); null with no car behind or no fade yet |
| `rivals` | list | `{side, id, number, in_pit, due_lap, due_from, due_lo, due_hi, overdue, stand_s, stand_from, stops, fade_s_per_lap, fade_se, fade_from}` for the class cars `"ahead"`, `"ahead2"` (the one ahead of that) and `"behind"` (each car behind within reach). `due_from`: `"its stints"`, `"class"` (this session's stops of its class), `"history"` (earlier races here) or null (not known). `due_lo`, `due_hi`: the range of laps seen. `overdue`: past even `due_hi` (when it will stop is not known). `stand_from`: `"its stops"`, `"class"`, `"history"` or `"assumed"` (30 s). `fade_from`: `"laps"` (its own) or `"class"` (the class's middle one). |
| `locked_check` | object or null | A locked U or D checked again: `{off: false, target, box_lap, text}` while it holds (`text`: "Undercut #93 locked: box lap 11. Gain 10-19 s on a 8.5 s gap."), or `{off: true, why ("boxed", "sums", "gate"), text ("Undercut on #93 off: they've boxed. Now plan B, box lap 24."), target, number, box_lap, plan, alt}` when it no longer does; `alt` is the plan the app has gone back to (locked at once: the recommended plan, or the cover on the cover's own car). Its car counts as boxed only once it has stood in its box (a drive-through is not a stop); in the pit lane, or with its stop not known for a moment, the lock is kept. A locked undercut is called off on its sums only when the middle of its gain stays short of the gap for 5 s. The call-off stays in `guide.warning` for 8 s after. Null with no U or D locked. |
| `plans` | list | The offers to lock, as in `plans` but with `id` `"U"` (key `"undercut"`, name "Undercut #44") or `"D"` (key `"cover"`, name "Cover #12"), `fresh_tyres` (true for U; for D, true while a set of tyres is left), `idea` (the offer or risk text), and `vs_best_s` that can be below 0. Their stops carry `rejoin` as in plans. Never in the top-level `plans`, never recommended. |

`fade`:

| Key | Unit | Meaning |
|---|---|---|
| `s_per_lap`, `se` | s a lap per lap | Fade on this set and its standard error; null under 5 clean laps |
| `laps`, `needed`, `offer_needed` | | Clean laps on this set that count, how many the fade needs (5), and how many an undercut needs (8) |
| `fuel_s_per_l`, `fuel_from` | s a lap per L | Lap time per litre on board; `"laps"` (measured), `"book"` (the practice data run's) or `"assumed"` (0.02) |
| `cold_tyre_s`, `cold_from` | s | The out-lap cost of cold new tyres; `"laps"`, `"book"` (the practice data run's) or `"assumed"` (1.5) |

`attack`: `target` (`{id, number, side}` or null), `offered` (bool), `text` (the
offer, or why there is none), `box_lap`, `laps_early`, `gain_s`, `gain_se_s` (the
gain's uncertainty: the fade's, the fuel effect's, the cold out-lap's and their
stand's), `gain_lo_s` and `gain_hi_s` (the range shown, "Gain 10-20 s"; it is
offered only if `gain_lo_s` beats `gap_s` plus 1 s and `gain_se_s` is at most 30%
of `gain_s`), `gap_s` (the gap to the target at its stop, moved on at each car's
pace from its recent laps), `gap_se_s` (the gap's uncertainty from the spread of
those laps), `due_lap`, `due_from` and `due_lo` (as in `rivals`), `your_stop_s`
(your whole stop: lane, stand, repair, swap) and `their_stop_s` (their lane and
stand), `after` (`{place, class_place, lo, hi, class_lo, class_hi, t_s,
target_behind, estimate}`: the place once the target and the cars ahead due in
have stopped, the same sum as `rejoin.cycle`; "ahead of #n" is said only when
`target_behind`, which needs the target's stop from its own stints or its
class's stops this session), `plan_id` (`"U"` when offered). The numbers are null
when no early stop was tried. The gap is taken with both cars' laps at the same
moment (the player's lap in progress), so it does not jump as either crosses the
line. While a U or D is locked, no undercut is offered (`text`: "No undercut
offered while the cover on #12 is locked."); with one locked, the locked line
("Undercut #93 locked: box this lap.").

`defence`: `rival` (`{id, number}`), `risk` (bool), `reactive` (true when the car
has been seen boxing: "#12 has boxed. Cover: box this lap."), `text` ("Undercut
risk: #12 could get ahead by boxing lap 17 (from their stints). Cover it: box lap
17." or null), `box_lap`, `due_lap`, `due_from`, `gain_s` and `gain_se_s` (what
boxing then would gain it), `gap_s` and `gap_se_s` (its gap to you at your stop),
`cover_ok` (whether covering keeps you ahead without an extra stop), `checked`
(the numbers of the class cars behind within reach that were looked at),
`not_known` (those whose stop is not known), `in_lane` (cars behind in the pit
lane not yet known to stand for tyres: "#12 is in the pit lane: the cover is
worked out once they stand for tyres."), `cover_gap_s`, `cover_gap_se_s`,
`cover_gain_s`, `cover_gain_se_s` (the gap at the cover's own lap and what they
still gain then: the cover is offered only when it holds at the low end),
`why` (why there is no cover), `withdrawn` (`{id, number, due_lap, text}`: a
reactive cover that was on offer and no longer holds, "Cover on #12 off: it no
longer keeps you ahead."; the voice says it only after the cover call), `plan_id`
(`"D"` when the cover is offered). A car behind counts as boxed for the reactive
cover only once it has stood in its box longer than its likely fuel fill, any
repair of new dents, driver swap and penalty, plus 0.6 of a tyre change (a
drive-through, a stop-go, a splash or a long fuel-only stop never counts; a damage
line with no dent count, or contact with the car's dents not shown, waits for the
verdict; a car first seen already in the pit lane or standing in its box never
counts, as when it went in is not known), or, once out again, when its
stop's final verdict says two or four tyres, seen or a strong guess (until then,
tyres seen changing, else the answer it had in its box); iRacing: past its likely fuel plus 0.6 of what tyres
add, or 90% of a tyre change when the fill would hide them, and out again a guess
counts ([stops](#stops)); its pace and gap are as they were when it went in. The car shown stays until another is clearly worse. Under a
full-course yellow (iRacing only: `session.full_course_yellow` true), or with iRacing's pits closed, `attack` and `defence` say so
in `text` and nothing is offered.

A locked U or D shows in `guide` with `key` `"undercut"` or `"cover"`; after its
stop it becomes Run long.

### pit_cycle

How the stops worked out against a class rival (pitcycle.py): the car the
undercut or the cover was about, or the class car directly ahead or behind as the
stops began. Only in a race; car numbers only, never a name.

```json
{"result": {"id": "1090.0-23", "rival": {"id": 23, "number": "23"}, "before_s": -2.0,
            "gap_s": 1.8, "net_s": 3.8, "outcome": "won", "first": "you", "your_lap": 16,
            "their_lap": 18, "target": true, "at_s": 1495.0, "settled_gap_s": 1.8,
            "words": "Undercut worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the stops."},
 "watching": [{"rival": "31", "phase": "settling", "before_s": 3.0, "opened_by": "you", "target": false}],
 "last": {"rival": "31", "why": "said for another car"}}
```

| Field | Type | Meaning |
| --- | --- | --- |
| `result` | object or null | The result to say, once both cars have really stopped within 3 laps of each other and the gap has settled over a lap after both out-laps; kept 120 s, and null as soon as either car is in the pit lane or the gap is not known. One a stop of the player's. |
| `result.id` | string | The player's pit entry time and the rival's id: the radio says each once |
| `result.rival` | object | `{id, number}` of the rival |
| `result.before_s` | number | The gap just before the first of the two went into the pit lane, s, + with the player ahead (the middle of the 20 s before) |
| `result.gap_s` | number | The gap now, s, + with the player ahead (`settled_gap_s`: as it settled) |
| `result.net_s` | number | `gap_s` less `before_s`: + gained over the stops, - lost |
| `result.outcome` | string | `"won"` (behind before, ahead now), `"lost"`, `"kept"` (ahead both times) or `"behind"` (behind both times) |
| `result.first` | string | Who stopped on the earlier lap: `"you"`, `"them"` or `"same"` (`your_lap`, `their_lap`: each stop's lap) |
| `result.target` | bool | The undercut's or cover's car |
| `result.at_s` | number | Session time the result was made |
| `result.words` | string | The call, worded from the gap now: "Undercut worked.", "Overcut worked.", "Place won in the stops.", "Place kept.", "Car #23 got ahead in the stops.", "Car #23 stayed ahead.", with the gap and "you gained / lost N seconds in the stops" ("the stops were even" under 0.5 s) |
| `watching` | list | The cycles followed now: `rival` (number), `phase` (`"stops"`, `"out-laps"`, `"settling"`), `before_s`, `opened_by` (`"you"` or `"them"`: whose pit entry opened it), `target` |
| `last` | object or null | The last cycle let go and why: `"a drive-through"`, `"a penalty served"`, `"a repair"`, `"a garage visit"`, `"another stop"`, `"stops more than 3 laps apart"`, `"the gap never settled"`, `"full-course yellow"`, `"the car is gone"`, `"said for another car"` |

### end_gap

Catch or defend at the end (endgap.py): once a race, with about 3 laps to go
(the laps to go as sure as the app can be of them, as the radio's quiet end of
the race), the gap to the class car ahead and behind projected to the flag from
the closing rate over the player's last few clean laps. Only in a race; car
numbers only, never a name.

```json
{"result": {"id": "end-905.0", "at_s": 905.0, "laps_left": 3,
            "sides": [{"side": "ahead", "id": 7, "number": "7", "rate_s": 0.6},
                      {"side": "behind", "id": 23, "number": "23", "rate_s": 0.2}],
            "gaps": {"ahead": 2.1, "behind": 1.2}, "outcomes": {"ahead": "catch", "behind": "keep"},
            "words": "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap. Car #23 behind, 1.2. He's 0.2 a lap quicker. You'll keep it."},
 "rates": {"ahead": 0.6, "behind": 0.2}, "clean_laps": {"ahead": 3, "behind": 3},
 "made": true, "why": null}
```

| Field | Type | Meaning |
| --- | --- | --- |
| `result` | object or null | The call to say, made once a race as the last 3 laps begin (2 to go at the latest); kept 60 s, worded again every update from the gaps then, and null once no side is left (its car changed, in the pit lane or about to pit, 30 s or more away), with the player in the pit lane or with a stop to make, under a full-course yellow, or after the 60 s |
| `result.id` | string | `"end-"` and the session time it was made: the radio says it once |
| `result.laps_left` | number | The laps to go as it was made, counting the one in progress (radio.end_laps) |
| `result.sides` | list | The cars in the call, the car ahead first: `side` (`"ahead"`, `"behind"`), `id`, `number`, `rate_s` (the closing rate, s a lap, + with the gap shrinking: the middle of the last 3 clean laps) |
| `result.gaps` | object | Each side's gap now, s |
| `result.outcomes` | object | Each side's projection: `"catch"` (the car ahead within 0.5 s by the flag), `"free"` (not catchable), `"lose"` (the car behind within 0.5 s of the player by the flag), `"keep"` |
| `result.words` | string | The call: "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap.", "Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it.", "Car #7 ahead, 6 seconds. Not catchable." |
| `rates` | object | Each side's closing rate now (null with fewer than 2 clean laps) |
| `clean_laps` | object | Each side's clean laps against its car, up to 3 |
| `made` | bool | The call has been made (or let go) this race |
| `why` | string or null | Why nothing was said once the moment came and went: `"no car under 30 s"`, `"no clean laps to go on"`, `"too few laps left"` |

### stops

Every car's pit stops (stopwatch.py), the latest check of a race's stops
against Le Mans Ultimate's results file (results_xml.py), and the pit times
learnt from those files (pitbook.py). The Setup page shows the pit times learnt
in short; the Stops screen does not show any of it yet.

```json
"stops": {
  "rev": 14, "game": "lmu", "fuel_visible": true, "guesses_only": false,
  "seen": {"slots": {"compound": true, "wear": true, "dents": true},
           "pit_states": [1, 3], "lines": ["contact", "damage"]},
  "resumed": false,
  "models": {"LMGT3": {"base_s": 8.0, "fuel_tank_s": 45.5, "energy_tank_s": null,
                       "tyres4_s": 18.0, "tyres2_s": null, "swap_s": 20.0,
                       "swap_alongside": true, "burn_frac": 0.045,
                       "from": "assumed", "concurrent": false}},
  "cars": {
    "12": {"number": "12", "cls": "LMGT3", "model": "Car A", "stops": 1, "from_lap": null,
           "in_pit": false, "garage": false, "stood_s": null, "age_known": false,
           "last": {"n": 1, "lap": 18, "stand_s": 51.2, "lane_loss_s": 29.8,
                    "kind": "service", "status": "final",
                    "tyres": null, "tyres_how": null, "side": null,
                    "tyre_words": "TYRES?", "compound": "Medium",
                    "fuel": 0.55, "fuel_how": "seen", "repair": "seen",
                    "swap": false, "penalty": null, "fcy": false,
                    "drive_through": false, "garage": false}}
  },
  "check": {"last": {"status": "checked", "stamp": "20261209-121000", "track": "Made-up Raceway",
                     "words": "Checked against the game's results: 5 of 6 stops agreed; tyre guesses 3 right, 1 wrong",
                     "paired": 6, "agreed": 5, "differed": 1, "...": "..."},
            "pending": 0}
}
```

| Key | Meaning |
|---|---|
| `rev` | Goes up by one each time a stop is added or its verdict changes |
| `game` | `"lmu"`, `"iracing"` or `"sim"` |
| `fuel_visible` | Whether the game shows other cars' fuel: true once one car's reading has moved, false when none moved for 3 minutes (a server that hides it: the fill is then estimated), null until known |
| `guesses_only` | iRacing: every verdict is a guess (it gives no other car's fuel, wear or service) |
| `seen` | What the game has filled for other cars this race: their telemetry slot's `compound`, `wear` and `dents`, the pit states seen (only 1, a request, and 3, stopped, are recorded), the message lines seen |
| `resumed` | The app was restarted mid-race and picked up this race's stops file |
| `check` | The results files (results_xml.py): `pending` (races waiting for their file) and `last`, the latest check or null. `last.status` is `"checked"` (with `paired`, `agreed`, `differed`, `not_in_file` (live stops the file does not have), `file_only` (file stops not seen live), `guesses` (tyre guesses right and wrong), `tyres`, `fill_error` (mean, share of a tank), `online`, `fuel_visible`, `live_stops`) or `"not found"` (after 7 days); `words` says it in plain words; `stamp` and `track` say which race. Added by the App each update |
| `models` | Per class in the field, made each update, the pit figures the verdicts use: the hose (`base_s`), a whole tank of fuel or energy, four tyres, two tyres (null: not learnt yet), a swap and whether it runs alongside the fuel, the share of a tank a lap, `from` (`"learnt"` when the fill's or the tyres' time comes from the pit times learnt, else `"game"` for your own class from your pit figures, `"book"` when the practice data run's figures for your car are in them (kept as the game's are: the pit times learnt do not replace them), else `"assumed"`), `concurrent` (iRacing: the service runs side by side), `parts` (each learnt figure: `{"tyres4": {"from": "learnt", "n": 197, "src": "online"}}`, `src` `"online"`, `"ai"`, `"all"` or `"drive-throughs"`; empty with none) |
| `learnt` | The pit times learnt from Le Mans Ultimate's results files (pitbook.py, `logs\stand-book.json`) for the classes in the field at this track, or null with logs off: `track`, `rev`, `classes` (per class: `fill`, `fuel`, `tyres4`, `tyres2`, `swap`, `base`, `repair`, each `{"v", "n", "se", "src", "sure", "used", ...}` or null, `sure` `"high"`, `"medium"` or `"low"` and `used` true only for medium and high; `ai` (an AI crew's own figures, to compare); `track` (this track's `fixed` part and `lane`); `full_fill_s`; `stints`), `problem` (plain words when the pit times learnt could not be read: the engineer carries on with the game's own and the assumed figures), and `backfill` (Learn from past races, as [GET /api/stops/backfill](#get-apistopsbackfill) without `on` and `can_start`). No names. |
| `cars` | Per car id (as a string), every car the app has seen stop or run: its `number`, `cls`, `model` (the car's model from its telemetry slot, or null; never a driver name), `stops` (the count; from the game's own count for a car first seen mid-race, then `from_lap` is the lap after the one the app first saw it on; null for a car seen from the start), `in_pit`, `garage` (the visit under way is in the garage), `stood_s` (in its box now), `age_known` (false: its last stop's tyres are not known, so its tyre age is taken from that stop as if new; null before it is followed), `stops_left` (the stops it still has to make, from the stint lengths learnt: `{"n", "lo", "hi", "est": true}`, or null when not known), `last`. A slot taken over by another car (another number, or the same number in another class) starts afresh |
| `last` | Its latest stop in short, or null: `n`, `lap`, `stand_s` (time stood with one scoring step, or the game's "stopped" state span), `lane_loss_s`, `kind` (`"service"`, `"drive-through"`, `"penalty"` (a stop-go and nothing else), `"garage"`), `status` (`"provisional"` at the lane exit, `"final"` 3 s later), `tyres` (4, 3, 2, 0 for kept, or null: not known), `tyres_how` (`"seen"`, `"strong"` or `"guess"`), `fuel_how` (`"seen"`, or `"estimated"` for the fuel worked out from laps), `side` (two tyres: `"front"`, `"rear"`, `"left"`, `"right"`), `tyre_words` (`"4 TYRES"`, `"2 TYRES FRONT"`, `"KEPT"`, `"TYRES?"`), `compound` (after the stop), `fuel` (share of a tank added), `repair` (`"seen"`: the dents went down; `"strong"` or `"guess"`), `swap`, `penalty` (the kind served), `fcy`, `drive_through`, `garage`. A visit first seen half-way (a car leaving its garage at the start) is not a stop and never shows here, nor is a car standing in its box when it is first seen in the pit lane (a saved race resumed, a tow): its stint ends and its tyres are not known (`age_known` false), but it is not timed, not numbered and not written to the stops file. `fcy` is only ever true with iRacing |

The full record of each stop (with `why`, the reasons in plain words, and the
evidence) goes to the race's stops file, `logs\<track>\<stamp>-stops.jsonl`:
a first line `{"type": "stops", "version": 1, "game", "track", "class", "race_s",
"max_laps", "session_start", "car_model", "app_version", "fuel_visible", "slots",
"pit_states", "lines", "standings_fields"}`, a `"seen"` line whenever what the
game shows changes, and a `"stop"` line for each stop once final. No driver names
or codes made from them: only `driver_change` true or false. A stop line's
`final_from_exit` is true when no reading was taken 3 s after the lane exit
(the car's slot went to another car, or the car left or was back in the pit
lane, before then). Its `fuel_after` is then null, because the reading at the
exit can still be the one from before the stop, so the verdict's fill is the
estimate (`fuel_how` `"estimated"`, or null with no estimate), and the pit
times learnt leave the stop out. Otherwise it is false.
After a Le Mans Ultimate race has been checked against the game's results file,
one `{"type": "check", "file", "fuel_visible", "stops_live", "paired",
"not_in_file", "file_only", "agreed", "differed", "tyres", "guesses",
"fill_error", "swaps", "penalties"}` line is added at the end.

The check itself is written beside it, `logs\<track>\<stamp>-results.json`
(results_xml.py): `{"type": "results", "version": 1, "file"` (the results
file's name only), `"stamp", "track", "venue", "course", "session_start",
"online", "cfv"` (the server's ClientFuelVisible), `"fuel_visible", "match"`
(`car`, `share` of your laps matched lap by lap, `laps`, `next_share` (the best
other car's share), `start_gap_s`, `score`),
`"our_car", "yellows"` (spans where the whole field was slow, found from the
lap times, `[start, end]` in session seconds; Le Mans Ultimate has no
full-course yellow of its own, so these are a pile-up everyone slowed for or a
league's own full-course yellow run by hand), `"cars"` (per car: `number`, `cls`, `model`, `control`
(`"ai"`, `"online"`, `"player"`: your car is the one matched, online too,
where every car in the file says it is the player), `player`, `ref_lap_s`, `fuel_used_lap`, `ve_used_lap`
and its `stops`: `lap` (the in-lap), `in_lap_s`, `out_lap_s`, `ref_lap_s`
(`ref_from` `"local"` or `"race"`), `loss_s` (in-lap + out-lap - 2 x the
reference), `fcy`, `second_visit`, `then_again`, `garage`, `retired`, `fill`
and `ve` (share of a tank), `tyres` (wheels changed; `tyres_from` `"wear"` or
`"compound"`), `changed` (FL, FR, RL, RR), `side`, `compound_before`,
`compound_after`, `swap`, `penalty` (`kind`, `s`), `contacts`, `max_force`),
`"samples"` (per class: `loss`, `lane`, `fill`, `tyres`, `swap`, `repair`, clean
stops only, each with its `control`, `model`, `contacts` and `max_force`, for
the pit times learnt; a stop after contact losing over 60 s more than its
class's median is in `repair` only) and
`"check"` (`stops`: per live stop `number`, `cls`, `own`, `lap`, `file_lap`,
`paired`, `stand_s`, `loss_s`, `lane_s` (the loss less the stand),
`tyres`/`fill`/`swap`/`penalty`/`compound` each `{"live", "file", "result"}`
(a penalty's `"penalty"` when it was seen but its kind is not known),
`result` (`"agreed"`, `"differed"` or `"not in the file"`) and `how` (plain
words); `file_only`; `summary`)}`. No driver or team names, no chat, no paths.

### voice

The spoken calls and the voice that says them. The same object, with `"ok":
true` added, is the answer to [`POST /api/voice`](#post-apivoice).

| Key | Type | Meaning |
|---|---|---|
| `on` | bool | Spoken calls on or off (the pit screen's switch, `--voice`). |
| `available` | bool | This PC can speak: Windows' voice is there (Windows only), or the Piper helper is installed. |
| `last` | string or null | The last line given to the voice, as written on screen (figures, not words). That can be a pit call, a gap call ("Gap ahead 2.4 seconds.") or a sector call ("Fastest sector 2, 31.42."). `--gap-calls off` and `--sector-calls off` stop those two; they are not switched from the pages. |
| `engine` | string | The voice chosen: `"piper"` or `"windows"` (`--voice-engine auto` is reported as the one it picked). |
| `speaker` | string | The Piper voice's VCTK speaker, for example `"p254"`. Kept with the Windows voice too. |
| `speed` | number | 0.6 to 1.3; 1 is the voice's own speed. The Windows voice follows it (Rate 1 at 0.85, its old rate). |
| `engines` | list | The voices this PC has: `["piper", "windows"]`, or `["windows"]` when the Piper voice is not installed. |
| `helper` | string | The Piper helper: `"missing"` (not installed), `"off"` (not started: it starts when the voice is on or Piper is picked), `"starting"`, `"ready"` or `"failed"`. |
| `fallback` | string or null | With `engine` `"piper"`: why the last line was said by the Windows voice, for example "the voice helper is loading"; null again once the helper is ready and the Windows voice has nothing left to say, or once a line has gone to Piper. Always null with the Windows voice. |
| `piper_problem` | string or null | When `helper` is `"missing"` or `"failed"`: why, for example "the Piper voice is not set up (run: python tools/setup_voice.py)". |

A pit call is always urgent: it cuts off a gap or sector line being said, and
the waiting ones are dropped (see
[STRATEGY.md](STRATEGY.md#the-spoken-calls)). An urgent line waits at most 30
s in the queue; a box call is dropped unsaid once the car reaches the pit
entry it was for, a countdown call once its lap is over, and a new session
drops every line still waiting.
A call counts as said only once it has been said to the end: a gap, sector,
tyre or weather line cut off this way, or one dropped unsaid after waiting,
is said again once the voice is free if it is still true and fresh (about 30
s), once at most; `voice.last` and the radio log show it again then (the
radio log's `retry` line).
