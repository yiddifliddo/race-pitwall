# Touch tabs on every screen plan (for 0.7.2)

**Stage 1 built for 0.7.2** (work list steps 1 to 6, and the docs): the bar on
every page, `tabs.css`, `tabs.js`, the placeholder `stops.html`, the BOX cue
(always on, as the owner chose), the start window's four buttons, and the
safety headers. The tests are in `tests/test_touch_tabs.py` (named
`test_tabs.py` below). The manual checks on real devices are still to do, and
the cockpit device is still an open question, so the 64 px floor stays. The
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
  race PC only.
- **Pit:** the bar goes above `.top`, so the order is bar, `.top`, the call,
  then Ask Bernie and the plan buttons at the bottom. The call text already
  re-fits on resize and every tick. Never an Approve button. A teammate's lock
  shows as Pit's own "Plan B locked by <teammate>" line, never in the bar.
- **Review:** the bar goes above `<header>`.
- **Stops:** bar, header, then the class chips (at least 48 px) below the
  header, never in the bar.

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
- Pit order: nav, then `id="call"`, then `id="bernie"` and `id="buttons"`;
- Main order: nav, then `<header>`, then `id="guide"` and `id="bernie"`.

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
