// The touch tabs at the top of every page (tabs.css; plan: docs/TOUCH-TABS-PLAN.md).
// One tap, one move: the tab you are on does nothing, and a second tap while moving is ignored.
// A tap while the app is not answering keeps the screen you have, instead of the browser's error page.
// With JavaScript off the tabs are still plain links. No HTML built from text, no key handlers, no query strings.
(function () {
  'use strict';
  const nav = document.querySelector('nav.tabs');
  if (!nav) return;
  const HOME = ['/', '/pit', '/stops', '/review'];       // the only places a tab ever goes
  const here = nav.querySelector('a.tab[aria-current="page"]');
  const herePath = here ? here.getAttribute('href') : '';
  const pitTab = nav.querySelector('a.tab[href="/pit"]');
  let going = false, safety = 0, noteTimer = 0, note = null;

  function stop() { going = false; nav.classList.remove('going'); clearTimeout(safety); }

  function notice() {
    if (!note) {
      note = document.createElement('div');
      note.className = 'tabs-note';
      note.setAttribute('role', 'status');
      nav.appendChild(note);
    }
    note.textContent = 'App not answering: staying on this screen';
    note.hidden = false;
    clearTimeout(noteTimer);
    noteTimer = setTimeout(() => { note.hidden = true; }, 3000);
  }

  nav.addEventListener('click', ev => {
    const a = ev.target.closest('a.tab');
    if (!a || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;  // a new window: the browser's own
    ev.preventDefault();
    const to = a.getAttribute('href');
    if (a === here || going || HOME.indexOf(to) < 0) return;
    going = true;
    nav.classList.add('going');
    safety = setTimeout(stop, 3000);
    // Only move once the app answers (800 ms at most), so a crashed app never costs the screen.
    const ctl = new AbortController(), wait = setTimeout(() => ctl.abort(), 800);
    fetch('/api/info', { signal: ctl.signal, cache: 'no-store' })
      .then(r => { clearTimeout(wait); if (!r.ok) throw new Error('not answering'); location.assign(to); })
      .catch(() => { clearTimeout(wait); stop(); notice(); });
  });
  // Back and Forward can bring a page back from the browser's cache with "going" still set.
  window.addEventListener('pageshow', stop);

  // The pit call on the Pit tab ('box': box this lap or next; 'now': box now), on every page but Pit.
  // Follows pit.html drawCall: the same states, so the tab never says more than the Pit screen would.
  function cueOf(s) {
    if (!s || !s.session || !s.player || s.error) return '';    // s.error: the data stopped, the state is old
    const p = s.player, n = s.next_stop || {}, xo = s.crossover;
    if (p.finished || s.session.finished) return '';
    if (!p.in_pit && s.damage && s.damage.major) return 'now';     // a wheel or the bodywork off (lostparts.py)
    if (!p.in_pit && s.tyres && (s.tyres.punctured || []).length) return 'now';
    if (!p.in_pit && s.tyres && (s.tyres.failed || []).length) return 'now';
    if (!p.in_pit && s.penalty && s.penalty.outstanding > 0) return 'now';
    if (p.in_pit) return '';
    if (n.phase === 'box' && n.laps_until == null) return 'now';
    if (xo && xo.call === 'box') return 'now';
    if (!n.source || n.phase === 'pit' || n.phase === 'done' || n.laps_until == null) return '';
    return n.laps_until <= 1 ? 'box' : '';
  }
  // Track Guide Mode (state.track_guide, trackguide.py; picked in the start window). Main and Pit show
  // only the track guide while it is on (their own view), so the tabs to the other screens are gone
  // (tabs.css, html.tgm), and Stops, Review and Setup, if opened, are covered: plain words built
  // here, under the bar (which still has Main and Pit on it), and nothing under the cover takes a
  // press or a key. The Pit tab shows no pit call in the mode. Off again: all as it was.
  const COVERED = herePath !== '/' && herePath !== '/pit';     // Stops, Review, and Setup (no tab of its own)
  const COVER_HEAD = 'Track Guide Mode is on';
  const COVER_MORE = 'This screen is off while Track Guide Mode is on. The track guide is on Main and Pit.';
  let tgm = false, cover = null;
  function guideMode(on) {
    if (on === tgm) return;
    tgm = on;
    document.documentElement.classList.toggle('tgm', on);
    if (!COVERED) return;
    if (on && !cover) {
      cover = document.createElement('div');
      cover.className = 'tgm-cover';
      cover.setAttribute('role', 'status');
      const head = document.createElement('div'), more = document.createElement('div');
      head.className = 'tgm-cover-head';
      head.textContent = COVER_HEAD;
      more.className = 'tgm-cover-more';
      more.textContent = COVER_MORE;
      cover.append(head, more);
      document.body.appendChild(cover);
    }
    if (cover) cover.hidden = !on;
    for (const part of document.body.children) if (part !== nav && part !== cover) part.inert = on;
  }

  let shown = '', lastState = 0;
  window.tabsCall = function (s) {
    if (s && typeof s === 'object') guideMode(!!(s.track_guide && s.track_guide.on));
    if (!pitTab || herePath === '/pit') return;
    if (s && typeof s === 'object') lastState = Date.now();
    const cue = typeof s === 'string' ? s : tgm ? '' : cueOf(s);
    if (cue === shown) return;
    shown = cue;
    pitTab.className = 'tab' + (cue ? ' ' + cue : '');
    if (!cue) { pitTab.textContent = 'Pit'; return; }
    const pre = document.createElement('span');
    pre.className = 'tab-pre';
    pre.textContent = 'Pit ·\u00a0';     // a no-break space: a flex item's own space is dropped
    pitTab.replaceChildren(pre, document.createTextNode(cue === 'now' ? 'BOX NOW' : 'BOX'));
  };
  // Never a stuck call: with no state for 3 s (the app stopped or restarting, a poll hanging or
  // failing), the cue goes back to plain "Pit". The pages' own polls swallow their failures.
  const STALE_MS = 3000;
  window.tabsStale = function (now) {
    if (shown && now - lastState > STALE_MS) window.tabsCall('');
  };
  if (pitTab && herePath !== '/pit') setInterval(() => window.tabsStale(Date.now()), 1000);

  // Stops, Review and Setup: the state asked for once as the page opens, so Track Guide Mode's cover
  // is there at once and not a second later (their own polls go on from there).
  if (COVERED) {
    fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(s => window.tabsCall(s)).catch(() => {});
  }

  // Review has no live poll of its own: ask for the state once a second, for the Pit tab (and for
  // Track Guide Mode's cover) only.
  if (herePath === '/review') {
    let busy = false;
    setInterval(() => {
      if (busy) return;
      busy = true;
      fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(window.tabsCall)
        .catch(() => {}).then(() => { busy = false; });
    }, 1000);
  }
})();
