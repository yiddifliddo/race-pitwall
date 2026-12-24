"""What the Claude link's calls cost: every Claude API call counted, its tokens priced, and a small
running record kept in the logs folder (logs\\api-costs.json) for the start window's "API Costs".

Each answer from Anthropic carries its `usage`: the input and output tokens, and the tokens read
from or written to the prompt cache. With the server-side refusal fallback a call can run on two
models; `usage.iterations` then has each attempt (the top-level `usage` is only the last one), and
each attempt is priced at its own model's rates. A declined attempt is billed as any other, except
one declined before any output in a category Anthropic does not bill (NOT_BILLED): counted, at $0.
A call that fails before an answer comes back (no key, rate limited, unreachable, timed out) has no
usage and is not counted.

The record holds numbers only: no key, no prompt or answer text, no driver, car or track names.
Per session (one run of the race engineer, or one opening of the start window's Race Day Brief) the
calls, the tokens and the cost; and the total since the record was started. The cost is worked out at the
list prices below, so it is an estimate: Anthropic's own bill is the real figure.

It is shown only in the start window (launcher.py), beside the Claude key. Never on Main, the Pit
page or any page the app serves, never in /api/state or /api/health, and never spoken. There is no
cap or limit on calls: this only counts them.

Standard library only. Nothing here ever raises into a call: a broken record starts again; one that
is there but cannot be read or written just now is left as it is, and the call kept in memory and
written with the next call.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

FILE_NAME = "api-costs.json"
VERSION = 1
KEEP_SESSIONS = 100          # the sessions kept in the file (the total counts every one)
MILLION = 1_000_000

# US dollars per million tokens: (input, output, cache read, 5-minute cache write). These are
# Anthropic's list prices for the Claude API at the time this was built (December 2026); they
# are not fetched, so a later price change shows only when this table is updated. A 1-hour
# cache write is twice the input price. claude-opus-5-5 is the model the app asks (strategist.MODEL);
# the others are the models the refusal fallback ("default") can run, and the rest of the current line.
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 0.20, 10.00),
    "claude-mythos-5-2": (8.00, 40.00, 0.20, 10.00),
    "claude-fable-5-1": (10.00, 50.00, 0.25, 12.50),
    "claude-mythos-5-1": (10.00, 50.00, 0.25, 12.50),
    "claude-fable-5": (10.00, 50.00, 1.00, 12.50),
    "claude-mythos-5": (10.00, 50.00, 1.00, 12.50),
    "claude-opus-5-6": (4.00, 20.00, 0.20, 5.00),
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-opus-5": (5.00, 25.00, 0.50, 6.25),
    "claude-opus-4-8": (5.00, 25.00, 0.50, 6.25),
    "claude-opus-4-7": (5.00, 25.00, 0.50, 6.25),
    "claude-opus-4-6": (5.00, 25.00, 0.50, 6.25),
    "claude-sonnet-5-6": (2.00, 10.00, 0.10, 2.50),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-sonnet-5": (2.00, 10.00, 0.20, 2.50),
    "claude-sonnet-4-6": (3.00, 15.00, 0.30, 3.75),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-haiku-4-5": (1.00, 5.00, 0.10, 1.25),
}
# Claude Haiku 5.5 has a second rate card for prompts over 100K tokens: five times the first.
LONG_PROMPT = {"claude-haiku-5-5": (100_000, 5.0)}
# A refusal before any output is not billed in these categories (None: the refusal named none), at
# Anthropic's refusal pricing when this was built; in every other category, and partway through the
# output, it is billed as any other answer. A category the answer does not give is taken as billed.
NOT_BILLED = (None, "cyber", "cryptanalysis", "general_harms")
_UNKNOWN = object()
# The token counts kept, in the record's own names.
TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def model_key(name) -> str | None:
    """The price table's name for a model as an answer gives it: a platform prefix ("anthropic.")
    and a date snapshot ("-20261101") taken off. None when it is not a model name at all."""
    if not isinstance(name, str) or not name.strip():
        return None
    m = name.strip().lower()
    m = re.sub(r"^(?:global\.|us\.|eu\.)?anthropic\.", "", m)
    m = re.sub(r"(?:-\d{8}|@\d{8})$", "", m)
    m = re.sub(r"-v\d+(?::\d+)?$", "", m)
    return m


def _count(obj, name: str) -> int:
    value = obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else 0


def _get(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _category(holder):
    """The refusal category a stop_details or a fallback block's trigger names: None when it names
    none, _UNKNOWN when the answer does not say."""
    if holder is None:
        return _UNKNOWN
    value = _get(holder, "category", _UNKNOWN)
    return value if value is None or isinstance(value, str) else _UNKNOWN


def _billed(attempt: dict, declined: bool, category) -> bool:
    """Whether Anthropic bills an attempt: a refusal before any output in a NOT_BILLED category is not."""
    if not declined or attempt["output"]:
        return True
    return category is _UNKNOWN or category not in NOT_BILLED


def _attempt(usage, model) -> dict:
    """One attempt's tokens: {"model", "input", "output", "cache_read", "write_5m", "write_1h", "billed"}."""
    write = _count(usage, "cache_creation_input_tokens")
    split = usage.get("cache_creation") if isinstance(usage, dict) else getattr(usage, "cache_creation", None)
    write_1h = _count(split, "ephemeral_1h_input_tokens") if split is not None else 0
    write_1h = min(write_1h, write)
    return {"model": model_key(model), "input": _count(usage, "input_tokens"),
            "output": _count(usage, "output_tokens"), "cache_read": _count(usage, "cache_read_input_tokens"),
            "write_5m": write - write_1h, "write_1h": write_1h, "billed": True}


