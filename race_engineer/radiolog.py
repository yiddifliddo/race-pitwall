"""The radio log: what each spoken call was made from, and when it was said.

One file per session, written while a session is live (a game, or the demo race), next to the lap
log and with the same name: logs\\<track>\\<stamp>-radio.jsonl beside logs\\<track>\\<stamp>.jsonl.
It starts with the first call of the session (the lap log then takes the same stamp), so a session
left before a lap is done has a radio log and no lap log. It is closed, with its "end" line, when
the session ends, when the game goes away (the app waits for a game: nothing is written then) and
when the app stops; if the same session comes back, the same file goes on, with a new header and
the call numbers going on from where they were.

One JSON object a line. The first is the header: {"type": "session", "track", "game", "lap_log" (the
lap log's name: it is only written once a lap is done), "started"}. Then one line for each thing that happens to a call, each with:
    "wall"   the PC's clock, local time to the millisecond ("2026-12-16T21:03:04.123")
    "t"      the session time in seconds, "lap" the lap in progress, "frac" how far round it (0 to 1),
             as at the last update of the app (a voice event between updates takes the last one)
    "id"     the call's number in this session (each voice event goes to the log of the
             session that made the line: a line left over from the last session is not written here)
    "event"  one of:
        made      the words as first built: "words", "src" (radio, pit, traffic, key), "tag",
                  "priority" (0 info, 1 traffic, 2 urgent), "figures" (the live figures the words
                  were built from: gaps, tread, temperatures, place ...), "keep_s" for a held call
        held      why it waits ("why": not on a straight, a pack, a car close, a car alongside, voice
                  busy, Ask Bernie answering ...), once each time the reason changes
        must_hear a must-hear warning that waited for a fight or a car alongside goes (radio.py,
                  pitcalls.py): "tag", "waited_s" (from the first moment it waited for the fight),
                  "why" ("10 s up in a fight", "no longer alongside", "the fight is over")
        reworded  the words at release, when they differ from the ones made, with the figures used
        quiet_end (no call: "id" null) the last laps of a race begin (radio.end_quiet): "laps_left"; the
                  calls they leave unsaid are "dropped" with "the last laps: not needed now"
        queued    handed to the voice ("voice": piper or windows, "stale_s": how long it may wait)
        started   the voice began it ("voice"; "data_age_s": seconds from the moment its figures
                  were read to now; "synth_s" for Piper)
        finished  said to the end
        cut       stopped part way ("why")
        dropped   never said ("why": stale, a newer call came, no longer true, too old, out of the
                  pits, voice off, session over, too old after Ask Bernie ...)
        retry     cut off or dropped by the voice (lost: voice.lost_line), so not said: due again
                  once, said at the next free moment if still true and fresh ("why": what the voice
                  did, "cut off (an urgent call came)", "dropped (stale)"; "tag"; "fresh_s": how
                  long after being lost it may still go). The same id goes on: reworded, queued,
                  started, finished, or a "dropped" line ("too old to say again", "no longer true",
                  "lost again: ...; said again once at most": one retry per call)
        waiting   the Piper voice is loading or has stopped ("why", a short reason): kept until it is
                  back, then "queued"; the other voice never takes it
        error     the voice failed it ("error": the kind of error only)
    The voices' reasons are cut to their first words (no error text, no folder names).
    and at the end of the session one {"event": "end", "unfinished": [ids]} line.
Lines with no call ("id": null) and "event": "pit" record a pit stop's own moments (pitlog.py,
engineer.py), with "what":
        estimate  the game's estimate of the stop at the pit entry and at each change in the pit lane
                  ("total_s", "refuel_s", "tyres_s", "repair_s": the game's repair; "app_repair_s" and
                  "app_repair_from": the app's; "at_s": seconds after the pit entry)
        rejoin    where the car was predicted to come out, at each point ("at": one lap, half a lap,
                  pit entry, stopped, leaving; "place", "class_place", "t_s", "plan", "locked" ...)
        exit      where it came out ("place", "class_place"), with "still_s" and "lane_s"
Lines with no call and "event": "duck" record the game's volume during calls (ducking.py), with
"what":
        down      the game lowered as a call began ("percent", "sessions": how many of the game's
                  sound sessions)
        up        back to the driver's volume ("held_s": how long it was lowered; "why": "app
                  stopping" when the app stopped)
        kept      the driver changed the game's volume during a call: theirs is kept ("process",
                  "volume")
        restored  put back at start-up after the last run stopped part way through a call ("sessions")
        off       Windows refused: lowering the game is off for the rest of the run ("why": the kind
                  of error only)

Cheap by design: one short line appended at a time to a file kept open, flushed as it goes (no
fsync); any error writing it is ignored, so a full disk never stops a call. Standard library only.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

VOICE_EVENTS = {"playing": "started", "done": "finished", "interrupted": "cut", "dropped": "dropped",
                "error": "error", "queued": "queued", "held": "waiting"}
TERMINAL = ("finished", "cut", "dropped", "error")
KEEP_CALLS = 400                     # calls remembered at once (for the data age); the oldest go first
REASON_CHARS = 60                    # a voice's reason is cut to this many characters


def short_reason(text) -> str | None:
    """A voice's reason or error, short and with nothing of the PC in it: the words before the
    first colon ("the voice helper failed: cannot load the voice from <folder>" -> "the voice
    helper failed"; "OSError: ..." -> "OSError"); anything with a folder name in it goes."""
    if text is None:
        return None
    s = str(text).split(":", 1)[0].strip()[:REASON_CHARS]
    if not s or "\\" in s or "/" in s:
        return "voice error"
    return s


def wall_text(t: float) -> str:
    """Local time to the millisecond: 2026-12-16T21:03:04.123."""
    return datetime.fromtimestamp(t).isoformat(timespec="milliseconds")


class RadioLog:
    """The radio log of one session. Calls get their numbers here (new_id()) even when nothing is
    written, so the calls never depend on the log working."""

    def __init__(self, first_id: int = 0):
        self._lock = threading.Lock()
        self._next = first_id             # the numbers go on from here (the same session come back)
        self._open = None                 # () -> (path, header) once the session is live
        self._file = None
        self._failed = False
        self._closed = False              # closed: nothing more is written
        self.path: Path | None = None
        self.where: dict = {"t": None, "lap": None, "frac": None}
        self._calls: dict[int, float] = {}    # id -> when its figures were read (time.time())

    # -- set up -----------------------------------------------------------------------------------
    def live(self, opener) -> None:
        """The session is live: `opener()` gives (path, header) when the first line is written
        (path None: no log, e.g. logs switched off). Only the first call counts."""
        if self._open is None:
            self._open = opener

    @property
    def is_live(self) -> bool:
        """The session is live and the log not closed."""
        return self._open is not None and not self._closed

    @property
    def last_id(self) -> int:
        return self._next

    def at(self, t: float | None, lap: int | None, frac: float | None) -> None:
        """Where the session is now (each update)."""
        self.where = {"t": None if t is None else round(t, 2), "lap": lap,
                      "frac": None if frac is None else round(frac % 1.0, 3)}

    def new_id(self) -> int:
        with self._lock:
            self._next += 1
            return self._next

    # -- events -----------------------------------------------------------------------------------
    def event(self, kind: str, cid: int | None, *, worded_at: float | None = None, **fields) -> None:
        """One thing that happened to call `cid`. `worded_at`: when the figures in its words were
        read (made, reworded, queued); "started" works the data age out from it."""
        if self._closed:
            return
        now = time.time()
        with self._lock:
            if cid is not None:
                if kind in ("made", "reworded") or (kind == "queued" and worded_at is not None):
                    self._calls[cid] = worded_at if worded_at is not None else now
                    if len(self._calls) > KEEP_CALLS:
                        self._calls.pop(next(iter(self._calls)))
                elif kind == "started" and cid in self._calls:
                    fields["data_age_s"] = round(now - self._calls[cid], 2)
                elif kind in TERMINAL:
                    self._calls.pop(cid, None)
        row = {"wall": wall_text(now), **self.where, "id": cid, "event": kind}
        row.update({k: v for k, v in fields.items() if v is not None})
        self._write(row)

    def voice_event(self, line, status: str, info: dict) -> None:
        """A voice's report on a line (voice.Speaker.on_event). Lines with no call id (none of this
        session's) are left out."""
        cid = getattr(line, "cid", None)
        kind = VOICE_EVENTS.get(status)
        if cid is None or kind is None:
            return
        info = dict(info or {})
        fields = {k: info[k] for k in ("voice", "synth_s", "audio_s", "cached") if k in info}
        for k in ("why", "error"):               # short, and nothing of the PC (folders, messages)
            if info.get(k) is not None:
                fields[k] = short_reason(info[k])
        if kind == "queued":
            fields["stale_s"] = getattr(line, "stale_s", None)
            self.event(kind, cid, worded_at=getattr(line, "worded_at", None), **fields)
        else:
            self.event(kind, cid, **fields)

    def close(self) -> None:
        """The session is over (or the game went away, or the app stops): an "end" line, and the
        file is closed. Nothing is written after this."""
        with self._lock:
            if self._closed:
                return
            if self._file is None:
                self._closed = True
                return
            unfinished = sorted(self._calls)
        self._write({"wall": wall_text(time.time()), **self.where, "id": None, "event": "end",
                     "unfinished": unfinished})
        with self._lock:
            try:
                self._file.close()
            except OSError:
                pass
            self._file = None
            self._closed = True

    # -- the file ---------------------------------------------------------------------------------
    def _write(self, row: dict) -> None:
        with self._lock:
            if self._closed:
                return
            if self._file is None:
                if self._open is None or self._failed:
                    return                    # no session yet, or the file cannot be made: no log
                try:
                    path, header = self._open()
                    if path is None:
                        self._failed = True
                        return
                    path = Path(path)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    self._file = path.open("a", encoding="utf-8", buffering=1)
                    self.path = path
                    self._file.write(json.dumps({"type": "session", **(header or {})}) + "\n")
                except Exception:             # noqa: BLE001 - a log that cannot be opened is no log
                    self._failed = True
                    self._file = None
                    return
            try:
                self._file.write(json.dumps(row, default=str) + "\n")
            except Exception:                 # noqa: BLE001 - a full disk must never stop a call
                pass
