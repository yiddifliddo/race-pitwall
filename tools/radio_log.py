"""Read a radio log (logs\\<track>\\<stamp>-radio.jsonl): one line per call, and a summary.

    python tools/radio_log.py logs\\le-mans\\20261216-210304-radio.jsonl
    python tools/radio_log.py <file> --late 2      only the calls whose figures were more than 2 s old
                                                    when the voice began them (the default is 2.0)
    python tools/radio_log.py <file> --all         every call, however fresh

Each line: the lap, when the call was made and when the voice began it (the PC's clock), the data
age (seconds from reading its figures to the voice starting it), how long it was held before it
was handed to the voice, what became of it (said, cut, dropped and why; "after a retry" when the
voice lost it once and it was due again), and its words (as said, if reworded). The summary: how many were said, how many dropped and why, and the median and the
largest data age. Then each pit stop: the game's estimate at the pit entry and at each change in the
pit lane, the place predicted at each point (one lap and half a lap before the pit entry, at it,
stopped, leaving the box), and the place the car came out in. Then, from Le Mans Ultimate, each
change of the game's raw track limits figures ("limits" lines: the steps, the steps a point and the
steps a penalty, and the points and the penalty the app worked out from them). Then each Ask Bernie
("bernie" lines): the press, where the answer came from (claude, calculated, or fallback when Claude
did not answer in time), its figures, what of Claude's words was dropped for not agreeing with the
plan's own figures (the headline replaced by the app's own, a sentence of the reason cut), how long the
routine calls were held while it answered ("quiet": the plan said, or 20 s up), and whether the plan was
locked or lapsed (or its box lap went by first: worked out again, or a lock that missed), and an
answer dropped because the car went into the pits or took new damage while it was worked out.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path


def read(path: Path) -> tuple[dict, dict[int, dict]]:
    """The header, and each call's events in order: {id: {"events": [...], ...}}."""
    header, calls, _ = read_all(path)
    return header, calls


def read_all(path: Path) -> tuple[dict, dict[int, dict], list[dict]]:
    """As read, and the pit stops' own lines ("event": "pit") in order."""
    header, calls, pits = {}, {}, []
    with path.open(encoding="utf-8") as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                continue                          # a half-written last line while a race is running
            if not isinstance(row, dict):
                continue
            if row.get("type") == "session":
                header = row
                continue
            if row.get("event") == "pit":
                pits.append(row)
                continue
            cid = row.get("id")
            if not isinstance(cid, int):
                continue
            calls.setdefault(cid, {"id": cid, "events": []})["events"].append(row)
    return header, {k: summarise(v) for k, v in calls.items()}, pits


def read_limits(path: Path) -> list[dict]:
    """The "limits" lines (the game's raw track limits figures as they changed), in order."""
    out = []
    with path.open(encoding="utf-8") as f:
        for raw in f:
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("event") == "limits":
                out.append(row)
    return out


def read_bernie(path: Path) -> list[dict]:
    """The "bernie" lines (Ask Bernie: the press, the answer, the lock or the lapse), in order."""
    out = []
    with path.open(encoding="utf-8") as f:
        for raw in f:
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("event") == "bernie":
                out.append(row)
    return out


