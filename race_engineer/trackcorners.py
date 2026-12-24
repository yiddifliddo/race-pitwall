"""Track Guide Mode's corner data: which layout the game is on, and that layout's corners.

The data is one packed file, web/track-corners.json, beside the pages (so the download carries it
with them) but never served: the server sends only the names on its own lists. It is read once, the
first time a layout is asked for. Standard library only; nothing here ever raises, whatever the
game's name, the length or the file: no data is no guide (None), never a fault.

The file (v 1):

    {"v": 1,
     "names":   {"<folded LMU track name>": ["<layout key>", <LMU lap length m>]},
     "venues":  {"<layout key>": ["<folded venue word>", ...]},
     "layouts": {"<Location>/<layout file>": {"title", "len" (research length m, or null),
                 "sure" ("ok" or "guess"), "c": [corner, ...] in lap order, or "same": "<layout key>"
                 (the same corners as that layout)}}}

and a corner is {"n", "name", "say", "dir", "pos" (metres from the research's line, or null: never
spoken), "key", "tips": {"all": [...], "gt": [...], "proto": [...]}}.

lookup(track_name, length_m) gives the layout the game is on, as trackguide.TrackGuide wants it
(its `lookup`): {"key", "title", "len", "sure", "c"} with "same" already followed, and with them
"guide" (False: there is no guide for this layout yet, and "why" says which of "guess", "no length"
or "no places" it is), "by" ("name" or "venue") and "game_len" (the game's lap length the name is
known with, None when found by venue). None when the layout is not known.

How a layout is found (the game's name is folded like every track name: schedule._fold):

1. By name. The folded name is in "names" and the lap length is within 0.5% of the length the game
   has been seen to give under that name: that layout. A known name with another length: nothing.
2. By venue, for a name not in "names", and only for the layouts under "venues" (those whose name
   in the game has not been seen yet). The name has to hold one of a layout's venue words, and all
   the layouts it fits have to be of one venue. Of those the nearest in length is taken, if it is
   within 1.5%, and if every other layout of that venue is at least 1% further off. Never by
   length across venues: several circuits are within a few metres of one another.
3. By name only, never by length: two layouts of one venue whose lengths are within 2.5% of each
   other (Paul Ricard 1A and 1A-V2, Monza and Curva Grande, Le Mans and Mulsanne, Silverstone's two
   Grand Prix layouts), and any venue with a layout whose length is not known (Fuji's Classic
   layout, Paul Ricard's 1A-V2 Short). Those wait until the game's own name for them is in "names".
   Layouts with the same corners (the ELMS pits at Spa, Imola and Portimao) are one layout here.

A name and length that find nothing are worth adding to the file: `log`, if given, is called with one
plain line the first time each is seen (the server prints it, so it is in the log folder's app.log).
"""
from __future__ import annotations

import copy
import json
import math
import threading
from pathlib import Path

from .schedule import _fold

FILE = "track-corners.json"
PATH = Path(__file__).parent / "web" / FILE      # the pages' folder (server.WEB), in source and in the download
VERSION = 1
MAX_BYTES = 4_000_000        # a file bigger than this is not the corner data
MAX_NAME = 200               # ... and a track name longer than this is not a track name
NAME_PCT = 0.5               # by name: the lap length is within this of the length seen under that name
VENUE_PCT = 1.5              # by venue: the nearest layout is within this...
CLEAR_PCT = 1.0              # ...and every other layout of the venue is at least this much further off
NAME_ONLY_PCT = VENUE_PCT + CLEAR_PCT    # two layouts of a venue this close in length: by name only
MIN_WORD = 4                 # a venue word shorter than this could be inside any name
TOLD_MAX = 200               # names and lengths not found that are remembered (each is logged once)

_lock = threading.Lock()
_loaded: "Corners | None" = None
_told: set = set()


def _num(x) -> bool:
    try:
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    except OverflowError:                         # a whole number too long to be a place or a length
        return False


def _length(x) -> float | None:
    """A lap length in metres, or None if it is not one."""
    return float(x) if _num(x) and 0 < x < 1e6 else None


