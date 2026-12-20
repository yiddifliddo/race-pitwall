"""What the app keeps so a fault can be found after the event.

Two things, both in the log folder, both written only by the app itself:

- app.log: every line the app prints (the black window, or the start window's log), each with the
  time. The window's lines are lost when it closes; on 18 December 2026 that was the only copy of an
  error, and the fault had to be hunted for by hand. The home network's addresses, the user's own
  folder and the computer's name are left out of it, so the file can be sent as it is.
- error-data-<time>.json: beside errors.log, the game's data for the few updates up to an error the
  poll loop caught, so the fault can be run again (tools/replay_error.py). Driver and team names,
  car names and driver keys are taken out before it is written.

Nothing here may ever stop the app: every write is tried and a failure is passed over.
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from .model import CarSnap, Snapshot
from .weather import Weather

APP_LOG = "app.log"                  # in the log folder: what the app printed, with the time
APP_LOG_MAX_BYTES = 2_000_000        # a start that finds it bigger keeps the newer half
APP_LOG_RUN_BYTES = 4_000_000        # ... and one run writes no more than this
ERROR_DATA_PREFIX = "error-data-"    # error-data-20261220-213000.json
ERROR_DATA_KEEP = 5                  # the newest few; older ones are deleted
ERROR_DATA_SNAPS = 3                 # updates kept up to an error (server.App._recent)

REMOVED = "(removed)"
# A key that can hold a person's or a team's name, wherever it is in the data. Numbers and True/False
# under such a key stay (a count of drivers names nobody); text, lists and dicts go.
_PRIVATE = re.compile(r"driver|team|name|model|vehicle|steam|chat|user|nick|mail", re.I)
_KEEP = {"track_name"}               # the track is needed to run the fault again, and names nobody


# --------------------------------------------------------------------------- app.log

_ADDRESS = re.compile(r"(?<![\w.])(?!127\.0\.0\.1(?!\d))\d{1,3}(?:\.\d{1,3}){3}(?![\w.])")


def _masker(home=None, computer=None):
    """A function that takes out of a line what says where the user is: network addresses (not
    127.0.0.1), the user's own folder (a traceback names it in every path) and the computer's name."""
    home = str(Path.home()) if home is None else home
    computer = os.environ.get("COMPUTERNAME", "") if computer is None else computer
    swaps = []
    if len(home) >= 4:
        both = "|".join(re.escape(h) for h in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")})
        swaps.append((re.compile(both, re.I), "(home)"))
    if len(computer) >= 4:
        swaps.append((re.compile(r"(?<!\w)" + re.escape(computer) + r"(?!\w)", re.I), "(this PC)"))

    def mask(text: str) -> str:
        text = _ADDRESS.sub("(address)", text)
        for pattern, word in swaps:
            text = pattern.sub(word, text)
        return text
    return mask


class _Tee:
    """Stands in for sys.stdout or sys.stderr: passes each write on, and gives it to the log."""

    def __init__(self, stream, log: "ConsoleLog"):
        self._stream = stream            # None under pythonw: there is no window to print to
        self._log = log

    def write(self, text) -> int:
        try:
            if self._stream is not None:
                self._stream.write(text)
        except Exception:                # noqa: BLE001 - a closed window must not stop the app
            pass
        self._log.add(text)
        return len(text) if isinstance(text, str) else 0

    def flush(self) -> None:
        try:
            if self._stream is not None:
                self._stream.flush()
        except Exception:                # noqa: BLE001
            pass

    def isatty(self) -> bool:
        try:
            return bool(self._stream is not None and self._stream.isatty())
        except Exception:                # noqa: BLE001
            return False

    def __getattr__(self, name):         # encoding, reconfigure, fileno, buffer: the real stream's own
        stream = self.__dict__.get("_stream")
        if stream is None:
            raise AttributeError(name)
        return getattr(stream, name)


class ConsoleLog:
    """app.log in `folder`. Each write opens the file, adds to it and closes it, so the file is never
    held open (a folder can be moved or deleted while the app runs) and a crash loses nothing."""

    def __init__(self, folder, version: str = "", clock=time.strftime, mask=None):
        self.path = Path(folder) / APP_LOG
        self._clock = clock
        self._mask = mask or _masker()
        self._lock = threading.Lock()
        self._line_start = True
        self._written = 0
        self._full = False
        self._old: tuple | None = None       # (stdout, stderr) as they were, for stop()
        self._version = version

    def start(self) -> bool:
        """Trim an old file, write the header and take over stdout and stderr. False (and nothing
        changed) when the file cannot be written."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size > APP_LOG_MAX_BYTES:
                old = self.path.read_bytes()
                old = old[len(old) // 2:]
                cut = old.find(b"\n")
                self.path.write_bytes(old[cut + 1:] if cut >= 0 else b"")
            with self.path.open("a", encoding="utf-8", errors="replace") as f:
                f.write(f"\n=== {self._clock('%Y-%m-%d %H:%M:%S')}  race engineer {self._version} started\n")
        except Exception:                    # noqa: BLE001 - no log is not a reason not to start
            return False
        self._old = (sys.stdout, sys.stderr)
        sys.stdout = _Tee(sys.stdout, self)
        sys.stderr = _Tee(sys.stderr, self)
        return True

    def stop(self) -> None:
        """Give stdout and stderr back (the tests; the app itself runs until it is closed)."""
        if self._old is not None:
            if isinstance(sys.stdout, _Tee) and sys.stdout._log is self:
                sys.stdout = self._old[0]
            if isinstance(sys.stderr, _Tee) and sys.stderr._log is self:
                sys.stderr = self._old[1]
            self._old = None

    def add(self, text) -> None:
        if not isinstance(text, str) or not text:
            return
        try:
            with self._lock:
                if self._full:
                    return
                stamp = self._clock("%H:%M:%S") + " "
                out = []
                for part in self._mask(text).splitlines(keepends=True):
                    if self._line_start:
                        out.append(stamp)
                    out.append(part)
                    self._line_start = part.endswith("\n")
                chunk = "".join(out)
                self._written += len(chunk)
                if self._written > APP_LOG_RUN_BYTES:
                    self._full = True
                    chunk = ("" if self._line_start else "\n") + stamp + "(app.log is full for this run)\n"
                with self.path.open("a", encoding="utf-8", errors="replace") as f:
                    f.write(chunk)
        except Exception:                    # noqa: BLE001 - never stop the app over its own log
            pass


def start_console(folder, version: str = "") -> ConsoleLog | None:
    """Start app.log in the log folder; None with no folder or when it cannot be written."""
    if not folder:
        return None
    log = ConsoleLog(folder, version)
    return log if log.start() else None


# --------------------------------------------------------------------------- the data behind an error

def _plain(value):
    """A value as JSON can hold it: dataclasses and tuples opened up, anything else as its text."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v) for v in value]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else None
    return str(value)


def _strings(value, into: set) -> None:
    if isinstance(value, str):
        into.add(value)
    elif isinstance(value, dict):
        for v in value.values():
            _strings(v, into)
    elif isinstance(value, list):
        for v in value:
            _strings(v, into)


def _clean(value, names: set):
    """`value` with everything under a private key taken out; the text taken out is added to `names`."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if _PRIVATE.search(k) and k not in _KEEP and v is not None and not isinstance(v, (bool, int, float)):
                _strings(v, names)
                out[k] = REMOVED
            else:
                out[k] = _clean(v, names)
        return out
    if isinstance(value, list):
        return [_clean(v, names) for v in value]
    return value


def _swap(value, pattern):
    """Every name in `pattern` taken out of the text in `value`, and a key that is a name replaced."""
    if isinstance(value, str):
        return pattern.sub("(name)", value)
    if isinstance(value, dict):
        return {("(name)" if pattern.fullmatch(k) else k): _swap(v, pattern) for k, v in value.items()}
    if isinstance(value, list):
        return [_swap(v, pattern) for v in value]
    return value


def scrub(snaps) -> list[dict]:
    """The snapshots as plain data with no person, team or car named: each car's driver becomes
    "Driver <car id>", everything under a key that can hold a name is taken out, and any of that text
    found anywhere else in the data (a name inside a message, or used as a key) is taken out too."""
    names: set = set()
    plain = []
    for snap in snaps:
        d = _plain(snap)
        if not isinstance(d, dict):
            continue
        cars = [c for c in d.pop("cars", None) or [] if isinstance(c, dict)]
        for car in cars:
            _strings(car.pop("driver", None), names)
        d = _clean(d, names)
        d["cars"] = [_clean(c, names) for c in cars]
        plain.append(d)
    words = sorted({n.strip() for n in names if len(n.strip()) >= 3}, key=len, reverse=True)
    if words:
        # Whole words only, so a driver called "Med" does not spoil "Medium".
        pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(w) for w in words) + r")(?!\w)")
        plain = _swap(plain, pattern)
    for d in plain:
        for car in d["cars"]:
            car["driver"] = f"Driver {car.get('id')}"
    return plain