def usage_of(response, asked_model: str | None = None) -> list[dict] | None:
    """The tokens of one answer, one entry per attempt (the refusal fallback can make two). None
    when the answer has no usage at all. `asked_model`: the model the request named, for an attempt
    that does not say which model ran it."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    served = getattr(response, "model", None) or asked_model
    steps = usage.get("iterations") if isinstance(usage, dict) else getattr(usage, "iterations", None)
    steps = list(steps) if isinstance(steps, (list, tuple)) else []
    # Each model that declined and was handed over has a fallback block, in order, naming the category;
    # the answer's own stop_details names the last one's when the whole chain declined.
    content = getattr(response, "content", None)
    handovers = [_category(_get(b, "trigger")) for b in (content if isinstance(content, (list, tuple)) else [])
                 if _get(b, "type") == "fallback"]
    refused = getattr(response, "stop_reason", None) == "refusal"
    last_category = _category(getattr(response, "stop_details", None)) if refused else _UNKNOWN
    out = []
    for i, step in enumerate(steps):
        kind = _get(step, "type")
        model = _get(step, "model")
        if not isinstance(model, str):
            # Without its own model name: a fallback attempt ran on the model that answered,
            # the first attempt on the model asked for.
            model = served if kind == "fallback_message" else (asked_model or served)
        a = _attempt(step, model)
        if i + 1 < len(steps):
            # Every attempt but the last declined and was handed over (the app's calls run no tools),
            # the i-th fallback block naming its category.
            a["billed"] = _billed(a, True, handovers[i] if i < len(handovers) else _UNKNOWN)
        else:
            a["billed"] = _billed(a, refused, last_category)
        out.append(a)
    if not any(a["input"] or a["output"] or a["cache_read"] or a["write_5m"] or a["write_1h"] for a in out):
        a = _attempt(usage, served)
        a["billed"] = _billed(a, refused, last_category)
        out = [a]
    return out


def cost_of(attempts: list[dict]) -> tuple[float, bool]:
    """(US dollars, every attempt priced). An attempt on a model the table does not have costs
    nothing here, and the call is marked as not fully priced; one Anthropic does not bill (a refusal
    before any output in a NOT_BILLED category) costs nothing."""
    usd, priced = 0.0, True
    for a in attempts:
        if not a.get("billed", True):
            continue
        rates = PRICES.get(a["model"] or "")
        if rates is None:
            if a["input"] or a["output"] or a["cache_read"] or a["write_5m"] or a["write_1h"]:
                priced = False
            continue
        inp, out, read, write = rates
        limit, times = LONG_PROMPT.get(a["model"], (None, 1.0))
        if limit is not None and a["input"] + a["cache_read"] + a["write_5m"] + a["write_1h"] > limit:
            inp, out, read, write = inp * times, out * times, read * times, write * times
        usd += (a["input"] * inp + a["output"] * out + a["cache_read"] * read
                + a["write_5m"] * write + a["write_1h"] * inp * 2.0) / MILLION
    return usd, priced


def empty(today: str) -> dict:
    return {"version": VERSION, "since": today, "total": {"calls": 0, "usd": 0.0, "unpriced": 0},
            "sessions": []}


def read(path, *, strict: bool = False) -> dict | None:
    """The record as kept, or None when there is none yet (or it cannot be read). `strict`: a record
    that is there but cannot be read just now (held open by another program, say) raises OSError
    rather than reading as none, so a writer never starts the total again over it."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError:
        if strict:
            raise
        return None
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("total"), dict):
        return None
    if not isinstance(data.get("sessions"), list):
        data["sessions"] = []
    return data