def _venue(key: str) -> str:
    """The venue of a layout key ("Spa_2023/SpaELMS" is of "Spa_2023")."""
    return key.split("/", 1)[0]


class Corners:
    """The packed file, checked: `names` {folded name: (layout key, the game's length)}, `venues`
    {layout key: (venue word, ...)}, `layouts` {layout key: its dict as packed}, and `problem` (why
    there is no data, in plain words; None when the file was read). What is not as it should be is
    left out, so nothing that reads these has to check again."""

    def __init__(self, doc=None, problem: str | None = None):
        self.names: dict = {}
        self.venues: dict = {}
        self.layouts: dict = {}
        self.seen: dict = {}         # layout key -> the game's own lap length (those seen under a name)
        self.problem = problem
        if problem is not None:
            return
        if not isinstance(doc, dict) or doc.get("v") != VERSION or isinstance(doc.get("v"), bool):
            self.problem = "not corner data of a kind this version reads"
            return
        layouts = doc.get("layouts")
        for key, lay in (layouts.items() if isinstance(layouts, dict) else ()):
            if isinstance(key, str) and key.strip() and isinstance(lay, dict):
                self.layouts[key] = lay
        if not self.layouts:
            self.problem = "no layouts in it"
            return
        names = doc.get("names")
        for name, row in (names.items() if isinstance(names, dict) else ()):
            if not (isinstance(name, str) and name and isinstance(row, (list, tuple)) and len(row) == 2):
                continue
            key, length = row[0], _length(row[1])
            if isinstance(key, str) and key in self.layouts and length is not None:
                self.names[name] = (key, length)
        venues = doc.get("venues")
        for key, words in (venues.items() if isinstance(venues, dict) else ()):
            if not (isinstance(key, str) and key in self.layouts and isinstance(words, (list, tuple))):
                continue
            words = tuple(w for w in words if isinstance(w, str) and len(w) >= MIN_WORD and w == _fold(w))
            if words:
                self.venues[key] = words
        # The game's own length for each layout seen under a name (the first, if under more than one).
        for key, length in self.names.values():
            self.seen.setdefault(key, length)

    def base(self, key: str) -> str:
        """The layout whose corners this one has: itself, or its "same"."""
        same = self.layouts[key].get("same")
        if isinstance(same, str) and same != key and isinstance(self.layouts.get(same, {}).get("c"), (list, tuple)):
            return same
        return key

    def length(self, key: str) -> float | None:
        """The lap length to compare the game's with: the game's own if the layout has been seen
        there, else the research's. None: not known."""
        return self.seen.get(key) or _length(self.layouts[key].get("len"))

    def entry(self, key: str, by: str = "name") -> dict:
        """One layout as lookup() gives it: a copy, so nothing done to it reaches the data."""
        lay = self.layouts[key]
        rows = self.layouts[self.base(key)].get("c")
        corners = [copy.deepcopy(c) for c in rows if isinstance(c, dict)] if isinstance(rows, (list, tuple)) else []
        title = lay.get("title")
        length = _length(lay.get("len"))
        sure = lay.get("sure") if isinstance(lay.get("sure"), str) else "guess"
        if sure != "ok":
            why = "guess"
        elif length is None:
            why = "no length"
        elif not any(_num(c.get("pos")) for c in corners):
            why = "no places"
        else:
            why = None
        return {"key": key, "title": title.strip() if isinstance(title, str) and title.strip() else key,
                "len": lay.get("len") if length is not None else None, "sure": sure, "c": corners,
                "guide": why is None, "why": why, "by": by,
                "game_len": self.seen.get(key) if by == "name" else None}