def bernie_report(rows: list[dict]) -> list[str]:
    """One line per step: "lap 12  21:04:05  ask (key, Claude)", "answer from claude: box lap 13, ...",
    "locked (key)" or "lapsed: the plan in force stayed"."""
    out = []
    for row in rows:
        lap = "-" if row.get("lap") is None else str(row["lap"])
        head = f"lap {lap:>3}  {_clock(_when(row))}"
        what = row.get("what")
        if what == "ask":
            out.append(f"{head}  ask ({row.get('how') or '-'}, {'Claude' if row.get('claude') else 'own sums'})")
        elif what == "ignored":
            out.append(f"{head}  pressed while checking: ignored ({row.get('how') or '-'})")
        elif what == "answer":
            src = row.get("source") or "-"
            if src == "none":
                out.append(f"{head}  no plan: {row.get('why') or '-'}")
                continue
            bits = [f"box lap {row.get('box_lap')}", f"stop {_secs(row.get('stop_s'))}"]
            if row.get("repair_s"):
                bits.append(f"repair {_secs(row.get('repair_s'))}" + ("" if row.get("repair", True) else " (not taken)"))
            if row.get("rejoin") is not None:
                lo, hi = row.get("rejoin_lo"), row.get("rejoin_hi")
                bits.append(f"out P{row['rejoin']}" + (f" (P{lo} to P{hi})" if lo is not None and hi is not None
                                                        and hi > lo else ""))
            bits.append(f"{row.get('stops_after', 0)} more stop(s)")
            if row.get("vs_s") is not None:
                bits.append(f"{row['vs_s']:+.1f} s against the plan in force")
            why = f" ({row['why']})" if row.get("why") else ""
            out.append(f"{head}  answer from {src}{why}: " + ", ".join(bits))
        elif what == "lock":
            out.append(f"{head}  locked ({row.get('how') or '-'}), box lap {row.get('box_lap')}, {row.get('source') or '-'}")
        elif what == "lapse":
            out.append(f"{head}  not locked in time: the plan in force stayed (box lap {row.get('box_lap')} lapsed)")
        elif what == "recheck":
            out.append(f"{head}  box lap {row.get('box_lap')} went by while checking ({row.get('source') or '-'}): "
                       "worked out again")
        elif what == "changed":
            # The car went into the pits or took new damage while Claude answered (bernie.situation_changes).
            changes = ", ".join(str(c) for c in row.get("changes") or []) or "-"
            failed = f"; Claude: {row['claude_why']}" if row.get("claude_why") else ""
            out.append(f"{head}  {row.get('source') or '-'} answer dropped, the car changed ({changes}{failed}): "
                       "the app's own plan worked out again")
        elif what == "missed":
            out.append(f"{head}  lock ({row.get('how') or '-'}) missed: box lap {row.get('box_lap')} had gone by, "
                       "nothing locked")
        elif what == "switch":
            out.append(f"{head}  Ask Bernie switched {'on' if row.get('on') else 'off'}")
        elif what == "quiet":
            # The routine calls held while the plan was worked out (server.App._speak).
            out.append(f"{head}  routine calls held {_secs(row.get('held_s'))} while it answered "
                       f"({row.get('ended') or '-'})")
        elif what == "reworded":
            # Claude's words that did not agree with the plan's own figures (bernie.validate, claudewords).
            for d in row.get("dropped") or []:
                if not isinstance(d, dict):
                    continue
                part = "headline replaced by the app's" if d.get("part") == "headline" else "reason: sentence dropped"
                out.append(f"{head}  Claude's {part} ({d.get('why') or '-'}): \"{d.get('words') or ''}\"")
    return out


def limits_report(rows: list[dict]) -> list[str]:
    """One line per change: "lap 3 at 512.4 s: steps 2, a point 2, a penalty 8 -> 1 of 4"."""
    out = []
    for row in rows:
        worked = (f"{row.get('points'):g} of {row.get('limit'):g}" if row.get("known")
                  and row.get("points") is not None and row.get("limit") is not None else "not known")
        out.append(f"  lap {row.get('lap')} at {row.get('t')} s: steps {row.get('steps')}, a point "
                   f"{row.get('per_point')}, a penalty {row.get('per_penalty')} -> {worked}")
    return out


def _place(row: dict) -> str:
    p, c = row.get("place"), row.get("class_place")
    if p is None:
        return "P?"
    return f"P{p}" + (f" (P{c} in class)" if c is not None and c != p else "")


def pit_report(pits: list[dict]) -> list[str]:
    """Each stop: the game's estimates, the rejoin predicted at each point, and where it came out."""
    out = []
    for row in pits:
        lap = "-" if row.get("lap") is None else str(row["lap"])
        what, stop = row.get("what"), row.get("stop")
        head = f"lap {lap:>3}  {_clock(_when(row))}  stop {stop if stop is not None else '-'}"
        if what == "estimate":
            parts = [f"total {_secs(row.get('total_s'))}", f"refuel {_secs(row.get('refuel_s'))}",
                     f"tyres {_secs(row.get('tyres_s'))}", f"game repair {_secs(row.get('repair_s'))}",
                     f"app repair {_secs(row.get('app_repair_s'))} ({row.get('app_repair_from') or '-'})"]
            out.append(f"{head}  game estimate at +{_secs(row.get('at_s'))}: " + ", ".join(parts))
        elif what == "rejoin":
            lock = "locked" if row.get("locked") else "not locked"
            out.append(f"{head}  rejoin predicted at {row.get('at')}: {_place(row)}, out in {_secs(row.get('t_s'))}"
                       f" ({row.get('plan') or 'no plan'}, {lock}; stand {row.get('stand_from') or '-'})")
        elif what == "exit":
            out.append(f"{head}  came out {_place(row)}  (stood {_secs(row.get('still_s'))}, "
                       f"pit lane {_secs(row.get('lane_s'))})")
    return out


def _when(row: dict | None) -> datetime | None:
    try:
        return datetime.fromisoformat(row["wall"]) if row else None
    except (KeyError, TypeError, ValueError):
        return None