def save_error_data(folder, snaps, error: str, version: str = "", clock=time.strftime) -> str | None:
    """Write the last few snapshots up to an error, names removed, to error-data-<time>.json in the
    log folder and return the file's name; None when there is nothing to write or it cannot be
    written. The newest ERROR_DATA_KEEP files stay."""
    try:
        data = scrub([s for s in snaps if s is not None]) if folder else []
        if not data:
            return None
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = clock("%Y%m%d-%H%M%S")
        path = folder / f"{ERROR_DATA_PREFIX}{stamp}.json"
        n = 1
        while path.exists():
            n += 1
            path = folder / f"{ERROR_DATA_PREFIX}{stamp}-{n}.json"
        body = {"type": "error-data", "version": version, "saved": clock("%Y-%m-%d %H:%M:%S"),
                "error": str(error)[:500],
                "note": "The game's data for the last updates up to the error. Driver, team and car names removed.",
                "snapshots": data}
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        old = sorted(folder.glob(ERROR_DATA_PREFIX + "*.json"), key=lambda p: p.stat().st_mtime)
        for p in old[:-ERROR_DATA_KEEP]:
            if p != path:
                p.unlink(missing_ok=True)
        return path.name
    except Exception:                        # noqa: BLE001 - keeping the data must never stop the loop
        return None


def _make(cls, data: dict):
    known = {f.name for f in dataclasses.fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in known})


def load_error_data(path) -> tuple[dict, list[Snapshot]]:
    """An error-data file back as (its header, the snapshots), for running the fault again."""
    body = json.loads(Path(path).read_text(encoding="utf-8"))
    snaps = []
    for d in body.get("snapshots") or []:
        d = dict(d)
        cars = []
        for c in d.get("cars") or []:
            c = dict(c)
            for key in ("last_sectors", "cur_sectors"):
                if isinstance(c.get(key), list):
                    c[key] = tuple(c[key])
            cars.append(_make(CarSnap, c))
        d["cars"] = cars
        if isinstance(d.get("weather"), dict):
            d["weather"] = _make(Weather, d["weather"])
        snaps.append(_make(Snapshot, d))
    return {k: v for k, v in body.items() if k != "snapshots"}, snaps