def read(path=None) -> Corners:
    """The packed file at `path` (the app's own when None), checked. A file that is missing, too
    big, not JSON or not corner data gives a Corners with nothing in it and its `problem` set."""
    try:
        with open(PATH if path is None else path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return Corners(problem="the file is too big")
        return Corners(json.loads(raw.decode("utf-8-sig")))
    except OSError as exc:
        return Corners(problem=f"the file cannot be read ({exc.strerror or type(exc).__name__})")
    except Exception as exc:                      # noqa: BLE001 - a corrupt file is no data, never a fault
        return Corners(problem=f"the file is not right ({type(exc).__name__})")


def load() -> Corners:
    """The app's corner data, read once."""
    global _loaded
    if _loaded is None:
        with _lock:
            if _loaded is None:
                _loaded = read()
    return _loaded


def problem() -> str | None:
    """Why there is no corner data at all (plain words), or None when the file was read."""
    return load().problem


def _by_venue(data: Corners, folded: str, length: float) -> tuple:
    """Rule 2 and rule 3 of the module's note: (layout key, None), or (None, why not)."""
    fits = [k for k, words in data.venues.items() if any(w in folded for w in words)]
    if not fits:
        return None, "the name is not known"
    if len({_venue(k) for k in fits}) != 1:
        return None, "the name fits more than one venue"
    venue = _venue(fits[0])
    there = [k for k in data.layouts if _venue(k) == venue]
    ref = {k: data.length(k) for k in there}

    def off(k: str) -> float:
        return abs(length - ref[k]) / ref[k] * 100.0

    known = [k for k in fits if ref[k] is not None]
    if not known:
        return None, "no layout of that venue to tell by length"
    best = min(known, key=off)                    # the first in the file's order of two as near
    if off(best) > VENUE_PCT:
        return None, "no layout of that venue is that long"
    group = data.base(best)
    for k in there:
        if data.base(k) == group:
            continue                              # the same corners: the same layout here
        if ref[k] is None:
            return None, "a layout of that venue has no length: by name only"
        if abs(ref[k] - ref[best]) / ref[best] * 100.0 <= NAME_ONLY_PCT:
            return None, "two layouts of that venue are that long: by name only"
        if off(k) < off(best) + CLEAR_PCT:
            return None, "two layouts of that venue are near that length"
    return best, None


def find(track_name, length_m, data: Corners | None = None) -> tuple:
    """Which layout the game's track name and lap length are: (layout key, "name" or "venue"), or
    (None, why not, in plain words). Pure: it reads only `data` (the app's own when None)."""
    try:
        data = load() if data is None else data
        if not isinstance(data, Corners) or not data.layouts:
            return None, getattr(data, "problem", None) or "no corner data"
        if not isinstance(track_name, str) or len(track_name) > MAX_NAME:
            return None, "no track name"
        folded = _fold(track_name)
        if not folded:
            return None, "no track name"
        length = _length(length_m)
        if length is None:
            return None, "no lap length"
        if folded in data.names:
            key, seen = data.names[folded]
            if abs(length - seen) / seen * 100.0 <= NAME_PCT:
                return key, "name"
            return None, f"the name is known with a lap of {seen:.1f} m"
        key, why = _by_venue(data, folded, length)
        return (key, "venue") if key is not None else (None, why)
    except Exception as exc:                      # noqa: BLE001 - never a fault
        return None, f"it could not be looked for ({type(exc).__name__})"


def miss_words(track_name, length_m, why) -> str:
    """The line for the log when a track finds no layout, with what to add to the file."""
    name = "".join(ch if ch.isprintable() else " " for ch in str(track_name))[:MAX_NAME].strip()
    length = _length(length_m)
    metres = f"{length:.1f} m" if length is not None else "no length"
    return f'Track guide: no corner data for "{name}" ({metres}): {why}.'


def lookup(track_name, length_m, *, log=None, data: Corners | None = None) -> dict | None:
    """The layout the game is on, for trackguide.TrackGuide(lookup=...): see the module's note.
    None when it is not known; then `log` (a function taking one line) is called, once for each
    name and length."""
    try:
        data = load() if data is None else data
        key, how = find(track_name, length_m, data)
        if key is not None:
            return data.entry(key, how)
        if callable(log) and isinstance(track_name, str) and track_name.strip():
            length = _length(length_m)
            mark = (_fold(track_name[:MAX_NAME]), round(length) if length is not None else None)
            with _lock:
                tell = mark not in _told and len(_told) < TOLD_MAX
                if tell:
                    _told.add(mark)
            if tell:
                log(miss_words(track_name, length_m, how))
    except Exception:                             # noqa: BLE001 - no data is no guide, never a fault
        pass
    return None