def summarise(call: dict) -> dict:
    ev = call["events"]
    first = lambda kind: next((e for e in ev if e.get("event") == kind), None)   # noqa: E731
    last = lambda kind: next((e for e in reversed(ev) if e.get("event") == kind), None)   # noqa: E731
    # A call the voice lost and was said again ("retry"): what became of it is what became of the retry.
    made, queued, started = first("made"), first("queued"), last("started")
    words = (last("reworded") or made or {}).get("words")
    end = next((e for e in reversed(ev) if e.get("event") in ("finished", "cut", "dropped", "error")), None)
    retry = last("retry")
    waiting_queued = queued
    if end is not None and retry is not None and ev.index(retry) > ev.index(end):
        end = None                                       # lost, and due again: it goes on
        after = ev[ev.index(retry) + 1:]
        started = next((e for e in reversed(after) if e.get("event") == "started"), None)
        waiting_queued = next((e for e in after if e.get("event") == "queued"), None)
    if end is None:
        outcome = "said, not finished" if started else "queued" if waiting_queued else "waiting"
    elif end["event"] == "finished":
        outcome = "said"
    elif end["event"] == "cut":
        outcome = f"cut ({end.get('why', '')})".replace(" ()", "")
    else:
        outcome = f"{end['event']} ({end.get('why') or end.get('error') or ''})".replace(" ()", "")
    if retry is not None:
        outcome += " after a retry"
    t_made, t_queued, t_started = _when(made), _when(queued), _when(started)
    return {**call, "made": made, "words": words, "src": (made or {}).get("src"), "tag": (made or {}).get("tag"),
            "lap": (made or ev[0]).get("lap"), "made_at": t_made, "said_at": t_started,
            "held_s": None if not (t_made and t_queued) else (t_queued - t_made).total_seconds(),
            "data_age_s": (started or {}).get("data_age_s"), "outcome": outcome,
            "said": end is not None and end["event"] == "finished" or (end is None and started is not None),
            "dropped_why": end.get("why") if end is not None and end["event"] == "dropped" else None,
            "voice": (started or {}).get("voice")}


CLOCK_W = 10                     # "21:03:04.1"
OUTCOME_W = 40                   # "dropped (traffic as the sector ended)" and the like


def _clock(t: datetime | None) -> str:
    text = t.strftime("%H:%M:%S.") + f"{t.microsecond // 100000}" if t else "-"
    return f"{text:<{CLOCK_W}}"


def _secs(x: float | None) -> str:
    return "-" if x is None else f"{x:.1f}s"


def line(c: dict) -> str:
    lap = "-" if c["lap"] is None else str(c["lap"])
    return (f"lap {lap:>3}  made {_clock(c['made_at'])}  said {_clock(c['said_at'])}  "
            f"age {_secs(c['data_age_s']):>6}  held {_secs(c['held_s']):>6}  {c['outcome']:<{OUTCOME_W}}  "
            f"{'(repeat) ' if (c['made'] or {}).get('repeat') else ''}{c['words'] or ''}")


def report(header: dict, calls: dict[int, dict], late: float | None) -> list[str]:
    out = []
    if header:
        out.append(f"{header.get('track', '?')}  {header.get('started', '')}  lap log {header.get('lap_log', '?')}")
    rows = sorted(calls.values(), key=lambda c: (c["made_at"] or datetime.min, c["id"]))
    shown = [c for c in rows if late is None or (c["data_age_s"] is not None and c["data_age_s"] > late)]
    if late is not None:
        out.append(f"Calls said with figures more than {late:g} s old: {len(shown)}")
    out += [line(c) for c in shown]
    said = [c for c in rows if c["said"]]
    ages = [c["data_age_s"] for c in rows if c["data_age_s"] is not None]
    dropped: dict[str, int] = {}
    for c in rows:
        if c["dropped_why"] is not None:
            dropped[c["dropped_why"]] = dropped.get(c["dropped_why"], 0) + 1
    out.append("")
    out.append(f"Calls: {len(rows)}. Said: {len(said)}. Dropped: {sum(dropped.values())}.")
    for why, n in sorted(dropped.items(), key=lambda kv: -kv[1]):
        out.append(f"  dropped, {why}: {n}")
    if ages:
        out.append(f"Data age when said: median {statistics.median(ages):.1f} s, largest {max(ages):.1f} s.")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read a race engineer radio log (-radio.jsonl).")
    ap.add_argument("file", type=Path)
    ap.add_argument("--late", type=float, default=2.0,
                    help="list only the calls whose figures were older than this many seconds when said (default 2.0)")
    ap.add_argument("--all", action="store_true", help="list every call")
    args = ap.parse_args(argv)
    try:
        header, calls, pits = read_all(args.file)
    except OSError as exc:
        print(f"Cannot read {args.file}: {exc.strerror or exc}")
        return 1
    for text in report(header, calls, None if args.all else args.late):
        print(text)
    if pits:
        print("")
        print("Pit stops:")
        for text in pit_report(pits):
            print(text)
    limits = read_limits(args.file)
    if limits:
        print("")
        print("Track limits (the game's raw figures, each time they changed):")
        for text in limits_report(limits):
            print(text)
    asks = read_bernie(args.file)
    if asks:
        print("")
        print("Ask Bernie:")
        for text in bernie_report(asks):
            print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
