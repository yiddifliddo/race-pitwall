# Team link plan (for 0.8.x, in phases)

**Plan, not built yet.** Written on 18 December 2026 for the project owner and
for whoever builds it. It follows the owner's decisions for team races and
folds in an adversarial review of the first design (see
[What the review changed](#what-the-review-changed)). Nothing here is in the
code yet. Names such as Sam, Alex and Chris are made-up examples.

The owner's decisions this plan follows:

- Teammates are in different houses, over the internet. **Up to 4 people.**
- A peer-to-peer client **built into the program** does the handshake from a
  share code. No separate program, no port forwarding.
- **Each** person gets an Approve connection button. Nobody joins until
  approved, and a safety number is read out.
- Everyone sees all the options live.
- **Any** teammate can lock a plan. It is announced on the driver's radio with
  who did it. The driver can always override. In a clash the first lock wins,
  and a lock made against out-of-date options is refused.
- The Claude key never leaves its PC.
- Each PC carries on alone if the link drops.

## Goal

Two to four teammates, each running the race engineer at home, see the same
team car's race: fuel, tyres, plans, pit calls, the Stops screen, Bernie's
offers. Any of them can lock a plan from their own screen. The driver hears
who did it, and the driver's own choice always wins. The link is private
(end-to-end encrypted, only approved people), and it never makes the game PC
stutter.

## What the driver and teammates see

### Before race night (no game running)

- Everyone starts the app so updates go in. (Updates are held off while a team
  link is on.)
- Everyone presses **Can my connection link up?** The answer is in plain words:
  - "Good: can link directly with most teammates";
  - "Strict: you can link through a teammate";
  - "UDP blocked: you can only get a slow link, or none".
- Optional rehearsal: link up while running the demo race.

### Starting a team link (in the garage)

1. One person presses **Start team link** on the main page (on the PC itself,
   not on a tablet) and sees:
   > Your team code: RP1-XXXXX-XXXXX-XXXXX-XXXXX-C [Copy]. Open to new people
   > for 15 minutes. Do not show this on stream.
2. They paste it into team chat. A teammate presses **Join**, pastes it, and
   checks their name on the team link (set once in Options).
3. The joiner's status line moves through "Finding the team...", "Linking up
   directly...", then "Linked directly", or "Linked through Alex's PC", or
   "Not linked: your own engineer keeps working".
4. **Approve cards** appear on every PC, never on the pit screen or a tablet.
   The newcomer reads their 6-digit safety number out over team voice. Each
   member picks the number they heard from three shown (plus "None of these"),
   so nobody can approve by tapping blindly. The Approve button stays grey for
   1.5 s after the card appears.
5. Only when the newcomer and every online member have approved does any race
   data flow.

A third or fourth person joins the same way. One join runs at a time; a second
joiner gets "Busy". One Refuse, or 3 minutes with no answer, turns the
newcomer away.

**The driver cannot approve while driving.** Each member can tick, in the
garage, "While I drive, my teammates may approve for me". With the tick, a
newcomer approved by the others is let in, and the driver's PC shows "Chris
joined, approved by Alex and Sam"; the driver can Remove them at the next
stop. Without the tick, the pit screen shows only "Chris is waiting to join:
approve at your next stop".

A member who was offline during a join does a one-to-one number check with the
newcomer when they come back. Until then, their link with the newcomer carries
nothing.

**Other controls:** Remove (per member), Leave, New code (opens a new
15-minute window) and Close to new members.

### During the race

- **Every screen** shows the team car's race. On a teammate's PC this is the
  mirror from the driving PC. A chip offers "This PC" to switch back to its own
  engine.
- **Lights with words** for each member: Linked directly; Linked through Alex's
  PC; Slow link; Waiting for approval; Not linked 0:42; Not secure.
- **Locking a plan from a teammate's PC.** Their Lock buttons, plan keys and
  Ask Bernie buttons send a request to the driving PC. The screen shows
  "Sending to Sam's PC..." and then the answer: done, or why not (for example
  "Plan A locked by Alex first").
- **On the driver's radio**, as urgent calls that never cut into a box call
  already being said:
  - "Plan B locked by Sam. Box lap 44."
  - "Plan unlocked by Sam."
  - "Bernie's plan locked by Sam. Box next lap." ("Box this lap" once over the
    line.)
  - "Sam asked Bernie. We are checking."
- **The pit screen** shows a link dot, a "LOCKED BY SAM" banner and the
  join-waiting note. It never has membership controls.
- **The Stops screen and the touch tabs** work on every PC; on a teammate's PC
  they read the mirror. Best guesses stay in grey italics with "est.".
- A tablet in a teammate's house can lock too, and is announced under that
  teammate's name.

### Driver change

Between drivers, every screen shows the last picture, labelled "from Alex's PC,
40 s ago". When the new driver's game takes control, their PC becomes the
driving PC, picks up the race so far from the old one (see "Driver change
hand-over"), and carries on. If the locked plan no longer matches, the screen
says "Carried-over lock changed: check the plans".

### When the link drops

Every PC always runs its own engine, so nothing stops. The team view ages:
"Team link down 0:42: Sam's data from lap 37", never a guessed figure. The app
reconnects by itself. Requests older than 10 s, or overtaken by a newer
picture, are dropped with "Not sent: the plan changed while the link was
down".

## How it works

### 1. Shape and modules

A new package `race_engineer/teamlink/`, inside the main program (run.py and
RaceEngineer.exe):

- one daemon thread, "teamlink";
- one UDP socket on a random port while a team link is on;
- one meeting-point thread while it is needed;
- no TCP listener of its own, never port 8765, and it never calls the app's
  own HTTP API.

| Module | Job |
|---|---|
| `code.py` | The share code, normalising, the check character, the code secret S, the key labels |
| `kdf.py` | HKDF (RFC 5869), ffdhe3072 (RFC 7919), Diffie-Hellman with range checks, the commitment, the safety number |
| `stun.py` | RFC 8489 Binding client; NAT class easy, strict or blocked |
| `rdv.py` | The ntfy meeting point and paste cards |
| `punch.py` | Hole punching and path checks |
| `wire.py` | Datagrams with an HMAC on each, and a small reliable layer |
| `tlslink.py` | TLS 1.3 with a pre-shared key, through `ssl.MemoryBIO` |
| `mesh.py` | The roster, the join window, approvals, relays |
| `sync.py` | Messages, the bounded validator, the request queue, the team view |
| `link.py` | The `TeamLink` front door used by the rest of the app |
| `resume.py` | (Phase 2) resume secrets sealed with Windows DPAPI |

Everything is Python standard library only. The one hand-built construction
(the meeting-point sealing in section 3) is in the crypto review.

### 2. Where it joins the existing code

- **Who is driving: `snap.extra["local_control"]`** (True, False or None).
  - LMU: the player vehicle's `mControl == 0` (local player). lmu_source.py
    already reads the field but does not pass it on.
  - iRacing: `IsOnTrack` is true **and** this PC's `DriverInfo.DriverUserID`
    equals the user id of the team car's current driver. Compared on this PC;
    ids never leave it.
  - The team car's driver name cannot be used for this. Every teammate's game
    reports the same current driver, so every PC would think it was driving.
  - Not yet seen live in either game. One real swap in each game must record it
    before Phase 2 ships.
- **Engineer:** `lock_ver` (a number) and `lock_by` (who, or none) change in
  `_guide` every time the locked plan changes, whoever caused it: the driver, a
  teammate, Bernie, the engineer's own switch when an undercut or cover goes
  off, or the clear at race end. `select_plan(plan_id, chosen, who="driver")`.
  `export_ledger()` and `seed_ledger()` for the hand-over.
- **App:** `App.select(plan_id, chosen_check, who)` becomes the single path for
  `POST /api/select`, the keys, the Stream Deck, Bernie and teammate requests.
  The 409 checks move into it.
- **The poll loop:** after the state bytes are stored, `team.offer(state bytes,
  lock_ver, snap_seq)` (a "latest wins" slot). Then teammate requests are
  applied, after `engineer.update`.
- **`state["teamlink"]`**, the same for every client: on, role (driving PC,
  viewer or alone), members (name, light, how linked, driving), the driving
  PC's name, age, `lock_by`, the last result, the join-waiting note. Never
  codes, keys, addresses, ports or safety numbers. The block is called
  `teamlink` because `state["team"]` already holds the driver rotation.
- **`GET` and `POST /api/teamlink`**, loopback only, with the same rules as
  the update buttons: JSON content type, own Origin or none, at most 1 KB,
  known fields only. This is how the main page and the start window do Start,
  Join, Approve, Refuse, Remove, New code, Leave and the connection check, and
  where the safety number and cards live. `/api/state` is one shared answer
  for every client, so nothing private can go there.
- **On a viewer PC:** `/api/state`, `/api/track` and `/api/laps` serve the
  mirrored team car, plus this PC's own voice, Claude and teamlink blocks, and
  the driving PC's Bernie block. `POST /api/select`, `/api/bernie` and the plan
  keys become requests, answered `202 {"intent": id}`; the pages show the
  result from `state.teamlink`.
- `update_hidden()` is also true while a team link is on.
- `--self-test` adds: `ssl.HAS_PSK`, an in-memory TLS 1.3 PSK round trip, the
  key_share check, and a DPAPI seal and unseal.
- **Framing headers:** `X-Frame-Options: DENY` and CSP
  `frame-ancestors 'none'` on every response, including the host refusal, so
  no other site can frame the Approve card.

### 3. The meeting point

Two PCs behind home routers cannot find each other on their own. They swap
their public addresses through a meeting point first.

- **Default: public ntfy.sh**, carrying sealed text only. The address is
  configurable (a team can run its own ntfy). **Paste cards** always work as a
  fallback: each side pastes a longer code carrying its address, with a
  warning that it shows your internet address to whoever sees it.
- No project-run server in v1.
- The topic name is "rp" plus 32 characters derived from the code secret, so
  the service cannot guess it.
- Sealing: a keystream from HKDF-Expand XORed with the message, then
  HMAC-SHA256 over header, nonce and ciphertext, checked with
  `hmac.compare_digest`; a 128-bit random nonce and a nonce cache. Bodies are
  base32 text, because ntfy turns non-text bodies into attachments that expire.
- What is sealed in: version, session id, member id, nonce, public address.
  Home-network addresses go in a second sealed message, only once both sides
  find they share a public address. Names never go through the meeting point.
- Joins use "Cache: no" and "Firebase: no", with a generic User-Agent. Each
  step is re-sent every 5 s, up to 6 times, until answered. The stream read
  time-out is 75 s (ntfy sends a keep-alive every 45 s).
- Only members with an open join window, or a link that is down, listen.
  Re-signalling goes over another member's live link first.
- If ntfy is unreachable: "Meeting point unreachable", and paste cards are
  offered. Live links are not affected.

Facts checked on docs.ntfy.sh on 18 December 2026: 60 requests burst then 1
every 5 s per address; 30 subscriptions; 4,096-byte bodies; 12-hour cache;
keep-alive every 45 s; with "Cache: no" messages go only to listeners already
connected. The 250-messages-a-day figure for ntfy.sh comes from its limits page
as read in earlier research.

### 4. Getting through home routers

STUN tells each PC its public address; both sides then send to each other at
the same time ("hole punching"). One test line behind a carrier-grade NAT with
no IPv6 showed the friendly kind of mapping (same outside port whatever the
destination), so punching from such a line should work with most home
broadband.

| Pair | Likely outcome |
|---|---|
| Two friendly home lines | Direct |
| Same house | Direct, over the home network |
| Friendly + strict (often 4G/5G) | Depends on the friendly side's filtering, not yet measured |
| Strict + strict | Fails; needs a relay |
| UDP blocked (offices, hotels, many VPNs) | Fails |

The ladder (the screen always says which rung is in use):

1. Home network (only when both public addresses are the same).
2. Direct punch: both sides send every 50 to 200 ms for 15 s, then one fresh
   STUN and a retry. No port spraying, because it looks like a scan.
3. Through a member's PC: a third PC forwards the pair's datagrams, which it
   cannot read or change. A PC that is not driving is preferred, then the
   fastest. At most 48 kbit/s per relayed pair.
4. Slow link, messages only, for 2-person teams where the direct path fails:
   standalone sealed messages through the meeting point's cache, no TLS and no
   re-sending layer. A hard budget of 8 messages an hour per sender (about 192
   a day, re-sends included): lock changes, results, driver change, new stops,
   and a summary every 10 minutes.
5. Carry on alone.

Never UPnP, port forwarding or firewall rules. If Windows asks, the manual will
say "choose Allow on Private networks": pressing Cancel adds a block rule that
can also stop tablets reaching the pit screen. (To be checked on a real PC
before the manual says so.)

Liveness: heartbeats every 2 s, only when a link has sent nothing else.
Suspect after 6 s, Down after 15 s. A changed path is checked with an echoed
challenge. After sleep or a local address change, STUN again. Windows error
10054 on the UDP socket is caught and ignored, or one stale address would kill
every link.

### 5. The secure channel

**The share code.** 100 random bits shown as 20 Crockford base32 characters,
plus one check character from the same 32-symbol alphabet (the first 5 bits of
SHA-256 of "rp-check" and the code). The usual Crockford check symbols include
`*` and `~`, which team chat apps treat as formatting. Typing is forgiving:
case does not matter, I and L read as 1, O as 0, spaces and dashes are
dropped. The code itself is never a key and never leaves the PC.

S = HKDF-Extract("rp-team/1", code). Separate labels give the topic, the
meeting-point keys per direction, the probe key and the link key.

**Per pair of members:**

1. Punch probes carry an HMAC under the probe key. Nothing is answered without
   a valid tag, so the socket cannot be used to amplify traffic.
2. Committed Diffie-Hellman (ffdhe3072, 320-bit exponents): one side commits
   to its value first, so a man in the middle who knows the code cannot grind
   values to match the safety number. Both check 1 < Y < p − 1.
3. K0 = HKDF(salt = link key, input = the DH secret, info = SHA-256 of the
   whole exchange). From K0: the pair's TLS pre-shared key, its fingerprint F,
   the datagram HMAC keys, the resume secret, and the slow-link keys. **A try
   is counted here**, when a safety number is fixed: at most 3 comparisons per
   joiner per code, and at most 10 handshake starts per code in all.
4. TLS 1.3 with that pre-shared key and a fresh key exchange, through
   `ssl.SSLObject` and `MemoryBIO`. The lower member id is the client; no
   certificates; no session tickets. The app aborts unless the ServerHello
   carries a key_share, so forward secrecy is guaranteed even if OpenSSL's
   default changes. A fresh handshake every 60 minutes, because the ssl module
   cannot rekey in place.
5. After a link goes down, it resumes with a key derived from the resume
   secret. No re-approval. From Phase 2 the resume secret and member identity
   are kept sealed with Windows DPAPI for up to 30 hours, so an app restart is
   a resume too. The file is tied to the Windows user and deleted on Leave or
   Remove.

Inside TLS, before approval, only HELLO, APPROVE, REFUSE and BYE are accepted.

**The safety number.** G is the first 6 digits of SHA-256 of "rp-group/1",
the roster id, the sorted member ids and names, and for every pair the
fingerprint F as this member knows it. If two ends report different
fingerprints for a pair, the join stops with "The link between Sam and Alex is
not secure". A man in the middle holding the code gives the newcomer a
different number, except about one time in a million per comparison. The two
decoy numbers differ from G in at least 2 digits. Digits, not words, because
teammates' languages are unknown.

**Hygiene:** `compare_digest` for every check; `secrets` only; a separate
label for every key; codes and keys never logged; keys in RAM (plus the DPAPI
file from Phase 2); known-answer tests against RFC 5869, RFC 4231 and RFC 5769;
one independent review.

### 6. Membership

- **Names:** 2 to 16 letters (any script), space, hyphen or apostrophe; no
  digits; no radio words; control and direction characters stripped. Unique in
  the roster after folding case, accents and look-alike letters. The radio says
  the name only if it is Latin script; otherwise "a teammate".
- **Roster:** the set of approved join records plus removal markers, merged by
  union, so two PCs that see events in a different order still agree. The
  roster id is a hash of that set; a mismatch starts a roster exchange, not a
  refusal.
- **Remove:** any member can remove any other (with 60 s of damping for whoever
  was just removed). Keys are dropped everywhere and the join window closes. No
  new code is made by itself; someone presses New code.
- **Leave:** BYE, the DPAPI file deleted, the socket closed.

### 7. Mesh

Up to 4 people make a full mesh of up to 6 encrypted links. There is no hub:
a hub through the code maker fails when they leave, and a hub through the
driving PC would have to be rebuilt at every swap and would load the PC that
must not stutter. "Host" only means "made the code".

### 8. Messages

Framing: length-prefixed JSON inside TLS, with one streaming zlib compressor
per link (flushed after each message, reset when the link reconnects). At most
64 KB compressed and 1 MB uncompressed. Finite numbers only; strings at most
2,000 characters; lists at most 128 (LMU allows 104 cars); depth at most 8.
Unknown message types close the link. The mirrored state passes a generic
bounded validator and a check of the top-level keys the pages use. The protocol
major version must match.

| Message | From | What |
|---|---|---|
| HELLO | anyone | name, version, game, session fingerprint, has key (yes/no), NAT class |
| APPROVE, REFUSE | anyone | card id, G |
| ROSTER, REMOVE, BYE | anyone | membership |
| CLAIM | a PC with local control | term |
| STATE | driving PC | snapshot number, term, lock_ver, the state bytes; 1 a second |
| LAPS | driving PC | new laps only |
| TRACK | driving PC | once, and again if the outline changes |
| STOPS | driving PC | each new stop, with provenance ids and seen/guess flags |
| LEARNED | driving PC | every 30 s, with provenance ids |
| HANDOVER | old driving PC | the race ledger, section 10 |
| INTENT | any member | lock, unlock, Bernie ask or Bernie lock, with what it was based on |
| RESULT | driving PC | applied, stale, already_changed, plan_changed, not_on_offer, driver_hold, in_pit_lane, rate_limited, bernie_off, not_car_pc |

**What the mirror costs.** The driving PC sends the state bytes it already
makes for `/api/state`, not a hand-picked subset, so the pages need no rewrite
and nothing is encoded twice. Measured on the demo race (20 cars): the state
is 13 to 23 KB of JSON; through one streaming zlib compressor per link it
averages about 970 bytes a second (largest 1,285). So about 8 to 25 kbit/s per
viewer. The driving PC's total upload is capped at 96 kbit/s; over the cap,
the car list goes every 2 s. A full 104-car field is still to be measured.

**Learned figures and stops** carry a provenance id (a hash of the session,
car, lap and kind). A teammate's copy counts once, is saved as "from
teammate", never overwrites this PC's own measurements, and on its own never
turns "measured once" into "measured". This matters because the pit-lane rule
treats two samples that agree as "measured", and after a swap the new driving
PC would otherwise send the same stops back.

### 9. Who is the driving PC, and locks

**The driving PC** is the one whose `local_control` is true, with a live
session and a matching session fingerprint. It sends CLAIM(term + 1). Others
accept a higher term that comes with a fresh STATE showing local control. A
claimant with no snapshot for 5 s loses. A PC with local control never takes
team data in place of its own. If two PCs both say they are driving, every
screen shows "Two PCs say they are driving" and each keeps its own voice.

**Teammate requests** are applied on the driving PC's poll thread, after
`engineer.update`, one at a time:

1. The sender is in the roster. At most 1 request per 5 s per member; flipping
   back to the same plan within 20 s is refused as `rate_limited`.
2. The request's term equals the current term.
3. The request's lock version equals `Engineer.lock_ver`, and no local lock is
   still pending. Otherwise `already_changed`: "Plan A locked by Alex first".
   This is "first lock wins".
4. It was made against a snapshot at most 15 s old. Otherwise `stale`.
5. Through `App.select`: the plan is still on offer with the same key, first
   stop lap and target.
6. Not while the car is in the pit lane.
7. Driver hold: for 30 s after the driver's own lock or unlock, teammates
   cannot change it.

The driver's own lock always applies, whatever teammates have done.

**Remote Ask Bernie:** at most 1 a minute per team and 20 a race. It runs on
the driving PC with that PC's own Claude key, or the app's own sums. A
teammate's text never goes into a prompt.

**On a viewer PC** its own pit calls are muted while the mirror is fresh; team
news is still spoken.

### 10. Driver change hand-over

A new driver's engine usually starts fresh (LMU says "Waiting for your car"
until the player's car appears, and then the session id changes). Without help
it would not know the stops made, compounds used, tyre sets left or each
driver's time, so its plans would be wrong.

1. During the stop, the old driving PC sends a final STATE and a HANDOVER from
   `Engineer.export_ledger()`: stops made with laps and compounds, tyre sets
   used and left, fuel and energy per lap, wear per compound, pit-lane loss and
   the drive to the box, each driver's driven time and the current stint block,
   penalties to serve, the lap log and pit log, the locked plan's key and next
   stop lap, and the lock version.
2. Between drivers, every screen shows the last picture, labelled with its
   source and age.
3. The new PC sees local control, sends CLAIM(term + 1) and runs
   `seed_ledger()` after range checks. Seeded figures are labelled "from Alex's
   PC" until its own laps replace them.
4. The lock carries over if a plan with the same key has the same next stop lap
   (±1). Otherwise the screen says "Carried-over lock changed: check the plans".

### 11. Never sent

- The Claude key (only "has key: yes/no"). A test serialises every message type
  with a fake key loaded and checks it is absent.
- The share code.
- Files, paths and the Windows user name.
- Steam and iRacing ids (compared on this PC only).
- Home-network addresses, except sealed between two PCs in the same house.
- HTTP, settings, key bindings, update or voice commands.
- Text to be spoken. Only fixed templates with a checked name are spoken.

Claude's reason text inside the mirrored state is shown on a viewer through
`textContent` only, never spoken there and never sent to the viewer's own
Claude. The pages use no `innerHTML`, and a test keeps it that way.

### 12. Privacy

- Your public internet address is seen by your teammates, the STUN servers and
  the meeting point.
- Addresses in the meeting point are sealed. Paste cards can be read by anyone
  who has the code.
- Logs keep only the NAT class and link events.
- "Do not show the code on stream."
- An approved teammate can see everything and can lock; it is announced by
  name and the driver can override. A tablet in a teammate's house can lock
  too, under that teammate's name.
- The DPAPI resume file is tied to the Windows user and deleted on Leave.

### 13. Keeping the game PC smooth

- The driving PC sends its existing state bytes; no re-encode. zlib releases
  the Python lock while it works.
- Diffie-Hellman runs only at joins; at most 1 handshake per 5 s per peer.
- 96 kbit/s total upload cap on the driving PC.
- A test: the 10 Hz loop is never held up by more than 5 ms.
- Keep-awake while linked uses `SetThreadExecutionState`, called from the
  teamlink thread (it is per thread, not per process).
- One practice session, chosen by the owner, measures frame time with the link
  on.

## Phases

No tests run while LMU or iRacing is running. Tests use ports 8780 to 8789 or
ports picked by the system, never 8765. Every phase updates README, CHANGELOG,
ARCHITECTURE, API and USER-MANUAL.

**Phase 0: groundwork** (useful on its own)

- Framing headers on every response. (Done in 0.7.3 with the touch tabs:
  `server.SAFETY_HEADERS`, sent by the handler's `end_headers()`.)
- `GET` and `POST /api/teamlink` with the update buttons' rules.
- `Engineer.lock_ver` and `lock_by`; `App.select` as the one path.
- `local_control` in both game sources (recorded in the lap log so real races
  collect evidence before anything depends on it).
- The `update_hidden` gate; the self-test additions.
- `kdf.py`, `code.py` and `stun.py` with known-answer tests; the **Can my
  connection link up?** button.
- Tests: POST refused from another machine, a foreign Origin, a wrong content
  type or over 1 KB; `App.select` answers as the old POST did, including 409;
  `lock_ver` goes up on the engine's own switch and at race end; the check
  character survives chat formatting; `local_control` is true only for the
  driving client, on recorded LMU and iRacing fields.

**Phase 1: 2 people, read-only mirror**

- Meeting point (75 s time-out, base32), punching, datagrams, committed DH,
  TLS, approvals; STATE, LAPS and TRACK mirrored with streaming zlib; the Team
  panel.
- Tests: a fake NAT network with fault injection (loss, reordering, duplicates,
  corruption, garbage, 10054 resets, an address change, a frozen node); a try
  counted only at the DH reveal; a man in the middle gives a different number;
  the validator against zip bombs, NaN, depth and 104 cars; the key absent
  from every frame; bandwidth on the demo race (target about 1 KB a second per
  viewer at 20 cars); no TCP listener besides the app's HTTP server, nothing
  new on 8765, one UDP socket while linked.

**Phase 2: shared control**

- INTENT and RESULT with every rule; the radio lines; remote Ask Bernie; STOPS
  and LEARNED with provenance ids; HANDOVER and seeding; CLAIM by local
  control; DPAPI resume; the slow link with its budget.
- Tests: a clash (the first applies, the second gets `already_changed`); a
  pending local lock refuses a request; stale, pit lane and driver hold; a
  duplicate stop counts once; a swap between two simulator-driven Apps; a
  resume after an app restart needs no approval; the slow link stays at or
  under 192 messages a day for 24 h.

**Phase 3: 3 to 4 people**

- The mesh, union rosters, removal markers, delegated approval, late one-to-one
  checks, relays.
- Tests: every NAT combination for 3 and 4 members; a leave and a remove at
  the same time give the same roster id everywhere; a removal closes the window
  everywhere with no new code; a relay cannot read or alter traffic.

**Phase 4: optional** — a team-run ntfy server or data relay; lending a Claude
key; a spoken code (CPace); a signed update manifest.

## Real-world checklist

- A phone-hotspot test before Phase 1 ships: one PC on home broadband, a laptop
  on a phone's mobile data. It measures the carrier's filtering, which decides
  whether strict (mobile) teammates can link directly; an airplane-mode toggle
  tests an address change.
- On one real LMU swap and one real iRacing swap, record `local_control` on
  both PCs, with no other heavy work running.
- Check what pressing Cancel at the Windows firewall prompt does to tablet
  access, before the manual says what to press.
- A 6 to 24 hour linked soak on the demo race.
- One practice session to measure the game PC's frame time with the link on.

## What the review changed

The first design was reviewed against the code and the ntfy documentation. The
fixes are all in the plan above. The most serious:

- **Who is driving.** The first design trusted the team car's driver name,
  which every teammate's game reports, so every PC would have claimed to be
  driving. Now it uses local control (`mControl` in LMU, the user id match in
  iRacing).
- **`state["team"]` already exists** (the driver rotation). The link's block
  is `teamlink`.
- **Per-client data** (cards, safety number) cannot go in `/api/state`, which
  is one shared answer. It has its own loopback-only `/api/teamlink`.
- **Bandwidth.** The first budget contradicted its own cap, and a hand-picked
  snapshot would have meant rewriting the pages. Now the whole state is
  mirrored through streaming zlib, measured at about 1 KB a second.
- **Lock versions** belong in the engine, which changes the lock by itself
  (automatic switch, race end), not in the web layer.
- **ntfy facts:** keep-alive is 45 s (a 35 s time-out would drop every 35 s);
  "Cache: no" loses messages sent while reconnecting; non-text bodies become
  expiring attachments. And 15 messages an hour for 24 h is more than 250 a
  day; the slow link is now 8 an hour, standalone and cached.
- **The code's check character** could be `*` or `~`, which chat apps eat.
- **Counting tries on every send** burned the code on one retry; now a try is a
  safety-number comparison.
- **Unanimous approval** locked a crashed teammate out for a whole stint; now
  restarts resume (DPAPI) and a driver can delegate approval.
- **Membership epochs** would fork; the roster is now a union of records.
- Plus: duplicate learned figures, a thin hand-over, a wrong "no hand-written
  cipher" claim, spoken names in other scripts, asynchronous lock answers on a
  viewer, the firewall advice, the keep-awake call, the netstat test, and the
  missing framing headers.

## Open questions for the owner

Each has a recommended answer; the plan is written to the recommendation.

1. **Local control, live.** Will you run one practice swap in each game to
   record who the game says is driving, with no other heavy work? *Recommended:
   yes, before Phase 2. Phase 0 records it silently in the lap log first.*
2. **Delegated approval.** "While I drive, my teammates may approve for me":
   on or off by default? *Recommended: off by default, ticked per member in the
   garage.*
3. **Restarts.** DPAPI-sealed resume (no new approvals after an app restart)
   in Phase 2, or RAM-only keys? *Recommended: DPAPI in Phase 2.*
4. **Phone-hotspot test** before Phase 1 ships? *Recommended: yes.*
5. **Meeting point.** Public ntfy.sh as the default, with paste cards and a
   configurable address? *Recommended: yes.*
6. **Slow link** of 8 messages an hour for 2-person teams where direct fails,
   acceptable for v1? *Recommended: yes.*
7. **Driver hold.** 30 s after the driver's own lock? Also refuse teammate
   changes once "Box this lap" has been said? *Recommended: 30 s, and yes,
   refuse from "Box this lap" until pit exit.*
8. **May teammates unlock**, or only lock a different plan? *Recommended: they
   may unlock; it is announced.*
9. **Spoken names.** Latin-script names spoken, others "a teammate"; also an
   option to always say "a teammate"? *Recommended: yes to both.*
10. **Viewer voice.** Mute a viewer's own pit calls while the mirror is fresh,
    keeping team news? *Recommended: yes.*
11. **Who can remove.** Any member, or only the code maker and the driving PC?
    *Recommended: any member.*
12. **Remote Ask Bernie** uses the driving PC's Claude key (capped at 20 a
    race), or the app's own sums only? *Recommended: the driving PC's key,
    capped.*
13. **Keep-awake while linked:** on by default? *Recommended: on.*
14. **Two cars.** One team car per team link in v1? *Recommended: yes.*
15. **Firewall advice.** Confirm on a real PC what Cancel does before the
    manual says. *Recommended: yes.*
16. **Crypto review.** Budget one independent review of the committed DH, the
    safety number, the meeting-point sealing, the datagram HMAC and the TLS
    glue before Phase 1 ships? *Recommended: yes.*
