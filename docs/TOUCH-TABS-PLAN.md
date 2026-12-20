# Touch tabs on every screen plan (for 0.7.2)

**Stage 1 built for 0.7.2** (work list steps 1 to 6, and the docs): the bar on
every page, `tabs.css`, `tabs.js`, the placeholder `stops.html`, the BOX cue
(always on, as the owner chose), the start window's four buttons, and the
safety headers. The tests are in `tests/test_touch_tabs.py` (named
`test_tabs.py` below). The manual checks on real devices are still to do, and
the cockpit device is still an open question, so the 64 px floor stays.

**Also built for 0.7.2, after a real race on 18 December 2026:** Main fitted to
one screen (all at once, or a window at a time with arrows, and a Screen choice
in the top bar), Ask Bernie moved into Main's first column, and Pit made to
fit a short screen. That is written up in
[Main on one screen, and Pit on a short screen](#main-on-one-screen-and-pit-on-a-short-screen),
and the lines below that it changed say so.

The
plan as first written follows. Written on 18 December 2026 for the project
owner and for whoever builds it. It follows the owner's decision that every screen gets
a fixed bar of big, well-spaced touch tabs (Main, Pit, Stops, Review), one tap
each, usable while driving. It folds in an adversarial review of the first
draft (see [What the review changed](#what-the-review-changed)).

The Stops screen itself is in
[STOPS-AND-LEARNING-PLAN.md](STOPS-AND-LEARNING-PLAN.md).

## Goal

- Every screen has the same bar of four tabs at the top: **Main**, **Pit**,
  **Stops**, **Review**, in that order.
- One tap moves to that screen. No menus, no swipes, no hover.
- The tabs are big enough to hit with a glove at speed, and far enough from the
  pit screen's Lock and Ask Bernie buttons that a missed tap there never
  changes a plan.
- The screens stay separate plain pages, linked by ordinary links. There is no
  single-page rewrite.

## What the driver sees

**The bar.** A full-width strip at the top of every page, stuck to the top when
the page scrolls. Four equal tabs, each a quarter of the width and at least
64 px tall. The screen you are on is filled in and underlined in white. The
others are dark grey with light grey writing.

**Pit call on the Pit tab.** On Main, Stops and Review, the Pit tab shows the
pit call, so a driver who has tapped away from Pit does not lose it:

- "Pit · BOX" with an amber outline when the call is box this lap or next;
- "Pit · BOX NOW" in red for the "now" state;
- plain "Pit" otherwise.

This is the only thing the bar ever shows besides the four names: no counts,
no dots. It is not shown on Pit itself, which already says it.

**When the app is not answering.** If the app has crashed or is restarting, a
tab tap does not throw away the screen you have for the browser's error page.
The screen stays, and a line under the bar says "App not answering: staying on
this screen" for 3 seconds.

**Phones on their side.** On a phone held in landscape, the bar would take too
much of the short screen, so the tabs move to a narrow rail on the left. The
tabs sit at the top of the rail with fixed heights, and the content starts
40 px clear of the rail, so a tap that misses a tab never lands on the pit
screen's Ask Bernie or Lock buttons beside it. Tablets, desktop windows and
monitors always get the top bar.

**Main on one screen** (added later, see
[below](#main-on-one-screen-and-pit-on-a-short-screen)). Held on its side,
Main never scrolls. A big window shows its three columns at once. A smaller
one shows a window at a time, at a size that can be read: 1 the car and the
track, 2 strategy and timing, 3 weather and drivers. A big arrow down each
edge turns to the next window, and so do the arrow keys and Page Up and Page
Down. A **Screen** chip in Main's top bar chooses Auto, All on one screen or
Windows, kept for each browser. Only an upright or very small screen stacks
the panels and scrolls.

**Pit on a short screen** (added later). The gauges' figures are sized from
the gauges' own height, and Ask Bernie shares a row with the plan buttons.

**Team link notice** (when the team link ships, see
[TEAM-LINK-PLAN.md](TEAM-LINK-PLAN.md)). A pending join request shows as a slim
strip under the bar on Main, Stops and Review, on the race PC itself only:
"Teammate wants to join: Approve on Main". It never shows on Pit or on a
tablet; Approve stays a control on the PC only.

**The start window** (launcher.py, for people who run from source): its
buttons become "Main screen", "Pit screen", "Stops" and "Review", matching the
tabs. Today the last is "Past laps" and there is no Stops button.

## How it works

### Files and server

- New: `web/tabs.css`, `web/tabs.js` and `web/stops.html`. If the tabs ship
  before the Stops screen, `stops.html` is a placeholder with the bar, a header
  and "Rivals' stops appear here once the app has recorded some."
- server.py:
  - `PAGES["/stops"] = "stops.html"`.
  - A small static map next to `ICONS`: `/tabs.css` as
    `text/css; charset=utf-8`, `/tabs.js` as `text/javascript; charset=utf-8`.
  - `_send` adds `X-Content-Type-Options: nosniff` to every response. Today
    only the 403 host refusal sends it.
  - `Cache-Control: no-store` stays, so after an auto-update new CSS and
    JavaScript can never mix with an old page.
  - The new routes get the Host allow-list for free: `do_GET` checks the host
    before anything else.
- build.ps1 already packs the whole web folder, so packaging does not change.

### Markup

The same block in all four pages, except which tab carries
`aria-current="page"`:

```html
<nav class="tabs" aria-label="Screens">
  <a class="tab" href="/">Main</a>
  <a class="tab" href="/pit">Pit</a>
  <a class="tab" href="/stops">Stops</a>
  <a class="tab" href="/review">Review</a>
</nav>
```

- It is the first child of `<body>`.
- In `<head>`, `<link rel="stylesheet" href="/tabs.css">` goes **after** the
  page's own inline `<style>`, and `<script src="/tabs.js" defer>`. The order
  matters: pit.html sets `body{padding:1.4vh 1.4vw}`, which would otherwise
  beat the bar's rules.
- The old links go: Main's "Pit screen" and "Review laps and tyre wear", Pit's
  "Full screen" (and its `.top a` rule), Review's "Back to live screen" (and its
  `header a` rule).
- The viewport stays `width=device-width, initial-scale=1`. `viewport-fit=cover`
  is **not** added, so the browser keeps every page inside the safe area and
  nothing sits under a notch or a phone's home-bar swipe zone.
- `theme-color #0d0f12` is added. `color-scheme: dark` is added on purpose; it
  darkens Main's native drop-downs, tick boxes and inputs and Review's scroll
  bars, so those are checked by eye.

### Position and size

**Top bar (the default):**

- Full width, `position: sticky; top: 0; z-index: 50`, solid page background,
  a 1 px line underneath.
- Pages with side padding declare `--page-pad-x` (1.4vw on Pit). The bar uses
  negative margins of that size, and of the page's top padding, so it reaches
  both edges and the top. Pit's top padding becomes the bar's own.
- At least 16 px clear between the bar and the first content on every page.
- Tab height `clamp(64px, 8vh, 80px)`. Tabs `flex: 1; min-width: 0`. Gaps and
  side padding `clamp(12px, 1.6vw, 24px)`. Bar padding 8 px top and bottom.
- Label `clamp(20px, calc(2.2vw + 6px), 30px)`, weight 750, one line. Below
  360 px wide it drops to 17 px so "Review" still fits four across at 320 px.
- Corners 12 px, border 2 px.

Physical size, honestly: 64 px is about 12 mm on a full-size iPad, about 10 to
11 mm on a phone and about 17 mm on a 24-inch 1080p monitor. If the cockpit
device turns out to give less than about 15 mm, the floor goes up (about 78 px
on an iPad), at the cost of some pit-call height.

**Left rail (phones in landscape only):**

- Media query: `(orientation: landscape) and (max-height: 560px) and
  (max-width: 999px) and (pointer: coarse)`. So tablets 1024 px and wider,
  desktop windows and a tablet whose on-screen keyboard shrinks the view never
  get it.
- Width `clamp(96px, 12vw, 128px)`, with a 40 px gutter to the content.
- Tabs top-aligned with fixed heights `clamp(64px, calc((100vh - 48px) / 5),
  80px)`, with a second declaration in `dvh` for browsers that know it (`vh` is
  the fallback for older Safari and Android browsers). Gap 10 px.
- That leaves a strip of about 66 to 78 px at the foot of the rail on a phone
  360 to 390 px tall, less than Pit's Lock row, so on most phones the lower
  tabs sit level with Ask Bernie and Lock. Measured at 740 x 360: the tabs end
  at x 87, and Pit's content starts at x 136.
- The content is pushed right with `html body { padding-left: calc(var(--rail-w)
  + 40px) }`, 48 px from the tabs' edge (about a finger's width), so a tap that
  misses a tab to the right lands on nothing. The selector beats every page's
  own body padding, with the link order as a second safeguard.

### Look of each state

- **Other tabs:** panel background, line-coloured border, grey text (#9aa4b1 on
  #14171c, about 7.1 to 1).
- **This tab:** the lighter panel background, white border and text, weight
  800, a 6 px white underline inside. No signal colours, and not the white fill
  that marks a locked plan.
- **Pressed:** `:active` darkens and shrinks to 98%, with no transitions. No
  `:hover` at all.
- `touch-action: manipulation`, no tap highlight, no text selection, no
  long-press menu.
- **Keyboard focus:** `outline: 4px dashed` white, offset 3 px. Dashed, so it
  differs from the solid current-tab border, and never the blue #3B9EFF, which
  already means wet tyres and LMP2.

### tabs.js (about 25 lines)

No `innerHTML`, no key listeners, no query-string handling.

- A tap on the tab you are already on does nothing (no reload).
- One navigation per tap: the first accepted click adds a "going" class and
  later clicks are ignored. "going" is cleared on `pageshow` (so Back and
  Forward, which can restore a page from the browser's cache, never leave dead
  tabs) and after 3 s as a safety.
- Staying put when the app is down: on a tab click it stops the plain link,
  asks `GET /api/info` with an 800 ms time-out, and on success goes to the
  tab's own fixed address. On failure it stays, clears "going" and shows the
  notice for 3 s. With JavaScript off, the plain links still work.
- `window.tabsCall(state)`: Main and Stops call it after each `/api/state`
  poll to set the Pit tab's BOX cue. Review has no live poll, so on Review only
  tabs.js polls `/api/state` once a second.

There is no "slip guard" and no "swipe guard". Browsers already send a press
that starts on Lock and ends on a tab to their shared parent, not to the tab,
and a touch that moves becomes a scroll with no click. The manual checks below
confirm this instead.

### Each page

- **Main:** the bar goes above `<header>`; the remote chip stays at the end of
  the header row. The header row and the 16 px gap separate the bar from Unlock
  plan, Ask Bernie and Lock this plan, which on Main sit about 60 px below the
  bar, not on the far edge. Team-link status and Approve live on Main, on the
  race PC only. (Since then Ask Bernie and Lock this plan have moved into the
  first column, above the map: still under the header and the locked-plan
  banner. See
  [below](#main-on-one-screen-and-pit-on-a-short-screen).)
- **Pit:** the bar goes above `.top`, so the order is bar, `.top`, the call,
  the gauges, then Ask Bernie and the plan buttons at the bottom (now side by
  side in one row, `#actions`). The call text already
  re-fits on resize and every tick. Never an Approve button. A teammate's lock
  shows as Pit's own "Plan B locked by <teammate>" line, never in the bar.
- **Review:** the bar goes above `<header>`.
- **Stops:** bar, header, then the class chips (at least 48 px) below the
  header, never in the bar.

## Main on one screen, and Pit on a short screen

Built for 0.7.2, after stage 1, from a real race on 18 December 2026. The
driver's screen was a 1080p projector at 200% Windows scaling: 960 x 540 CSS
px. Main had a phone layout for any window under 1000 px wide, so it stacked
every panel and was five screens tall. Pit's gauges had 56 px of height for
100 px of figures: they spilled out of their boxes and the Ask Bernie row
covered them.

### Main (`web/index.html`)

**The rule.** On any landscape screen Main is one screen and never scrolls.
The width query (`max-width: 1000px`) is gone. Everything under the tabs (the
header, the locked-plan banner `#guide` and the columns) sits in `#fit-slot >
#fit`, is laid out on a fixed canvas and is scaled to the window by
`fitScreen()` with a CSS transform. The tabs are outside it and keep their own
size.

| Window (CSS px) | Auto shows | Canvas |
|---|---|---|
| `min(w / 1600, h / 900)` of 0.85 or more (1360 x 765 and up) | all three columns at once | 1600 x 900 |
| smaller, down to 0.5 (800 x 450) | a window at a time (`main.paged`) | 1280 x 720 |
| under 0.5, or upright (`w <= h`) | the panels stacked, the page scrolls (`html.stack`) | none |

So 1920 x 1080 starts all three at scale 1 (never above 1), 1360 x 765 all
three at 0.85, and 960 x 540 a window at a time at 0.75. Those are where the
fit starts from, not where it ends: they are worked out from the whole
window, and the tabs take their 96 px off the top, so the content is fitted
down from there. Measured in a browser against the demo race at 960 x 540:
window 1 at about 0.69 and window 2 at about 0.63 with no plan locked, and
both at about 0.58 with a plan locked (the pit countdown takes a row).

**Fitting.** After each state is drawn, `fitOver()` looks for a column, or a
`.panel.fit`, taller than its box, and the scale comes down until it fits: at
most four steps, never under `FIT_MIN` (0.5; 0.4 for "All on one screen"
chosen by hand), and then that column scrolls. Each step divides the scale by
how far over the content is. That takes the content's height to stay the
same, but a smaller scale makes the canvas wider, the words wrap less and the
content gets shorter, so one step lands well under the size that fits (window
2 with a plan locked went from 0.75 straight to 0.53 where 0.62 fits). So
after the steps down it steps back up: four times it tries half-way between
the size that fits and the last that did not, and keeps the biggest that
fits. It shrinks at once. It grows
back only on a resize, a change of window or the ten-second check. That check
starts again from the full size, so it never lands on quite the size the page
is at: within 5% of it, either way, the page keeps the size it has while that
still fits, so it does not breathe as the words change. (The rule used to
guard growing only, and the check took a page sitting at 0.598 down to 0.531
with nothing changed on it.) Each
call is in a try/catch of its own: a fault in the layout never stops the data.
The track map's panel keeps 196 px (`#map-panel`) and the timing panel 262 px,
so a long list beside them makes the column too tall, which the fit sees,
instead of squeezing them to nothing.

**The windows** (`main.paged` with `data-page` 1 to 3; the columns are
`.col-a`, `.col-b` and `.col-c`):

1. the car and the track: Ask Bernie, the map and incidents (`.col-a`), fuel
   and tyres (`.col-b` without the weather and drivers panels);
2. strategy and timing (`.col-c`, side by side, the timing table the full
   height);
3. weather and drivers (`#weather-panel`, `#team-panel`), only when one of
   them is shown (`pageCount()`).

The header and `#guide` are above `#deck`, so they are on every window. The
window is the driver's choice (`page`, kept in `sessionStorage` as
`main-window` until the tab is closed) and only the driver changes it;
`pageShown()` decides what is on screen: window 1 when window 3 is chosen but
has nothing to show, which is also the case before the first state arrives.

**The arrows** (`#pg-prev` and `#pg-next`, flex items of `#deck`, never laid
over the panels): the full height of the panels at each edge and 64 real px
wide whatever the scale (every length is divided by `--fit-z`). They wrap
round from the last window to the first, and `#pg-count` on the right one
says "2/3". They keep the tabs' own distances from the buttons that change the
plan: 16 real px under `#guide`, whose Unlock plan and Switch plan buttons are
right above the right arrow; Ask Bernie and Lock this plan start 40 real
px in from the left arrow (`main.paged #bernie`); and so do the plan cards in
window 2, which lock a plan when tapped (`main.paged[data-page="2"] >
.col-c`: the Strategy panel was hard against the arrow, 15 real px from a
card at 960 x 540). No `:hover`, `touch-action:
manipulation`, a dashed white focus outline, as the tabs. An arrow only turns
the window: it posts nothing to the app.

**The keys.** Right arrow or Page Down is the next window, Left arrow or Page
Up the one before. Only those four keys, only while a window at a time is
shown, one window a press (a held key does not spin through them), never with
Ctrl, Alt or the Windows key, and never while typing in an input, a text area
or a drop-down (a tick box is not typing). `tabs.js` still has no key handler.
A Stream Deck **Hotkey** button set to one of the four turns the window only
while that browser is the window in front: Windows gives a key to the window
in front, so with the game in front it goes to the game. The keys keys.py
watches are a separate thing, and none of them is an arrow or a page key.

**The Screen choice** (`#h-view`, a chip in the header): each press moves on
through **Auto**, **All on one screen** and **Windows**. It is kept in
`localStorage` as `main-screen`, so each browser (a projector, a monitor, a
tablet) keeps its own.

- Auto: by the window's size, as in the table above.
- All on one screen: the three columns whatever the size, down to a scale of
  0.4. A big projected picture reads well at it.
- Windows: a window at a time whatever the size, bigger, with the arrows.

A choice made by hand holds on any landscape screen; only Auto stacks a tiny
one. The chip is hidden only on an upright screen (`@media (orientation:
portrait)`), where the panels stack whatever is chosen. A small landscape
window that Auto has stacked keeps the chip: it is the only way to ask for
All or Windows there.

**The things to press keep their real size.** Only the arrows were divided by
`--fit-z` at first. Everything else on Main is drawn on the canvas and shrank
with it: measured at 960 x 540 during an offer, Lock this plan was 35 px
tall, Unlock plan 21, the Ask Bernie tick box 9 and the Screen chip 14; on a
phone on its side at "All on one screen" the chip, the only way back, was 62
x 8 px. Now (rules under `html:not(.stack)`, each length divided by
`--fit-z`):

| Control | Real size |
|---|---|
| Ask Bernie, Lock this plan | 64 px tall at least (never under their canvas sizes, 74 and 56) |
| Unlock plan, Switch to Plan (`#guide`) | 48 px tall, 96 px wide at least |
| The Ask Bernie tick box, and its label | 22 x 22 px, in a label 44 px tall with 13 px words |
| The Screen chip | 13 px words with 7 px above and below: about 32 px tall |

Lock this plan now sits beside Ask Bernie on the first row (`order`), with
the plan's words under them: two rows of 64 px did not fit 960 x 540 with a
plan locked. Either button locks the offer. The countdown's buttons are wide
rather than tall, and reach into the bar's own padding (a negative margin),
because every px of height the countdown or the top bar takes comes off the
panels and so off the scale. The cost at 960 x 540, measured: window 1 about
4% smaller (the taller Ask Bernie button), 6% with a plan locked; window 2
with no plan locked the same as before. Stacked, nothing is scaled and every
size is as it was.

**Ask Bernie** moved from a bar across the page into the first column, above
the map (`#bernie` inside `.col-a`): the bar took a whole row of a short
screen for one button. The plan on offer (`#bn-mid`) takes a row of its own
under the button and is hidden until there is something to say; Lock this plan
comes after it. It is in window 1 only. So while Bernie is checking or has a
plan on offer (`bernieWindow()`, called with every state), a Main showing a
window at a time shows window 1 whatever the driver chose, and `#deck.held`
dims the arrows: they and the keys do nothing, because a press meant for Lock
that lands on an arrow must never turn the plan off the screen. When it ends,
the driver's own window comes back. If the app stops answering part way
through an offer (more than 8 failed polls) the hold is let go. It is let go
too when the app answers with a state that has stopped moving (`error` set:
the server keeps serving its last good state while a fault lasts, and an
offer in that state never runs out, so Main sat on window 1 with dead arrows
under "Data stopped").

**Lock this plan had never been on screen.** The stylesheet hides `#bn-lock`
and Main's `#bn-claude` (`display: none`), and the scripts "showed" them by
clearing the element's own style, which leaves the stylesheet's rule in force.
Since Ask Bernie was added, the Lock button had never been seen on Main or
Pit, nor "✓ Claude" on Main. They are now shown with a real value (`block`,
`inline-block`), and a test looks for the same mistake on all five pages.

### Pit (`web/pit.html`)

- Each `.gauge` is a size container (`container-type: size`, `overflow:
  hidden`) and its figure is sized from the gauge's own height:
  `clamp(14px, min(6vw, calc((100cqh - 2.3em) / 1.05)), 100px)`, the 2.3em
  being its label and sub-line. The old `vw` declaration comes before it for a
  browser without container units, where the figure is clipped to its box
  instead. The gauges row keeps a floor of 4.6em.
- Ask Bernie and the plan buttons share one wrapping row (`#actions` holds
  `#bernie` and `#buttons`): a short screen has no height for a row each.
- The plan on offer and Lock this plan have a row of their own above that
  one (`#offer`), shown only while there is an offer. Its height comes off the
  call box and the gauges, so the buttons do not move when it comes or goes.
  (The offer was first put in the buttons' own row, `#bernie.wide`, and took
  all of it: at 960 x 540 a press on Lock A as a plan arrived landed on Lock
  B, and a press on Lock this plan as its 15 seconds ran out landed on
  "Voice: on".) The row wraps: on an upright phone the plan is across the
  screen and Lock this plan across the screen under it, where one unwrapping
  line had left Lock this plan off the right edge.
- A press on a plan or voice button within 0.7 s of the buttons moving is
  not taken (`noteButtons()`, `justMoved()`). What still moves them is the
  "Last call" line under them, which grows from one line to four on an
  upright phone as Bernie says the plan (46 px, most of a row).

### Its tests

- `tests/test_pages.py`, `MainOneScreenTests`: no 1000 px query; the wrapper;
  `#guide` on every window; the constants; which sizes show all, a window at a
  time or a stack, worked through with the page's own constants; shrinking at
  once and growing back by 5%; the three windows; window 3; the arrows; the
  keys; Ask Bernie's hold on window 1; the plan's own row; the Screen chip;
  the map's and the timing's floors.
- `ShownWhenMeantTests`: nothing the stylesheet hides is shown with an empty
  style, on any of the five pages; Lock this plan gets `block` on both.
- `PitShortScreenTests`: the gauge as a size container, the figure from `cqh`
  with the `vw` declaration first, the row's floor, `#actions`, the offer's
  own row above it (`#offer`), its wrapping, and no press taken on a button
  that has just moved.
- `MainOneScreenTests` also works the fit's sums through in Python on the
  measured case (1.414 times over at 0.75, 0.62 fits): the step back up, and
  the ten-second check keeping a size that still fits. `PartSeenStopTests`:
  the "Last stop" line for a stop seen only from part-way through.
- `tests/test_touch_tabs.py`, `ClearOfTheButtonsTests`: the page order with
  the new markup, the arrows' 64, 16 and 40 px against the tabs' own
  figures in `tabs.css`, the same 40 px beside the plan cards in window 2,
  and the real sizes of Main's buttons.

### Checked by eye, and still to check

Checked in a desktop browser against the demo race at 960 x 540, 700 x 400,
600 x 290, 1920 x 1080 and 800 x 1100 (upright): no page scroll at the
landscape sizes, the arrows' gaps as above, the gauges inside their boxes.
**Not yet checked on the projector itself or on a touch screen.**

Known, and left as they are:

- An offer on Main at 960 x 540 makes Ask Bernie's box taller (the plan's
  words under the two buttons): the scale drops from about 0.69 to about 0.56
  for the 15 seconds, to about 0.52 with a plan locked as well, and grows
  back after. 0.5 is the floor, so that last case has little to spare: with
  more on the screen than the demo race shows, the first column would scroll.
- The hold lasts through "checking" and the 15 s offer: windows 2 and 3 cannot
  be looked at on that screen meanwhile (Pit shows the offer too).
- Window 3 with only the weather panel is mostly empty at 960 x 540.
- At very small sizes chosen by hand (600 x 290, with the phone rail) the 40 px
  gutter pushes Ask Bernie's tick box onto a second row; nothing overlaps.

## Tests

No tests run while LMU or iRacing is running.

New `tests/test_tabs.py`, for index, pit, stops and review:

- exactly one `nav.tabs` with `aria-label="Screens"`;
- four `a.tab` links in order with the right addresses and words;
- exactly one `aria-current="page"`, on the page's own link;
- the nav block is the same in every page once `aria-current` is removed;
- the nav is the first element in `<body>`;
- the tabs.css link comes after the last inline `</style>` in `<head>`, and
  tabs.js is loaded with `defer`;
- no `viewport-fit` in any page;
- the old link words are gone;
- Pit order: nav, then `id="call"`, then `id="bernie"` and `id="buttons"`
  (now: the call, the gauges, `id="actions"`, and in it `id="bernie"` and
  `id="buttons"`);
- Main order: nav, then `<header>`, then `id="guide"` and `id="bernie"` (now:
  `<header>`, `id="guide"`, `id="deck"`, `<main>`, and in it `id="bernie"`).

tabs.css:

- tab height floor at least 64 px, gap floor at least 12 px, label floor at
  least 20 px (at least 17 px in the narrow query);
- sticky with `top: 0`;
- no `:hover`; `touch-action: manipulation`; a `:focus-visible` rule using
  dashed and white, and no #3B9EFF;
- the rail query includes `pointer: coarse` and `max-width: 999px`;
- the rail padding rule uses `html body`;
- a `vh` declaration before the `dvh` one;
- a rule for `[aria-current="page"]`;
- in rail mode, the four tabs and gaps take at most 80% of a 390 px height,
  and the content starts at least 40 px right of the rail;
- "Review" fits its tab at the common upright widths (2 px side padding from
  360 to 419 px wide).

tabs.js: no `innerHTML`; no `keydown` or `keyup`; a `pageshow` handler;
`/api/info` with an AbortController; `tabsCall` defined; the cue cleared to
plain "Pit" after 3 s with no state (`tabsStale`); no `location.search`.

Server: `GET /stops`, `/tabs.css` and `/tabs.js` answer 200 with
`text/html`, `text/css` and `text/javascript` plus `nosniff`; `/pit?x=1`
answers 200.

Existing tests to extend: `tests/test_server_security.py` (add `/stops`,
`/tabs.css` and `/tabs.js` to the routes refused for a rebinding name),
`tests/test_app_icon.py` (add stops.html to the favicon check), the packaging
test (stops.html, tabs.css and tabs.js are in web/), and a launcher test that
the four button names and addresses match the tabs.

**Manual checks**, never while a game runs:

- sizes 320×568, 375×812, 812×375 (rail), 768×1024, 1024×768, 1920×1080;
- on the real cockpit device, measure a tab with a ruler;
- one tap per tab; a fast double tap;
- press Lock and drag onto a tab: no navigation;
- a drag starting on the bar: no navigation;
- Back, then tap a tab: it works;
- stop the app and tap a tab: the screen stays and shows the notice;
- the BOX cue shows on the Pit tab from Stops during the demo race;
- Main's drop-downs, tick boxes and inputs under the dark colour scheme;
- keyboard Tab and Enter.

## Docs to update in the same change

- README: the screens list and the route table.
- USER-MANUAL: the start-window buttons, the screens table, the Pit and Review
  sections, and a new short section "Moving between screens" (including the
  BOX cue and the "App not answering" notice).
- docs/API.md: the routes `/stops`, `/tabs.css` and `/tabs.js`; add `/review`
  to the "used by" column for `/api/state` and `/api/info`.
- docs/ARCHITECTURE.md: the web files table and the `web/` list.
- CHANGELOG.

## Work list, in order

1. server.py: `/stops`, the static map, `nosniff` on every response. Tests.
2. tabs.css and tabs.js. Tests.
3. The bar in index.html, pit.html and review.html; the placeholder
   stops.html; remove the old links. Tests.
4. The BOX cue hook in Main and Stops; Review's one-second poll.
5. The launcher's four buttons. Test.
6. Extend the security, icon and packaging tests.
7. Docs; then the manual checks.

## What the review changed

The first draft was reviewed against the code. Its fixes are all in the plan
above. In short:

- It claimed the new files would be sent with `nosniff`, but `_send` does not
  send it; now `_send` does, for everything.
- A full-height left rail put the Review tab beside Pit's Lock button; the rail
  is now top-aligned with an empty strip at its foot, and only on phones in
  landscape.
- The bar's CSS lost to pit.html's body padding; the link now comes after the
  inline style and the rail rule uses `html body`.
- The pit bar did not reach the screen edges; negative margins fix that.
- `viewport-fit=cover` would have let all content run under a notch; dropped.
- The "going" latch was never cleared after Back; `pageshow` clears it.
- A tab tap with the app down lost the screen; tabs.js now checks first.
- The slip and swipe guards protected nothing; dropped.
- Carrying the query string between tabs was not needed; dropped.
- The focus colour was the wet and LMP2 blue; now dashed white.
- The contrast figure was wrong (about 7.1 to 1, not 7.6); still above 7.
- On Main, the buttons are near the bar, not on the far edge; the plan now says
  so and a test checks the order.
- The start window and two existing tests that list pages were missed; added.
- The "no key handler anywhere" test would block a future Escape key; it now
  covers tabs.js only.
- A teammate's join request could be missed on other screens; a slim strip now
  shows on Main, Stops and Review on the race PC.
- A driver who taps away from Pit lost the box call on screen; the Pit tab now
  carries it.
- `dvh` had no fallback; `vh` comes first.
- The rail could fire on a tablet with its keyboard open; the query now needs a
  coarse pointer and a width under 1000 px.
- "Review" did not fit at 320 px; the label shrinks below 360 px.
- The cockpit device was assumed to be an iPad; it is an open question.
- The dark colour scheme changes native controls; it is now a deliberate,
  checked change.

## Open questions for the owner

Each has a recommended answer; the plan is written to the recommendation.

1. **Phones on their side.** Keep the left rail, or the same top bar
   everywhere, losing about 15% of the height? *Recommended: keep the rail,
   phones only.*
2. **Which device sits in the cockpit** (full-size iPad, another tablet, a
   phone or a monitor)? Can you measure a 64 px tab with a ruler?
   *Recommended: measure it; if it is under about 15 mm, raise the floor.*
3. **BOX cue on the Pit tab.** On by default? *Recommended: yes.*
4. **Ask Bernie's 15 s offer away from Pit.** Show a slim "Lock this plan
   (n s)" strip on Stops and Review, or are the backtick key, the Stream Deck,
   Main and Pit enough? *Recommended: enough as they are; keep the bar
   uncluttered.*
5. **Ship order.** The bar first with a placeholder Stops page, or wait for the
   real Stops screen? *Recommended: build the bar first, ship both together in
   0.7.2.*
6. **Start-window buttons.** Rename to "Main screen", "Pit screen", "Stops",
   "Review"? *Recommended: yes.*
7. **Mouse-only desktops.** 64 px everywhere, or a slimmer 56 px bar on
   fine-pointer screens? *Recommended: 64 px everywhere, one look.*
8. **Dark colour scheme.** Accept the darker native controls on Main and dark
   scroll bars on Review? *Recommended: yes, after the check by eye.*