def _write(path: Path, data: dict) -> None:
    """Written whole to a file beside it, then put in its place, so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    for tries in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:              # Windows: the start window reading it at that moment
            if tries == 4:
                raise
            time.sleep(0.05)


# One writer at a time: a lock per record in this process, and a lock file beside it for the other
# process (the race engineer and the start window's Race Day Brief can both be counting). A lock file
# left by a program that stopped is taken over after LOCK_STALE_S; after LOCK_WAIT_S the call is
# written all the same, as counting must never hold a call up for long.
LOCK_WAIT_S = 2.0
LOCK_STALE_S = 10.0
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _process_lock(path: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(str(path.resolve()), threading.Lock())


class _FileLock:
    def __init__(self, path: Path):
        self.path = path.with_name(path.name + ".lock")
        self.held = False

    def __enter__(self):
        deadline = time.monotonic() + LOCK_WAIT_S
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                self.held = True
                return self
            except FileExistsError:
                try:
                    stale = time.time() - self.path.stat().st_mtime > LOCK_STALE_S
                    if stale:
                        self.path.unlink()
                except OSError:
                    stale = False                # gone meanwhile, or not ours to remove
                if stale:
                    continue
            except OSError:
                return self                      # cannot make one at all: write unlocked
            if time.monotonic() >= deadline:
                return self
            time.sleep(0.02)

    def __exit__(self, *exc):
        if self.held:
            try:
                self.path.unlink()
            except OSError:
                pass
        return False


class Book:
    """One session's calls, kept in the record at `path`. record() after each answer."""

    def __init__(self, path, *, clock=time.time):
        self.path = Path(path)
        self.clock = clock
        self.started = self._stamp()
        self.session = {"id": uuid.uuid4().hex[:12], "started": self.started, "last": self.started,
                        "calls": 0, "usd": 0.0, "unpriced": 0, **{k: 0 for k in TOKENS}}
        self._unsaved = {"calls": 0, "usd": 0.0, "unpriced": 0}   # not yet in the file's total
        self._lock = threading.Lock()

    def _stamp(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.clock()))

    def record(self, response, asked_model: str | None = None) -> dict | None:
        """Count one answer from Anthropic: its tokens, its cost, this session and the total. Returns
        the call's {"usd", "priced", tokens...}, or None for an answer with no usage. Never raises."""
        try:
            attempts = usage_of(response, asked_model)
            if attempts is None:
                return None
            usd, priced = cost_of(attempts)
            call = {"usd": usd, "priced": priced,
                    "input_tokens": sum(a["input"] for a in attempts),
                    "output_tokens": sum(a["output"] for a in attempts),
                    "cache_read_tokens": sum(a["cache_read"] for a in attempts),
                    "cache_write_tokens": sum(a["write_5m"] + a["write_1h"] for a in attempts)}
            with self._lock:
                s = self.session
                s["calls"] += 1
                s["usd"] += usd
                s["unpriced"] += 0 if priced else 1
                s["last"] = self._stamp()
                for k in TOKENS:
                    s[k] += call[k]
                self._unsaved["calls"] += 1
                self._unsaved["usd"] += usd
                self._unsaved["unpriced"] += 0 if priced else 1
                self._save()
            return call
        except Exception:                        # noqa: BLE001 - counting never breaks a call
            return None

    def _save(self) -> None:
        with _process_lock(self.path), _FileLock(self.path):
            self._save_locked()

    def _save_locked(self) -> None:
        try:
            data = read(self.path, strict=True) or empty(self.started[:10])
        except OSError:
            return                               # there but unreadable now: kept for the next call
        total = data["total"]
        for k in ("calls", "usd", "unpriced"):
            total[k] = (total.get(k) or 0) + self._unsaved[k]
        sessions = [x for x in data["sessions"] if isinstance(x, dict) and x.get("id") != self.session["id"]]
        sessions.append({**self.session, "usd": round(self.session["usd"], 6)})
        data["sessions"] = sessions[-KEEP_SESSIONS:]
        total["usd"] = round(total["usd"], 6)
        try:
            _write(self.path, data)
        except OSError:
            return                               # kept in _unsaved: written with the next call
        self._unsaved = {"calls": 0, "usd": 0.0, "unpriced": 0}


def money(usd: float) -> str:
    """$0.41, $12.30; "under $0.01" for a cost that rounds to nothing but is not nothing."""
    if 0 < usd < 0.005:
        return "under $0.01"
    return f"${usd:,.2f}"


def _calls(n: int) -> str:
    return f"{n} call" if n == 1 else f"{n} calls"


def _day(stamp: str, year: bool) -> str:
    try:
        t = time.strptime(stamp[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return str(stamp)
    return f"{t.tm_mday} {time.strftime('%b', t)}" + (f" {t.tm_year}" if year else "")


def words(data: dict | None) -> tuple[str, str]:
    """The start window's words beside "API Costs": (the last session, the total so far). The last
    session is the one with the latest call; the total counts every call since the record began."""
    if not data or not (data.get("total") or {}).get("calls"):
        return ("No Claude calls counted yet", "")
    sessions = [x for x in data.get("sessions") or [] if isinstance(x, dict) and x.get("calls")]
    total = data["total"]
    if sessions:
        last = max(sessions, key=lambda x: str(x.get("last") or x.get("started") or ""))
        line1 = f"Last session: {_calls(int(last['calls']))}, {money(float(last.get('usd') or 0))}"
    else:
        line1 = "Last session: not kept"
    line2 = (f"Total since {_day(str(data.get('since') or ''), True)}: {_calls(int(total['calls']))}, "
             f"{money(float(total.get('usd') or 0))}")
    if total.get("unpriced"):
        line2 += f" ({_calls(int(total['unpriced']))} not priced)"
    return (line1, line2)
