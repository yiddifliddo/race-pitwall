"""Updates for the packaged race engineer (RaceEngineer.exe). docs/AUTO-UPDATE-PLAN.md is the design.

It checks GitHub for a new version, fetches it while no game runs, checks every file, puts it in
the next time the race engineer starts with no game running, and puts the old version back if the
new one does not start. Standard library only. Every path is under the `home` folder passed in (the
folder RaceEngineer.exe is in), so the tests run in temporary folders.

Entry points
    at_start(argv, home, version, frozen=...) -> StartPlan
        Top of run_packaged(): finishes or undoes a swap that was cut short, hands a ready update to
        update\\new\\RaceEngineer.exe --apply-update, or cleans up after a good start.
    apply_main(argv, exe=..., version=...) -> int
        RaceEngineer.exe --apply-update [--go-back | --recover] --home H [--wait-pid N] -- <args>
    mark_started(home, version) -> bool
        The app calls it once the port is bound, App.start() has run and one poll pass is done.
    Updater(home, version, frozen=...)
        The background thread, status() for /api/update and the actions behind its buttons.
    game_running(live=None) -> bool
        The game gate.
    test_fail_start(version, env) -> bool
        RACE_ENGINEER_TEST_FAIL_START, honoured only in "-test" builds.

What is trusted
    There is no signing key. Every address is built from the fixed repo and a strictly checked
    version, never taken from latest.json. HTTPS only (Windows' certificate store), redirects only to
    https github.com or *.githubusercontent.com, checked on every hop. latest.json gives the size
    and SHA-256 of each zip; files.txt (inside the zip) gives the size and SHA-256 of every file.
    RACE_ENGINEER_UPDATE_URL is used only when it points at this PC (127.0.0.1, ::1 or localhost).

Folder layout (all under home)
    files.txt                 the program files, one line each: "<sha256> <size> <path with />"
                              after a header line "# Race engineer X.Y.Z program files: ..."
    settings.json, logs\\, tracks\\, anything not on files.txt     data: never moved or deleted
    update\\state.json         last check, latest manifest, skipped, failed, cards
    update\\download\\          the zips, *.part while downloading
    update\\new\\               the checked, unpacked new version
    update\\pending.json       written last, once update\\new has passed its self-test
    update\\journal.json       each step of a swap, for crash recovery
    update\\journal.bad        a journal that could not be read, put aside (kept to look at)
    update\\previous\\          the version before (for Go back), plus a copy of settings.json
    update\\previous.old\\      Go back's copy, set aside during a swap: put back if the swap is undone
    update\\started.json       written by the new version once it is up (trial start)
    A from-source run writes none of this: its check state is kept in memory.

Release assets (tag vX.Y.Z)
    latest.json                    see parse_manifest()
    RaceEngineer-X.Y.Z-app.zip     everything except voice\\ (files.txt at the top)
    RaceEngineer-voice-<id8>.zip   voice\\ only; <id8> = the first 8 of voice\\voice-id.txt
    A zip's entries may all sit under one "RaceEngineer/" folder; it is taken off.
"""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

REPO = "https://github.com/yiddifliddo/race-pitwall"
MANIFEST_NAME = "latest.json"
LATEST_URL = f"{REPO}/releases/latest/download/{MANIFEST_NAME}"
ISSUES_URL = f"{REPO}/issues/new"

URL_ENV = "RACE_ENGINEER_UPDATE_URL"              # loopback only: a local fake release
TRIAL_ENV = "RACE_ENGINEER_TRIAL"                 # set on the trial start of a new version
HELD_ENV = "RACE_ENGINEER_UPDATE_HELD"            # set by the apply program on the old version it starts
                                                  # again: that one start never hands over (no loop)
FAIL_START_ENV = "RACE_ENGINEER_TEST_FAIL_START"  # "-test" builds only: fail at start
NO_CHECK_ENV = "RACE_ENGINEER_NO_UPDATE_CHECK"    # "1": updates off for this run (as --no-update-check)
WINDOW_ENV = "RACE_ENGINEER_START_WINDOW"         # "1": started by the start window, whose own Updater
                                                  # fetches and installs (this one only checks and tells)

APPLY_FLAG = "--apply-update"
SELF_TEST_FLAG = "--self-test"
NO_CHECK_FLAG = "--no-update-check"
EXE = "RaceEngineer.exe"
FILES = "files.txt"
UPDATE = "update"
VOICE = "voice"
VOICE_ID = "voice/voice-id.txt"
ZIP_PREFIX = "RaceEngineer/"
KEEP = "previous.old"                             # update\previous set aside during a swap
EXIT_PORT_BUSY = 3                                # server.py: the port is taken (not a failed update)

MODES = ("auto", "tell", "off")
DEFAULT_MODE = "auto"

MANIFEST_CAP = 64 * 1024
FILES_CAP = 4 * 1024 * 1024
MANIFEST_TIMEOUT = 5
READ_TIMEOUT = 15
CHUNK = 256 * 1024
RATE = 4 * 1024 * 1024                            # bytes a second, about
CHECK_EVERY = 24 * 3600
BACK_OFF = (3600, 6 * 3600, 24 * 3600)
SELF_TEST_HOLD = 24 * 3600                        # after a failed self-test, wait before trying again
FETCH_SHORT = 300                                 # a download cut off: 5 min, then 20, 80 ... up to a day
TRIAL_WAIT = 90
SELF_TEST_WAIT = 120
WAIT_OLD = 30                                     # for the old copy to close before a swap
LOCK_TRIES = 10
LOCK_DELAY = 1.0
MAX_PATH = 240
UNPACK_CAP = 1024 ** 3
ZIP_CAP = 512 * 1024 ** 2
MAX_TRIES = 3                                     # swaps cut short before a version counts as failed
TRIAL_ATTEMPTS = 2
MAX_REDIRECTS = 5
LOOPBACK = ("127.0.0.1", "::1", "localhost")
GITHUB_HOSTS = ("github.com", "objects.githubusercontent.com")
GITHUB_SUFFIX = ".githubusercontent.com"

# What the driver reads. Plain, short, British.
CARD_TEXT = ("Updates are on: new versions download while the game is closed and go in next time you "
             "start the race engineer.")
CARD_CHOICES = {"keep": "auto", "tell": "tell", "off": "off"}   # [Keep that] [Just tell me] [Never check]
LOCKED = "A file is still in use: close every race engineer window and start again."
AV_BLOCKED = "Windows Security blocked the new version. You are still on {old}."
DAMAGED = "Download damaged, try again."
STOPPED = "The download stopped part way. It carries on next time."
NOT_FOUND = "The new version's files could not be found on GitHub. It tries again later."
PROGRAM_FILES = ("The race engineer is in Program Files, where it cannot change its own files. Move the race "
                 "engineer folder to Documents to get updates.")
ONEDRIVE = ("The race engineer folder is in OneDrive. Move it to a folder OneDrive does not sync, such as "
            "C:\\RaceEngineer, to get updates.")
NOT_WRITABLE = ("The race engineer cannot write to its own folder. Move the race engineer folder to Documents "
                "to get updates.")
TOO_LONG = ("The race engineer folder's path is too long for updates. Move it to a shorter path, such as "
            "C:\\RaceEngineer.")
NO_SPACE = "Not enough free disk space for the update: it needs about {mb} MB."
IN_THE_WAY = "{name} in the race engineer folder has the same name as a file in {v}. Move it, then try again."
ROLLED_BACK = "{v} did not start on this PC, so you are back on {old}. Nothing was lost. It will not try {v} again."
WENT_BACK = "You are back on {v}."
UPDATED = "Updated to {v}."
BUSY = ("The race engineer's port is in use by another program, so {v} could not be tried. It goes in next "
        "time you start the race engineer.")
CUT_SHORT = "An update was cut short. The race engineer put {v} back."
READY_LINE = ("Race engineer {v} is ready. It goes in the next time you start the race engineer, or press "
              "Install and restart now on the Setup page (/setup).")
OUT_TELL = "Race engineer {v} is out. Press Download on the Setup page (/setup) to fetch it."
OUT_SOURCE = ("Race engineer {v} is out. Stop the race engineer, then git pull, or download the new source zip. "
              "Your settings.json and logs stay in this folder.")
MANUAL = "{v} is out. Download it from the release page: this one cannot be fetched for you."
INSTALLING = "Installing {v}: this window closes and the race engineer opens again in a few seconds."
GOING_BACK = "Going back to {v}: this window closes and the race engineer opens again in a few seconds."
FIXING = ("An update was cut short. Putting it right: this window closes and the race engineer opens again "
          "in a few seconds.")
FIX_LATER = ("An update was cut short. A game is running, so it is put right the next time you start the race "
             "engineer with no game running.")
REPAIR_BY_HAND = ("An update was cut short and the copy that puts it right is missing, so it cannot be put right "
                  "while the race engineer runs. Download the race engineer again from the release page, unzip "
                  "it to a new folder and copy settings.json, logs and tracks across.")
JOURNAL_SET_ASIDE = ("An update was cut short and its record could not be read, so it was put aside "
                     "(update\\journal.bad). The race engineer starts as it is.")
JOURNAL_BAD = ("An update was cut short, its record could not be read and the race engineer's program is missing. "
               "Download the race engineer again from the release page, unzip it to a new folder and copy "
               "settings.json, logs and tracks across.")
HELD = "The update did not go in this time."
GAME_LATER = "A game is running, so {v} goes in next time you start the race engineer."
CLOSE_GAME = "Close the game first: updates never go in while a game is running."
BY_WINDOW = "The start window fetches and installs updates: use its Updates row."
# /api/update's line for the race engineer the start window started (by_window): no buttons of its own.
BY_WINDOW_OUT = "{v} is out. The start window fetches it: use its Updates row."
BY_WINDOW_READY = ("{v} is ready: it goes in the next time the start window opens, or press Install and restart "
                   "now in its Updates row.")
COPY_FOLDER = ("This is the updater's own copy of the race engineer. Start RaceEngineer.exe in the main "
               "race engineer folder instead.")


class UpdateError(Exception):
    """Something the driver can be told in one line."""


class ManifestError(UpdateError):
    pass


class Paused(UpdateError):
    """A game started: stop now, carry on later."""


class Locked(UpdateError):
    """A program file stayed in use."""


class NotUsable(UpdateError):
    """update\\new is damaged or a file is missing (antivirus, a power cut): it is thrown away and
    fetched again, never tried again as it is."""


# -- versions -----------------------------------------------------------------------------------------

_VERSION = re.compile(r"([0-9]{1,4})\.([0-9]{1,4})\.([0-9]{1,4})(?:-(test|rc)([0-9]{1,4}))?")
_REAL_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")
_STAGE = {"test": 0, "rc": 1, None: 2}


def parse_version(text) -> tuple[int, int, int, int, int]:
    """"0.7.1" -> (0, 7, 1, 2, 0). A test build sorts before a release candidate, and both before the
    release: 0.7.0-test2 < 0.7.0-rc1 < 0.7.0. ValueError if it is not a version."""
    m = _VERSION.fullmatch(text) if isinstance(text, str) else None
    if not m:
        raise ValueError(f"not a version: {text!r}")
    return int(m[1]), int(m[2]), int(m[3]), _STAGE[m[4]], int(m[5] or 0)


def valid_version(text, *, test: bool = False) -> bool:
    """X.Y.Z for a real release. With test (the loopback fake release only), -testN and -rcN too."""
    if not isinstance(text, str):
        return False
    return bool((_VERSION if test else _REAL_VERSION).fullmatch(text))


def is_newer(a, b) -> bool:
    """True if version a is newer than version b; False if either is not a version."""
    try:
        return parse_version(a) > parse_version(b)
    except ValueError:
        return False


def test_fail_start(version: str, env=None) -> bool:
    """RACE_ENGINEER_TEST_FAIL_START=1 makes a "-test" build fail at start (to try the rollback).
    Any other build ignores it."""
    env = os.environ if env is None else env
    return "-test" in str(version) and env.get(FAIL_START_ENV) == "1"


# -- where updates come from -------------------------------------------------------------------------

def _clean_url(url) -> bool:
    return isinstance(url, str) and 0 < len(url) < 2048 and all(32 < ord(c) < 127 for c in url) and "\\" not in url


def loopback_url(url) -> bool:
    """http(s) to 127.0.0.1, ::1 or localhost, with no user name."""
    if not _clean_url(url):
        return False
    try:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        p.port
    except ValueError:
        return False
    return p.scheme in ("http", "https") and host in LOOPBACK and p.username is None and p.password is None


def url_allowed(url, test: bool = False) -> bool:
    """May the updater fetch this address (the first one, or a redirect)? Normally https to github.com
    or *.githubusercontent.com only, on the standard port. With the loopback override, this PC only."""
    if not _clean_url(url):
        return False
    if test:
        return loopback_url(url)
    try:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        port = p.port
    except ValueError:
        return False
    if p.scheme != "https" or port not in (None, 443) or p.username is not None or p.password is not None:
        return False
    return host in GITHUB_HOSTS or (host.endswith(GITHUB_SUFFIX) and len(host) > len(GITHUB_SUFFIX))


@dataclass(frozen=True)
class Source:
    """Where latest.json and the zips come from. Zip addresses are built from the repo and the
    version, never read from latest.json. `test`: the loopback override, zips beside its latest.json."""
    manifest_url: str = LATEST_URL
    test: bool = False
    note: str = ""                                  # why an override was ignored

    @property
    def key(self) -> str:
        """Recorded with latest.json in state.json and in pending.json: work staged from a local fake
        release is never used once the override is gone (or points elsewhere), and the other way round."""
        return self.manifest_url if self.test else "github"

    def asset_url(self, version: str, name: str) -> str:
        if not valid_version(version, test=self.test) or not _ASSET_NAME.fullmatch(name):
            raise UpdateError("Not a release file name.")
        if self.test:
            return urljoin(self.manifest_url, quote(name))
        return f"{REPO}/releases/download/v{version}/{name}"

    def notes_url(self, version: str) -> str | None:
        if not valid_version(version, test=True):
            return None
        return f"{REPO}/releases/tag/v{version}"


def update_source(env=None) -> Source:
    """GitHub, unless RACE_ENGINEER_UPDATE_URL points at this PC (a local fake release for testing)."""
    env = os.environ if env is None else env
    raw = (env.get(URL_ENV) or "").strip()
    if not raw:
        return Source()
    if loopback_url(raw):
        return Source(raw, True)
    return Source(note=f"{URL_ENV} is not used: only 127.0.0.1, ::1 or localhost are allowed.")


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an allowed address (see url_allowed), checked on every hop."""
    max_redirections = MAX_REDIRECTS

    def __init__(self, test: bool):
        super().__init__()
        self.test = test

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not url_allowed(newurl, self.test):
            with contextlib.suppress(Exception):
                fp.close()
            raise UpdateError("The download was sent to an address that is not allowed, so it was stopped.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def make_opener(test: bool = False) -> urllib.request.OpenerDirector:
    """HTTP(S) only (no file:, ftp: or data:), Windows' certificate store, allow-listed redirects.
    The loopback override never goes through a proxy."""
    op = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler({} if test else None), urllib.request.UnknownHandler(),
                    urllib.request.HTTPHandler(), urllib.request.HTTPDefaultErrorHandler(), _Redirects(test),
                    urllib.request.HTTPErrorProcessor(),
                    urllib.request.HTTPSHandler(context=ssl.create_default_context())):
        op.add_handler(handler)
    return op


def _open(opener, url: str, test: bool, *, timeout: float, headers: dict | None = None, agent: str = ""):
    if not url_allowed(url, test):
        raise UpdateError("That address is not allowed for updates.")
    req = urllib.request.Request(url, headers={"User-Agent": f"RaceEngineer-updater/{agent or '0'}",
                                               **(headers or {})})
    resp = opener.open(req, timeout=timeout)
    if not url_allowed(resp.geturl(), test):
        resp.close()
        raise UpdateError("The download was sent to an address that is not allowed, so it was stopped.")
    return resp


def fetch_manifest(source: Source, opener=None, agent: str = "") -> bytes:
    """latest.json's bytes: at most 64 KB, 5 s to answer."""
    opener = opener or make_opener(source.test)
    with _open(opener, source.manifest_url, source.test, timeout=MANIFEST_TIMEOUT, agent=agent) as resp:
        raw = resp.read(MANIFEST_CAP + 1)
    if len(raw) > MANIFEST_CAP:
        raise ManifestError("latest.json is too big.")
    return raw


# -- latest.json ---------------------------------------------------------------------------------------

_SHA = re.compile(r"[0-9a-f]{64}")
_VOICE_ID_RE = re.compile(r"[0-9a-f]{16,64}")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ASSET_NAME = re.compile(r"RaceEngineer-[0-9A-Za-z.\-]{1,60}\.zip")


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    sha256: str
    id: str = ""                                  # the voice zip only: voice\voice-id.txt


@dataclass(frozen=True)
class Manifest:
    version: str
    date: str
    notes: tuple[str, ...]
    blocked: tuple[str, ...]
    manual_only: bool
    app: Asset
    voice: Asset | None
    raw: dict = field(compare=False, repr=False)


def _int(value, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _asset(data, name: str, what: str, *, voice: bool = False) -> Asset:
    if not isinstance(data, dict):
        raise ManifestError(f"latest.json has no {what}.")
    if data.get("name") != name:
        raise ManifestError(f"latest.json names the {what} wrongly.")
    if not _int(data.get("size"), 1, ZIP_CAP):
        raise ManifestError(f"latest.json gives a wrong size for the {what}.")
    if not isinstance(data.get("sha256"), str) or not _SHA.fullmatch(data["sha256"]):
        raise ManifestError(f"latest.json gives a wrong SHA-256 for the {what}.")
    return Asset(name, data["size"], data["sha256"], data.get("id", "") if voice else "")


def parse_manifest(raw: bytes, *, test: bool = False) -> Manifest:
    """latest.json, checked field by field. ManifestError if anything is wrong. The schema:

        {"schema": 1, "version": "0.7.1", "date": "2027-01-10",
         "notes": ["3 to 6 short lines for drivers"],
         "blocked": ["0.7.0"], "manual_only": false,
         "app":   {"name": "RaceEngineer-0.7.1-app.zip", "size": 123, "sha256": "<64 hex>"},
         "voice": {"name": "RaceEngineer-voice-<id8>.zip", "size": 123, "sha256": "<64 hex>",
                   "id": "<voice-id, 16 to 64 hex>"}}

    blocked and manual_only may be left out; voice may be null (a build without the Piper voice).
    Other keys are ignored. With test (the loopback override), -testN and -rcN versions are allowed."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MANIFEST_CAP:
        raise ManifestError("latest.json is too big.")
    try:
        data = json.loads(bytes(raw).decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise ManifestError("latest.json is not valid JSON.") from None
    if not isinstance(data, dict):
        raise ManifestError("latest.json is not valid.")
    if data.get("schema") != 1:
        raise ManifestError("latest.json is a kind this version does not know.")
    version = data.get("version")
    if not valid_version(version, test=test):
        raise ManifestError("latest.json gives a wrong version.")
    date = data.get("date")
    if not isinstance(date, str) or not _DATE.fullmatch(date):
        raise ManifestError("latest.json gives a wrong date.")
    notes = data.get("notes")
    if (not isinstance(notes, list) or len(notes) > 12
            or not all(isinstance(n, str) and 0 < len(n) <= 300 and n.isprintable() for n in notes)):
        raise ManifestError("latest.json has wrong driver notes.")
    blocked = data.get("blocked", [])
    if (not isinstance(blocked, list) or len(blocked) > 200
            or not all(valid_version(b, test=True) for b in blocked)):
        raise ManifestError("latest.json has a wrong blocked list.")
    manual_only = data.get("manual_only", False)
    if not isinstance(manual_only, bool):
        raise ManifestError("latest.json has a wrong manual_only.")
    app = _asset(data.get("app"), f"RaceEngineer-{version}-app.zip", "program zip")
    voice = None
    if data.get("voice") is not None:
        vd = data["voice"]
        vid = vd.get("id") if isinstance(vd, dict) else None
        if not isinstance(vid, str) or not _VOICE_ID_RE.fullmatch(vid):
            raise ManifestError("latest.json gives a wrong voice id.")
        voice = _asset(vd, f"RaceEngineer-voice-{vid[:8]}.zip", "voice zip", voice=True)
    return Manifest(version, date, tuple(notes), tuple(blocked), manual_only, app, voice, data)


# -- files.txt ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Entry:
    path: str                                     # relative, with "/"
    size: int
    sha256: str


_BAD_CHARS = set('<>:"|?*')
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", "CLOCK$",
             *(f"{d}{i}" for d in ("COM", "LPT") for i in "0123456789¹²³")}
_HEADER = re.compile(r"# Race engineer (\S+) program files")


def safe_rel(path) -> str | None:
    """A path inside the app folder, written with "/", or None if it could reach outside it or
    Windows would read it differently: absolute, a drive, "..", empty parts, reserved names."""
    if not isinstance(path, str) or not path or len(path) > 400:
        return None
    p = path.replace("\\", "/")
    if p.startswith("/") or any(ord(c) < 32 or c in _BAD_CHARS for c in p):
        return None
    parts = p.split("/")
    for part in parts:
        if part in ("", ".", "..") or part != part.rstrip(" .") or part != part.lstrip(" "):
            return None
        if part.split(".")[0].rstrip(" ").upper() in _RESERVED:     # "con .txt" is CON too
            return None
    return "/".join(parts)


def _top(rel: str) -> str:
    return rel.split("/", 1)[0].lower()


def protected(rel: str) -> bool:
    """Data no program file may be: settings.json, logs\\, update\\, files.txt itself, and tracks\\
    apart from shipped maps (tracks/<name>.json, one level)."""
    low = rel.lower()
    top = _top(low)
    if low in (FILES, "settings.json", "settings.tmp", "game-volume.json") or top in ("logs", UPDATE):
        return True
    if top == "tracks":
        return not (low.count("/") == 1 and low.endswith(".json"))
    return False


def _is_map(rel: str) -> bool:
    return _top(rel) == "tracks"


def parse_files(text: str) -> list[Entry]:
    """files.txt: "<sha256> <size> <path>" a line, "#" lines are comments. UpdateError if wrong."""
    entries: list[Entry] = []
    seen: set[str] = set()
    for n, line in enumerate(text.lstrip("﻿").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(" ", 2)
        if len(parts) != 3 or not _SHA.fullmatch(parts[0]) or not re.fullmatch(r"[0-9]{1,12}", parts[1]):
            raise UpdateError(f"files.txt line {n} is not understood.")
        rel = safe_rel(parts[2])
        if rel is None or protected(rel):
            raise UpdateError(f"files.txt line {n} names a path the updater may not use.")
        if rel.lower() in seen:
            raise UpdateError(f"files.txt lists {rel} twice.")
        seen.add(rel.lower())
        entries.append(Entry(rel, int(parts[1]), parts[0]))
    if not entries:
        raise UpdateError("files.txt is empty.")
    return entries


def files_text(version: str, entries) -> str:
    """files.txt as build.ps1 writes it."""
    lines = [f"# Race engineer {version} program files: SHA-256, size in bytes, path"]
    lines += [f"{e.sha256} {e.size} {e.path}" for e in entries]
    return "\n".join(lines) + "\n"


def files_version(text: str) -> str | None:
    m = _HEADER.match((text or "").lstrip("﻿"))
    return m[1] if m and valid_version(m[1], test=True) else None


def read_files(folder) -> tuple[list[Entry], str | None] | None:
    """(entries, version) from folder\\files.txt, or None if there is none or it is wrong."""
    path = Path(folder) / FILES
    try:
        if path.stat().st_size > FILES_CAP:
            return None
        text = path.read_text(encoding="utf-8-sig")
        return parse_files(text), files_version(text)
    except (OSError, UnicodeDecodeError, UpdateError):
        return None


def hash_file(path) -> tuple[int, str]:
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            n += len(chunk)
            h.update(chunk)
    return n, h.hexdigest()


# -- small file helpers -----------------------------------------------------------------------------------

def _read_json(path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path, data) -> None:
    """Written whole or not at all (a temporary file, flushed to disk, then renamed over)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _inside(path, folder) -> bool:
    try:
        Path(os.path.abspath(path)).relative_to(os.path.abspath(folder))
        return True
    except ValueError:
        return False


def _rmtree(path, home) -> None:
    """Remove a folder of the updater's own, never anything outside home\\update."""
    path = Path(path)
    if not _inside(path, Path(home) / UPDATE) or os.path.abspath(path) == os.path.abspath(Path(home) / UPDATE):
        raise UpdateError(f"Refusing to remove {path}.")

    def again(func, p, _exc):
        with contextlib.suppress(OSError):
            os.chmod(p, 0o666)
            func(p)

    if path.is_dir():
        shutil.rmtree(path, onexc=again)
    elif path.exists():
        with contextlib.suppress(OSError):
            path.unlink()


def _unlink(path) -> None:
    with contextlib.suppress(FileNotFoundError):
        Path(path).unlink()


# -- settings.json "update" ---------------------------------------------------------------------------------

def load_update_settings(settings_path) -> dict:
    try:
        data = json.loads(Path(settings_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    upd = data.get("update") if isinstance(data, dict) else None
    return upd if isinstance(upd, dict) else {}


def save_update_settings(settings_path, **fields) -> None:
    """settings.json "update": {"mode": ..., "card_done": ...}. Only these keys are added or changed;
    every other setting is kept as it is."""
    path = Path(settings_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    kept = data.get("update")
    data["update"] = {**(kept if isinstance(kept, dict) else {}), **fields}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def saved_mode(settings_path) -> str:
    mode = load_update_settings(settings_path).get("mode")
    return mode if mode in MODES else DEFAULT_MODE


# -- what kind of install --------------------------------------------------------------------------------------

def is_updater_copy(folder) -> bool:
    """update\\new, update\\previous and the like: copies the updater made, never updated themselves."""
    f = Path(os.path.abspath(folder))
    return f.parent.name.lower() == UPDATE and f.name.lower() in ("new", "new.tmp", "previous", "previous.old",
                                                                   "gone")


def install_kind(home, frozen: bool) -> str:
    """"packaged": the download, which the updater may change. "copy": one of the updater's own copies
    (never changed). "source": run from source, a git checkout (or any folder with .git), or a
    packaged folder with no files.txt: tell only, never install."""
    home = Path(home)
    if frozen and is_updater_copy(home):
        return "copy"
    if not frozen or (home / ".git").exists() or not (home / FILES).is_file():
        return "source"
    return "packaged"


# -- Windows bits (each guarded, so tests and other systems carry on) ---------------------------------------------

_k32 = None
_ENTRY = None
_INVALID_HANDLE = ctypes.c_void_p(-1).value
ERROR_ALREADY_EXISTS = 183
CREATE_NEW_CONSOLE = 0x00000010
CREATE_NO_WINDOW = 0x08000000
IDLE_PRIORITY_CLASS = 0x00000040


def _kernel32():
    """A private kernel32 (its own argument types, so no other module's are changed)."""
    global _k32, _ENTRY
    if _k32 is None:
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                        ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, ctypes.c_wchar_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.GetCurrentThread.restype = ctypes.c_void_p
        k.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        k.SetThreadPriority.restype = wintypes.BOOL
        k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
        k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        k.WaitForSingleObject.restype = wintypes.DWORD
        _k32, _ENTRY = k, PROCESSENTRY32W
    return _k32


def running_programs() -> set[str]:
    """The file names of every running program, lower case ("le mans ultimate.exe"). Empty off Windows."""
    if sys.platform != "win32":
        return set()
    try:
        k = _kernel32()
        snap = k.CreateToolhelp32Snapshot(0x2, 0)              # TH32CS_SNAPPROCESS
        if not snap or snap == _INVALID_HANDLE:
            return set()
        names = set()
        try:
            entry = _ENTRY()
            entry.dwSize = ctypes.sizeof(_ENTRY)
            ok = k.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                names.add(entry.szExeFile.lower())
                ok = k.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k.CloseHandle(snap)
        return names
    except (OSError, AttributeError):
        return set()


def game_running(live=None) -> bool:
    """The game gate: True if a game program is running (menus and loading screens too), iRacing's
    shared memory says the sim is connected, Le Mans Ultimate's shared memory names an open game
    window, or `live()` (the App: connected to a live game) says so. It gates the check, the
    download, the unpacking, the self-test, the swap and Install now. tools/fake_game_map.py makes
    either game's shared memory, so the gate can be closed with no game installed."""
    if live is not None:
        try:
            if live():
                return True
        except Exception:
            pass
    from . import auto_source, keys
    programs = running_programs()
    if programs & set(keys.GAME_PROGRAMS):
        return True
    try:
        if auto_source.iracing_running(auto_source.IRACING_MAP):    # its header says the sim is connected
            return True
        # LMU's map stays there after the game closes while any program (a dashboard, or a race
        # engineer that read it) keeps it open, so the map alone would hold updates back for good.
        # It counts when the game window it names is open, or when the process list cannot be read.
        if auto_source.lmu_window_alive(auto_source.LMU_MAP):
            return True
        if not programs and auto_source.lmu_running(auto_source.LMU_MAP):
            return True
    except (OSError, AttributeError, ValueError):
        pass
    return False


@contextlib.contextmanager
def background_mode(enabled: bool = True):
    """This thread's disk and network work at background priority (THREAD_MODE_BACKGROUND_BEGIN), put
    back after. Does nothing off Windows or if Windows says no."""
    k = None
    if enabled and sys.platform == "win32":
        try:
            k = _kernel32()
            if not k.SetThreadPriority(k.GetCurrentThread(), 0x00010000):
                k = None
        except (OSError, AttributeError):
            k = None
    try:
        yield k is not None
    finally:
        if k is not None:
            with contextlib.suppress(OSError, AttributeError):
                k.SetThreadPriority(k.GetCurrentThread(), 0x00020000)    # THREAD_MODE_BACKGROUND_END


def wait_pid(pid: int, timeout: float) -> bool:
    """Wait for a process to end. True once it has (or if it was never there)."""
    if not pid or pid == os.getpid():
        return True
    if sys.platform == "win32":
        try:
            k = _kernel32()
            h = k.OpenProcess(0x00100000, False, int(pid))         # SYNCHRONIZE
            if not h:
                return True
            try:
                return k.WaitForSingleObject(h, int(timeout * 1000)) == 0
            finally:
                k.CloseHandle(h)
        except (OSError, AttributeError):
            return True
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


class FolderLock:
    """A named mutex per app folder. Every race engineer started from the folder holds a handle while
    it runs; a swap needs to be the only holder, so it never runs while another copy from the same
    folder does. Off Windows it always says "free"."""

    def __init__(self, home):
        key = os.path.normcase(os.path.abspath(home)).encode("utf-8")
        self.name = "Local\\RaceEngineer-" + hashlib.sha256(key).hexdigest()[:24]
        self.handle = None

    def acquire(self) -> bool:
        """Hold the folder's mutex. True if no other race engineer from this folder holds it."""
        if self.handle is not None:
            return True
        if sys.platform != "win32":
            self.handle = True
            return True
        try:
            k = _kernel32()
            h = k.CreateMutexW(None, False, self.name)
            err = ctypes.get_last_error()
        except (OSError, AttributeError):
            self.handle = True
            return True
        if not h:
            return False
        self.handle = h
        return err != ERROR_ALREADY_EXISTS

    def release(self) -> None:
        h, self.handle = self.handle, None
        if h not in (None, True):
            with contextlib.suppress(OSError, AttributeError):
                _kernel32().CloseHandle(h)

    def wait_free(self, timeout: float, sleep=time.sleep) -> bool:
        """Wait until no other copy holds it (then hold it). False after timeout."""
        end = time.monotonic() + timeout
        while True:
            if self.acquire():
                return True
            self.release()
            if time.monotonic() >= end:
                return False
            sleep(0.5)


_HELD: list[FolderLock] = []                       # this process's own handle, kept while it runs


def _hold(lock: FolderLock) -> bool:
    first = lock.acquire()
    _HELD.append(lock)
    return first


def hold_folder(home) -> bool:
    """Hold this folder's lock for the life of the process (at_start does; run.py too if at_start
    went wrong), so no swap starts while this race engineer runs."""
    return _hold(FolderLock(home))


def release_held() -> None:
    """Let go of this process's folder lock (before handing over to --apply-update)."""
    while _HELD:
        _HELD.pop().release()


# -- starting race engineer programs ----------------------------------------------------------------------------

def child_env(**extra) -> dict:
    """This process's environment for a race engineer the updater starts: RACE_ENGINEER_TRIAL and
    RACE_ENGINEER_UPDATE_HELD are left out (each is for one start only), and RACE_ENGINEER_START_WINDOW
    (only the start window sets it, for the race engineer it starts), then `extra` is added."""
    drop = {TRIAL_ENV, HELD_ENV, WINDOW_ENV}
    env = {k: v for k, v in os.environ.items() if k.upper() not in drop}
    env.update(extra)
    return env


def held_env(held: str) -> dict:
    """For the old version the updater starts again after an update that did not go in:
    RACE_ENGINEER_UPDATE_HELD set, and RACE_ENGINEER_TEST_FAIL_START left out. That test switch is
    for the new version's trial start; passed on, it would stop the old "-test" build too, and the
    rollback would end with no race engineer running."""
    env = child_env(**{HELD_ENV: held})
    for k in [k for k in env if k.upper() == FAIL_START_ENV]:
        del env[k]
    return env


class Launch:
    """How the updater starts a race engineer: the self-test, the apply hand-off, the trial start and
    the old version after a rollback. Tests use a subclass that starts a Python stand-in instead."""
    exe = EXE
    console = True                                  # a new console window of its own (Windows)
    kill_tree = True

    def command(self, folder, args) -> list[str]:
        return [str(Path(folder) / self.exe), *args]

    def exists(self, folder) -> bool:
        return (Path(folder) / self.exe).is_file()

    def start(self, folder, args, *, env=None, console=None) -> subprocess.Popen:
        """Start it and do not wait. With no env, this process's own environment without the one-run
        markers (a trial start, a held update), so they never pass on to a later start."""
        env = child_env() if env is None else env
        flags = 0
        if sys.platform == "win32" and (self.console if console is None else console):
            flags |= CREATE_NEW_CONSOLE
        return subprocess.Popen(self.command(folder, args), cwd=str(folder), env=env, creationflags=flags,
                                stdin=subprocess.DEVNULL if not flags else None)

    def run(self, folder, args, *, timeout: float, idle: bool = True) -> tuple[int | None, str]:
        """Run to the end, no window, at idle priority. (exit code or None, the last of its output)."""
        flags = 0
        if sys.platform == "win32":
            flags = CREATE_NO_WINDOW | (IDLE_PRIORITY_CLASS if idle else 0)
        try:
            done = subprocess.run(self.command(folder, args), cwd=str(folder), capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=timeout, creationflags=flags)
        except subprocess.TimeoutExpired:
            return None, "it did not finish in time"
        except OSError as exc:
            return None, str(exc)
        return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")[-2000:]

    def stop(self, proc: subprocess.Popen) -> None:
        if proc.poll() is not None:
            return
        if self.kill_tree and sys.platform == "win32":
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                               timeout=15, creationflags=CREATE_NO_WINDOW)
        with contextlib.suppress(OSError):
            proc.kill()
        with contextlib.suppress(subprocess.SubprocessError):
            proc.wait(10)


# -- download -------------------------------------------------------------------------------------------------------

def download(asset: Asset, url: str, folder, *, test: bool = False, opener=None, gate=None, stop=None,
             rate: float | None = RATE, progress=None, clock=time.monotonic, sleep=time.sleep,
             agent: str = "") -> Path:
    """Fetch one zip into folder\\<name>, resuming folder\\<name>.part with an HTTP Range request.
    The SHA-256 is worked out as it goes. Before each 256 KB chunk the game gate is checked: if a game
    is running it raises Paused and keeps the .part. Size and SHA-256 must match at the end, or the
    file is deleted (UpdateError DAMAGED)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    final, part = folder / asset.name, folder / (asset.name + ".part")
    if final.is_file():
        if hash_file(final) == (asset.size, asset.sha256):
            return final
        _unlink(final)
    have = part.stat().st_size if part.is_file() else 0
    h = hashlib.sha256()
    if have > asset.size:
        _unlink(part)
        have = 0
    elif have:
        with open(part, "rb") as f:
            while chunk := f.read(CHUNK):
                h.update(chunk)
    done = have
    if have < asset.size:
        if gate is not None and gate():
            raise Paused("Paused: a game is running")
        opener = opener or make_opener(test)
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            resp = _open(opener, url, test, timeout=READ_TIMEOUT, headers=headers, agent=agent)
        except urllib.error.HTTPError as exc:
            if exc.code == 416:
                _unlink(part)
                raise UpdateError(DAMAGED) from None
            raise UpdateError(NOT_FOUND if 400 <= exc.code < 500 else STOPPED) from None
        except (OSError, http.client.HTTPException) as exc:
            raise UpdateError(f"Could not download ({exc.__class__.__name__}).") from None
        with resp:
            status = resp.status
            if have and status == 206:
                m = re.fullmatch(r"bytes ([0-9]+)-([0-9]+)/([0-9]+|\*)", (resp.headers.get("Content-Range") or "").strip())
                if not m or int(m[1]) != have or (m[3] != "*" and int(m[3]) != asset.size):
                    _unlink(part)
                    raise UpdateError(DAMAGED)
                mode = "ab"
            elif status == 200:
                have = done = 0                       # the server sent it all again: start over
                h = hashlib.sha256()
                mode = "wb"
            else:
                raise UpdateError(STOPPED)
            started, sent = clock(), 0
            try:
                with open(part, mode) as f:
                    while True:
                        if stop is not None and stop.is_set():
                            raise UpdateError(STOPPED)
                        if gate is not None and gate():
                            raise Paused("Paused: a game is running")
                        chunk = resp.read(CHUNK)
                        if not chunk:
                            break
                        done += len(chunk)
                        if done > asset.size:
                            f.close()
                            _unlink(part)
                            raise UpdateError(DAMAGED)
                        f.write(chunk)
                        h.update(chunk)
                        sent += len(chunk)
                        if progress is not None:
                            progress(done, asset.size)
                        if rate:
                            wait = sent / rate - (clock() - started)
                            if wait > 0:
                                sleep(wait)
            except (OSError, http.client.HTTPException):
                raise UpdateError(STOPPED) from None
    if done < asset.size:
        raise UpdateError(STOPPED)
    if h.hexdigest() != asset.sha256:
        _unlink(part)
        raise UpdateError(DAMAGED)
    os.replace(part, final)
    return final


def folder_problem(home, need: int, longest: int, env=None) -> str | None:
    """Why updates cannot be put in this folder, or None: Program Files, OneDrive, not writable, a path
    too long (longest: the longest relative program path), or not `need` bytes free."""
    env = os.environ if env is None else env
    home = Path(os.path.abspath(home))

    def under(var_names) -> bool:
        for name in var_names:
            base = env.get(name)
            if base and _inside(home, base):
                return True
        return False

    if under(("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")):
        return PROGRAM_FILES
    if under(("OneDrive", "OneDriveConsumer", "OneDriveCommercial")):
        return ONEDRIVE
    for p in (home, home / EXE):
        try:
            attrs = getattr(os.stat(p), "st_file_attributes", 0)
        except OSError:
            continue
        if attrs & (0x00400000 | 0x00040000 | 0x00001000):   # recall on access / on open, offline
            return ONEDRIVE
    probe = home / UPDATE / f"write-test-{os.getpid()}.tmp"
    try:
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"x")
        probe.unlink()
    except OSError:
        return NOT_WRITABLE
    if len(str(home / UPDATE / "previous")) + 1 + longest > MAX_PATH:
        return TOO_LONG
    try:
        free = shutil.disk_usage(home).free
    except OSError:
        free = None
    if free is not None and free < need:
        return NO_SPACE.format(mb=max(1, need // (1024 * 1024)))
    return None


# -- unpack ---------------------------------------------------------------------------------------------------

def voice_reusable(home, manifest: Manifest, old_entries) -> bool:
    """The installed voice can stay: the same voice id, and every voice file there at its size."""
    if manifest.voice is None:
        return False
    try:
        vid = (Path(home) / VOICE_ID).read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeDecodeError):
        return False
    if vid != manifest.voice.id:
        return False
    voice = [e for e in old_entries if _top(e.path) == VOICE]
    if not voice:
        return False
    for e in voice:
        try:
            if (Path(home) / e.path).stat().st_size != e.size:
                return False
        except OSError:
            return False
    return True


def unpack(home, zips, *, old_entries, reuse_voice: bool, version: str, gate=None, cap: int | None = None) -> list[Entry]:
    """Unpack the zips (the app zip first, then the voice zip if it was fetched) into update\\new.tmp,
    every file checked against the NEW files.txt (path, size, SHA-256), then rename it to update\\new.
    Absolute paths, drives, "..", files not on files.txt and oversized totals are refused, and
    nothing is written outside update\\new.tmp. With reuse_voice the installed voice stays: the
    files.txt written into update\\new lists the installed voice's files."""
    home = Path(home)
    cap = UNPACK_CAP if cap is None else cap
    upd = home / UPDATE
    tmp, new = upd / "new.tmp", upd / "new"
    _rmtree(tmp, home)
    tmp.mkdir(parents=True)
    try:
        with contextlib.ExitStack() as stack:
            members = []
            for which, path in enumerate(zips):
                zf = stack.enter_context(zipfile.ZipFile(path))
                infos = zf.infolist()
                strip = bool(infos) and all(i.filename.startswith(ZIP_PREFIX) for i in infos)
                for info in infos:
                    name = info.filename[len(ZIP_PREFIX):] if strip else info.filename
                    if not name:
                        continue
                    if name.endswith("/"):
                        if safe_rel(name.rstrip("/")) is None:
                            raise UpdateError("The download holds a path that is not safe, so it is not used.")
                        continue
                    rel = safe_rel(name)
                    if rel is None:
                        raise UpdateError("The download holds a path that is not safe, so it is not used.")
                    members.append((zf, info, rel, which))
            lists = [m for m in members if m[2].lower() == FILES and m[3] == 0]
            if len(lists) != 1:
                raise UpdateError("The download has no files.txt, so it is not used.")
            zf, info, _rel, _w = lists[0]
            if info.file_size > FILES_CAP:
                raise UpdateError("The download's files.txt is too big.")
            with zf.open(info) as f:
                raw_list = f.read(FILES_CAP + 1)
            text = raw_list.decode("utf-8-sig")
            entries = parse_files(text)
            if files_version(text) != version:
                raise UpdateError("The download's files.txt is for another version.")
            expected = {e.path.lower(): e for e in entries}
            kept_voice = [e for e in old_entries if _top(e.path) == VOICE] if reuse_voice else []
            if reuse_voice:
                expected = {k: e for k, e in expected.items() if _top(k) != VOICE}
            seen: set[str] = set()
            total = 0
            files = []
            for zf, info, rel, which in members:
                key = rel.lower()
                if key == FILES and which == 0:
                    continue
                if which > 0 and _top(key) != VOICE:
                    raise UpdateError("The voice download holds more than the voice, so it is not used.")
                e = expected.get(key)
                if e is None:
                    raise UpdateError(f"{rel} is not on files.txt, so the download is not used.")
                if key in seen:
                    raise UpdateError(f"The download holds {rel} twice, so it is not used.")
                seen.add(key)
                if info.file_size != e.size:
                    raise UpdateError(f"{rel} does not match files.txt, so the download is not used.")
                total += e.size
                if total > cap:
                    raise UpdateError("The download unpacks too big, so it is not used.")
                files.append((zf, info, e))
            missing = [e.path for k, e in expected.items() if k not in seen]
            if missing:
                raise UpdateError(f"The download is missing {missing[0]}, so it is not used.")
            for n, (zf, info, e) in enumerate(files):
                if gate is not None and n % 25 == 0 and gate():
                    raise Paused("Paused: a game is running")
                dest = tmp / e.path
                if not _inside(dest, tmp):
                    raise UpdateError("The download holds a path that is not safe, so it is not used.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                h = hashlib.sha256()
                got = 0
                with zf.open(info) as src, open(dest, "wb") as out:
                    while chunk := src.read(CHUNK):
                        got += len(chunk)
                        if got > e.size:
                            raise UpdateError(f"{e.path} does not match files.txt, so the download is not used.")
                        h.update(chunk)
                        out.write(chunk)
                if got != e.size or h.hexdigest() != e.sha256:
                    raise UpdateError(f"{e.path} does not match files.txt, so the download is not used.")
            final = [e for e in entries if not (reuse_voice and _top(e.path) == VOICE)] + kept_voice
            if reuse_voice:
                (tmp / FILES).write_text(files_text(version, final), encoding="utf-8", newline="\n")
            else:
                (tmp / FILES).write_bytes(raw_list)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, EOFError,
            UnicodeDecodeError, ValueError) as exc:
        _rmtree(tmp, home)
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError("The download is damaged, so it is not used.") from None
    except BaseException:
        _rmtree(tmp, home)
        raise
    _rmtree(new, home)
    os.replace(tmp, new)
    return final


def conflicts(home, old_entries, new_entries) -> list[str]:
    """Files in the folder that are not the old version's but sit where the new version puts a file.
    They are the driver's, so the update stops rather than move them."""
    old = {e.path.lower() for e in old_entries}
    return [e.path for e in new_entries
            if not _is_map(e.path) and e.path.lower() not in old and (Path(home) / e.path).exists()]


# -- the swap --------------------------------------------------------------------------------------------------------

def _groups(entries) -> dict[str, list[Entry]]:
    out: dict[str, list[Entry]] = {}
    for e in entries:
        if not _is_map(e.path):
            out.setdefault(_top(e.path), []).append(e)
    return out


def _exe_last(names) -> list[str]:
    exe = EXE.lower()
    return [n for n in names if n != exe] + ([exe] if exe in names else [])


@dataclass
class StartPlan:
    """What run_packaged() does next. action "run": carry on and start the race engineer. "exit":
    another program has taken over (the update or a repair), so exit now with `code`."""
    action: str = "run"
    lines: list[str] = field(default_factory=list)
    code: int = 0


class Swap:
    """Puts one whole version in place of another, with a journal so a crash at any step can be
    finished or undone, then a trial start, then rollback if the new version does not start.

        kind "update":  update\\new goes in; the current version goes to update\\previous.
        kind "go-back": update\\previous goes back in; the current version goes to update\\gone.

    Data (settings.json, logs\\, tracks\\, anything not on files.txt) is never moved, overwritten or
    deleted: only paths on the old files.txt are moved out, only paths on the new one copied in.
    Shipped track maps are added only where no file of that name is. Folders whose files are the
    same in both versions (the voice, when reused) stay where they are."""

    def __init__(self, home, *, launch: Launch | None = None, gate=None, trial_wait: float = TRIAL_WAIT,
                 lock_tries: int = LOCK_TRIES, lock_delay: float = LOCK_DELAY, poll: float = 0.5,
                 clock=time.time, sleep=time.sleep, hook=None, mover=os.replace, say=print):
        self.home = Path(home)
        self.upd = self.home / UPDATE
        self.journal_path = self.upd / "journal.json"
        self.launch = launch or Launch()
        self.gate = gate or (lambda: game_running())
        self.trial_wait, self.lock_tries, self.lock_delay, self.poll = trial_wait, lock_tries, lock_delay, poll
        self.clock, self.sleep, self.hook, self.mover, self.say = clock, sleep, hook, mover, say

    # -- journal and state --
    def _step(self, j: dict, phase: str, **extra) -> None:
        j.update(phase=phase, **extra)
        _write_json(self.journal_path, j)
        if self.hook is not None:
            self.hook(phase, j)

    def _state(self) -> dict:
        return _read_json(self.upd / "state.json") or {}

    def _save_state(self, state: dict) -> None:
        _write_json(self.upd / "state.json", state)

    def _dirs(self, kind: str) -> tuple[Path, Path]:
        if kind == "update":
            return self.upd / "new", self.upd / "previous"
        if kind == "go-back":
            return self.upd / "previous", self.upd / "gone"
        raise UpdateError("Not a kind of swap.")

    # -- file moves, with retries for a file in use --
    def _retry(self, what, *args) -> None:
        for attempt in range(self.lock_tries):
            try:
                what(*args)
                return
            except FileNotFoundError:
                raise
            except PermissionError:
                if attempt == self.lock_tries - 1:
                    raise Locked(LOCKED) from None
                self.sleep(self.lock_delay)

    def _move(self, src: Path, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        self._retry(self.mover, str(src), str(dst))

    def _remove(self, path: Path) -> None:
        self._retry(os.unlink, str(path))

    def _prune(self, rels) -> None:
        """Remove folders the swap left empty (only empty ones: a folder holding a file of the
        driver's stays)."""
        dirs = set()
        for rel in rels:
            parts = rel.split("/")[:-1]
            for i in range(len(parts), 0, -1):
                dirs.add("/".join(parts[:i]))
        for d in sorted(dirs, key=lambda d: -d.count("/")):
            with contextlib.suppress(OSError):
                (self.home / d).rmdir()

    # -- plan --
    def plan(self, kind: str, args) -> dict:
        """The journal to start with: what moves out, what is copied in. UpdateError if the swap
        cannot be done (nothing has changed yet)."""
        source, stash = self._dirs(kind)
        old = read_files(self.home)
        new = read_files(source)
        if old is None or new is None:
            raise NotUsable("A files.txt is missing, so nothing was changed.")
        (old_entries, old_version), (new_entries, new_version) = old, new
        if not self.launch.exists(source) and kind == "update":
            raise NotUsable(AV_BLOCKED.format(old=old_version or "the version you have"))
        clash = conflicts(self.home, old_entries, new_entries)
        if clash:
            raise UpdateError(IN_THE_WAY.format(name=clash[0], v=new_version or "the new version"))
        og, ng = _groups(old_entries), _groups(new_entries)
        kept = sorted(t for t in og if t in ng
                      and sorted((e.path.lower(), e.size, e.sha256) for e in og[t])
                      == sorted((e.path.lower(), e.size, e.sha256) for e in ng[t]))
        # The exe moves out first and comes in last: whenever home\RaceEngineer.exe is there, the
        # files of its version are all there too.
        exe = EXE.lower()
        out_order = ([exe] if exe in og else []) + [t for t in sorted(og) if t != exe]
        out_groups = [[t, [e.path for e in og[t]]] for t in out_order if t not in kept] + [[FILES, [FILES]]]
        in_groups = [[FILES, [FILES]]] + [[t, [e.path for e in ng[t]]] for t in _exe_last(sorted(ng)) if t not in kept]
        by_path = {e.path: e for e in new_entries}
        for _t, rels in in_groups:
            for rel in rels:
                if rel == FILES:
                    continue
                e, p = by_path[rel], source / rel
                if not p.is_file() or hash_file(p) != (e.size, e.sha256):
                    raise NotUsable(f"{rel} is missing or changed in the new version, so nothing was changed.")
        maps = [e.path for e in new_entries if _is_map(e.path)]
        for rel in maps:
            # A shipped map is copied in only where no file of that name is (and only if the copy has
            # it: Go back's copy holds no maps). Each one that will be copied is checked again too.
            e, p = by_path[rel], source / rel
            if not (self.home / rel).exists() and p.is_file() and hash_file(p) != (e.size, e.sha256):
                raise NotUsable(f"{rel} is changed in the new version, so nothing was changed.")
        return {"kind": kind, "version": new_version, "from": old_version, "phase": "plan", "attempts": 0,
                "args": list(args), "at": self.clock(), "kept": kept, "out": out_groups, "in": in_groups,
                "maps": maps, "moved_started": False, "copy_started": False}

    # -- the swap itself --
    def apply(self, kind: str, args) -> dict:
        """Put update\\new (or for go-back update\\previous) in, then try it. Returns a result dict:
        {"outcome": "installed" | "rolled_back" | "busy" | "locked" | "game" | "refused", "message": ...,
        "version": ..., "from": ...}."""
        if self.journal_path.exists():
            return self.recover(args)
        if self.gate():
            return {"outcome": "game", "message": CLOSE_GAME}
        try:
            j = self.plan(kind, args)
        except NotUsable as exc:
            if kind == "update":
                # Thrown away (pending.json now, update\new at the next good start), so the next
                # start does not hand over to it again and the next fetch starts clean.
                _unlink(self.upd / "pending.json")
                state = self._state()
                state["cleanup"] = True
                self._save_state(state)
            return {"outcome": "refused", "message": str(exc)}
        except UpdateError as exc:
            return {"outcome": "refused", "message": str(exc)}
        state = self._state()
        tries = state.setdefault("tries", {})
        tries[j["version"]] = tries.get(j["version"], 0) + 1
        if kind == "update" and tries[j["version"]] > MAX_TRIES:
            self._record_failed(state, j, "it could not be put in")
            self._save_state(state)
            return {"outcome": "refused", "message": ROLLED_BACK.format(v=j["version"], old=j["from"])}
        self._save_state(state)
        source, stash = self._dirs(kind)
        try:
            self._step(j, "prepare")
            keep = self.upd / KEEP
            if kind == "update" and stash.is_dir():
                # Go back's copy is set aside, not deleted: put back if this swap is undone, removed
                # once the new version is in.
                _rmtree(keep, self.home)
                os.replace(stash, keep)
            else:
                _rmtree(stash, self.home)
            stash.mkdir(parents=True, exist_ok=True)
            if (self.home / "settings.json").is_file():
                shutil.copy2(self.home / "settings.json", stash / "settings.json")
            j["moved_started"] = True
            for i, (_t, rels) in enumerate(j["out"]):
                self._step(j, "move_out", item=i)
                for rel in rels:
                    if (self.home / rel).exists():
                        self._move(self.home / rel, stash / rel)
            j["copy_started"] = True
            for i, (_t, rels) in enumerate(j["in"]):
                self._step(j, "copy_in", item=i)
                for rel in rels:
                    dst = self.home / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / rel, dst)
            self._step(j, "maps")
            for rel in j["maps"]:
                dst = self.home / rel
                if not dst.exists() and (source / rel).is_file():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / rel, dst)
            self._prune([rel for _t, rels in j["out"] for rel in rels])
        except Locked:
            self._undo(j)
            _unlink(self.journal_path)
            self._untry(j["version"])
            return {"outcome": "locked", "message": LOCKED, "version": j["version"], "from": j["from"]}
        except OSError as exc:
            self._undo(j)
            _unlink(self.journal_path)
            self._untry(j["version"])
            return {"outcome": "locked", "message": f"The new files could not be copied in ({exc.strerror or exc}).",
                    "version": j["version"], "from": j["from"]}
        return self._trial(j)

    def _untry(self, version: str) -> None:
        """A file in use or a busy port is not the new version's fault: that try is not counted.
        (Only swaps cut short by a crash count towards MAX_TRIES.)"""
        state = self._state()
        tries = state.get("tries") or {}
        if tries.get(version, 0) > 0:
            tries[version] -= 1
            self._save_state(state)

    def _started(self, version: str, since: float) -> bool:
        s = _read_json(self.upd / "started.json")
        return bool(s) and s.get("version") == version and isinstance(s.get("at"), (int, float)) \
            and s["at"] >= since - 5

    def _trial(self, j: dict) -> dict:
        """Start the new version with RACE_ENGINEER_TRIAL=1 and wait (90 s) for started.json."""
        j["attempts"] = j.get("attempts", 0) + 1
        j["trial_at"] = self.clock()
        _unlink(self.upd / "started.json")
        self._step(j, "trial")
        if not self.launch.exists(self.home):
            return self._rollback(j, "its program file is missing (Windows Security may have taken it)")
        env = child_env(**{TRIAL_ENV: "1"})
        try:
            proc = self.launch.start(self.home, j.get("args", []), env=env)
        except OSError as exc:
            return self._rollback(j, f"it could not be started ({exc.strerror or exc})")
        while True:
            if self._started(j["version"], j["trial_at"]):
                return self._finish(j, running=proc.poll() is None)
            code = proc.poll()
            if code is not None:
                if self._started(j["version"], j["trial_at"]):
                    return self._finish(j)
                if code == EXIT_PORT_BUSY:
                    return self._rollback(j, "its port was in use", failed=False)
                return self._rollback(j, f"it stopped at start (exit code {code})")
            if self.clock() - j["trial_at"] > self.trial_wait:
                self.launch.stop(proc)
                if self._started(j["version"], j["trial_at"]):
                    return self._finish(j)
                return self._rollback(j, f"it did not start within {int(self.trial_wait)} seconds")
            self.sleep(self.poll)

    def _finish(self, j: dict, *, running: bool = False) -> dict:
        """The new version is in. `running`: a trial start from this run is up (so nothing more needs
        starting). False when the swap is finished from an earlier run's started.json, or the trial
        program has stopped since: then the caller starts the race engineer."""
        state = self._state()
        now = self.clock()
        v, old = j["version"], j["from"]
        state["cleanup"] = True
        (state.get("tries") or {}).pop(v, None)
        if j["kind"] == "update":
            pending = _read_json(self.upd / "pending.json") or {}
            notes = pending.get("notes") if isinstance(pending.get("notes"), list) else \
                (state.get("notes") or {}).get(v, [])
            state["installed"] = {"version": v, "from": old, "at": now}
            state["updated"] = {"version": v, "from": old, "notes": notes}
            state["previous"] = old
            (state.get("failed") or {}).pop(v, None)
            state.pop("rolled_back", None)
            message = UPDATED.format(v=v)
        else:
            state["installed"] = {"version": v, "from": old, "at": now}
            state["went_back"] = {"version": v, "from": old}
            state.pop("updated", None)
            state["previous"] = None
            skipped = state.setdefault("skipped", [])
            if old and old not in skipped:
                skipped.append(old)
            message = WENT_BACK.format(v=v)
        self._save_state(state)
        _unlink(self.upd / "pending.json")
        with contextlib.suppress(UpdateError, OSError):
            _rmtree(self.upd / KEEP, self.home)     # the version before the one now left is no longer kept
        _unlink(self.journal_path)
        return {"outcome": "installed", "message": message, "version": v, "from": old, "running": running}

    def _record_failed(self, state: dict, j: dict, reason: str) -> None:
        if j["kind"] == "update":
            state.setdefault("failed", {})[j["version"]] = reason
            state["rolled_back"] = {"version": j["version"], "from": j["from"], "reason": reason}
            state["cleanup"] = True
            _unlink(self.upd / "pending.json")
        else:
            state["rolled_back"] = {"version": j["version"], "from": j["from"], "reason": reason,
                                    "go_back": True}

    def _rollback(self, j: dict, reason: str, failed: bool = True) -> dict:
        """Put the version from before back, then record why."""
        self._step(j, "rollback", reason=reason, failed=failed)
        self._undo(j)
        state = self._state()
        if failed:
            self._record_failed(state, j, reason)
        self._save_state(state)
        _unlink(self.upd / "started.json")
        _unlink(self.journal_path)
        if not failed:
            self._untry(j["version"])
            return {"outcome": "busy", "message": BUSY.format(v=j["version"]), "version": j["version"],
                    "from": j["from"]}
        message = ROLLED_BACK.format(v=j["version"], old=j["from"]) if j["kind"] == "update" else \
            f"Going back to {j['version']} did not work ({reason}), so you are still on {j['from']}."
        return {"outcome": "rolled_back", "message": message, "reason": reason, "version": j["version"],
                "from": j["from"]}

    def _undo(self, j: dict) -> None:
        """Back to the version before: the new files copied in are removed, the old ones moved back,
        then Go back's copy (set aside in prepare) is put back. Safe to run again after a crash at any
        point: each stage is marked done in the journal before the next starts, so a second run never
        removes the old version's files once they are back (the removal is skipped), and never moves
        anything in from a put-back update\\previous (the move back is skipped)."""
        _source, stash = self._dirs(j["kind"])
        if j.get("copy_started") and not j.get("undo_removed"):
            for _t, rels in reversed(j["in"]):          # the exe first, so it is never there without its files
                for rel in reversed(rels):
                    r = safe_rel(rel)
                    if r is None or protected(r) and r != FILES:
                        continue
                    p = self.home / r
                    if p.is_file():
                        self._remove(p)
            j["undo_removed"] = True
            _write_json(self.journal_path, j)
        if j.get("moved_started") and not j.get("undo_moved"):
            for _t, rels in reversed(j["out"]):         # the exe last
                for rel in rels:
                    r = safe_rel(rel)
                    if r is None or protected(r) and r != FILES:
                        continue
                    if (stash / r).is_file():
                        self._move(stash / r, self.home / r)
            j["undo_moved"] = True
            _write_json(self.journal_path, j)
        self._prune([rel for _t, rels in j["in"] for rel in rels])
        keep = self.upd / KEEP
        if j["kind"] == "update" and keep.is_dir():
            with contextlib.suppress(UpdateError, OSError):
                _rmtree(stash, self.home)               # only settings.json's copy is left in it now
                os.replace(keep, stash)

    def set_aside_journal(self) -> bool:
        """An unreadable journal.json becomes journal.bad (kept to look at). True once it is gone."""
        try:
            os.replace(self.journal_path, self.journal_path.with_name("journal.bad"))
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return True

    def in_place_safe(self, j: dict) -> bool:
        """Can recover(retry_trial=False) run inside the race engineer started from this folder? Only if
        it moves and removes no program file: that process's own exe and DLLs are in use, so an undo
        would stop part way with a file in use. True when the swap is only to be finished (the new
        version wrote started.json) or when the undo has no file left to remove or move back."""
        if j.get("phase") == "trial" and self._started(j.get("version"), j.get("trial_at", 0)):
            return True
        return (not j.get("copy_started") or bool(j.get("undo_removed"))) and \
            (not j.get("moved_started") or bool(j.get("undo_moved")))

    def recover(self, args=None, *, retry_trial: bool = True) -> dict:
        """A journal is there: a swap was cut short (a crash, a power cut, a closed window). Finish it
        or undo it, so there is always one whole version.
            before the trial: undo (the update is tried again next start, up to 3 times);
            in the trial: finished if the new version wrote started.json, rolled back after 2 tries,
                          else tried again (retry_trial) or rolled back;
            in a rollback: the rollback is finished."""
        j, bad = read_journal(self.journal_path)
        if bad:
            # Nothing can be finished or undone from it. With the race engineer's program there, the
            # folder holds one whole version (the exe moves out first and comes in last), so it is put
            # aside and the race engineer starts as it is, rather than handing over to a repair that
            # can never work, every start.
            if not self.launch.exists(self.home):
                return {"outcome": "stuck", "message": JOURNAL_BAD}
            if self.set_aside_journal():
                return {"outcome": "stuck", "message": JOURNAL_SET_ASIDE}
            return {"outcome": "stuck", "message": "The update journal cannot be read."}
        if j is None:
            return {"outcome": "nothing", "message": ""}
        if args is not None and not j.get("args"):
            j["args"] = list(args)
        phase = j.get("phase")
        if phase == "trial":
            if self._started(j.get("version"), j.get("trial_at", 0)):
                return self._finish(j)
            if j.get("attempts", 0) >= TRIAL_ATTEMPTS:
                return self._rollback(j, "it did not start, twice")
            if retry_trial:
                return self._trial(j)
            return self._rollback(j, "it did not start")
        if phase == "rollback":
            return self._rollback(j, j.get("reason") or "it did not start", failed=j.get("failed", True))
        self._undo(j)
        _unlink(self.journal_path)
        return {"outcome": "undone", "message": CUT_SHORT.format(v=j.get("from") or "the version before"),
                "version": j.get("version"), "from": j.get("from")}


# -- start-up, the apply program and the trial marker --------------------------------------------------------------

def read_journal(path) -> tuple[dict | None, bool]:
    """(journal, unreadable). (None, False): there is none. (None, True): it is there but cannot be
    read or is not a journal this version understands."""
    path = Path(path)
    j = _read_json(path)
    if j is None:
        return None, path.exists()
    try:
        for key in ("out", "in"):
            j[key] = [[str(t), [str(r) for r in rels]] for t, rels in j[key]]
        j.setdefault("maps", [])
        if j["kind"] not in ("update", "go-back"):
            raise ValueError(j["kind"])
    except (KeyError, TypeError, ValueError):
        return None, True
    return j, False


def _state_of(home) -> dict:
    return _read_json(Path(home) / UPDATE / "state.json") or {}


def ready_update(home, current: str, env=None) -> dict | None:
    """pending.json, if it names a version newer than this one that is unpacked in update\\new, came
    from where updates come from now (GitHub, or the loopback override in `env`) and has not failed,
    been skipped or blocked since. A -testN or -rcN version only while the override is set."""
    upd = Path(home) / UPDATE
    p = _read_json(upd / "pending.json")
    if not p:
        return None
    source = update_source(env)
    if (p.get("source") or "github") != source.key:
        return None
    v = p.get("version")
    if not valid_version(v, test=source.test) or not is_newer(v, current):
        return None
    state = _state_of(home)
    if v in (state.get("failed") or {}) or v in (state.get("skipped") or []):
        return None
    manifest = state.get("manifest") if isinstance(state.get("manifest"), dict) else {}
    if (state.get("manifest_from") or "github") == source.key and v in (manifest.get("blocked") or []):
        return None
    got = read_files(upd / "new")
    if got is None or got[1] != v:
        return None
    return p


def cleanup(home) -> None:
    """After a good start: update\\new, update\\download and the rest go; update\\previous stays."""
    home = Path(home)
    upd = home / UPDATE
    for name in ("new", "new.tmp", "download", "gone", KEEP):
        with contextlib.suppress(UpdateError, OSError):
            _rmtree(upd / name, home)
    _unlink(upd / "started.json")
    state = _state_of(home)
    if state.pop("cleanup", None) is not None:
        _write_json(upd / "state.json", state)


def at_start(argv, home, version: str, *, frozen: bool, env=None, gate=None, launch: Launch | None = None,
             settings_path=None) -> StartPlan:
    """The top of run_packaged(), before anything else. Holds this folder's lock for the life of the
    process. In order:
      - a from-source install or git checkout: nothing (tell only, never installs);
      - the updater's own copy (update\\new or update\\previous) started by hand: with a journal in
        the main folder, put the swap right from here and start the race engineer, unless a game
        runs and the main folder holds a whole version (then nothing changes and the window waits);
        else say to start the main RaceEngineer.exe;
      - a trial start (RACE_ENGINEER_TRIAL=1): nothing more, the apply program is watching;
      - another race engineer from this folder is running: nothing;
      - a swap was cut short (journal.json): hand over to the swap's source copy to put it right,
        unless a game runs and the folder holds a whole version (then it waits for a start with no
        game), or this is the start the apply program made after it could not put it right
        (RACE_ENGINEER_UPDATE_HELD: no hand-over again). A journal that cannot be read is put aside
        as journal.bad. With no source copy, only a repair that moves no program file is done here
        (this process's own files are in use); otherwise the driver is told what to do;
      - an update is ready, updates are not off, no game runs and this is not the start the apply
        program made after an update that did not go in (RACE_ENGINEER_UPDATE_HELD): hand over to
        update\\new\\RaceEngineer.exe --apply-update and exit;
      - after a good start, with no game running: clean up update\\new and update\\download."""
    held = None
    if env is None:
        env = os.environ
        held = os.environ.pop(HELD_ENV, None)       # this start only: never passed on
    else:
        held = env.get(HELD_ENV)
    home = Path(home)
    launch = launch or Launch()
    gate = gate or (lambda: game_running())
    plan = StartPlan()
    argv = list(argv)
    kind = install_kind(home, frozen)
    if kind == "copy":
        real = home.parent.parent
        if (real / UPDATE / "journal.json").is_file() and install_kind(real, True) == "packaged":
            lock = FolderLock(real)
            if lock.acquire():
                j, _bad = read_journal(real / UPDATE / "journal.json")
                kept = (j or {}).get("kept")
                kept = kept if isinstance(kept, list) else []
                # As at a start from the main folder: with the program there the folder holds one whole
                # version, so with a game running the repair (which moves and removes program files, and
                # may start a trial) waits for a start with no game.
                if launch.exists(real) and EXE.lower() not in kept and gate():
                    lock.release()
                    plan.lines.append(FIX_LATER)
                    plan.action, plan.code = "exit", 1      # nothing opens: the window waits for the line
                    return plan
                try:
                    result = Swap(real, launch=launch, gate=gate).recover(argv)
                except Exception as exc:            # put it right, whatever went wrong
                    result = {"outcome": "stuck", "message": f"The update could not be put right ({exc})."}
                lock.release()
                if result["message"]:
                    plan.lines.append(result["message"])
                if not start_after(launch, real, argv, result) and result["message"]:
                    plan.code = 1                   # nothing opens: the window waits so the line can be read
            else:
                lock.release()
            plan.action = "exit"
            return plan
        plan.lines.append(COPY_FOLDER)
        plan.action, plan.code = "exit", 1
        return plan
    if kind != "packaged":
        return plan
    if held:
        plan.lines.append(_held_line(held))
    lock = FolderLock(home)
    if env.get(TRIAL_ENV) == "1":
        _hold(lock)
        return plan
    if not _hold(lock):
        return plan                                 # another copy runs from this folder: no swap now
    upd = home / UPDATE
    journal = upd / "journal.json"
    set_aside = False
    if journal.is_file():
        swap = Swap(home, launch=launch, gate=gate)
        j, bad = read_journal(journal)
        if bad and launch.exists(home) and swap.set_aside_journal():
            # Nothing can be put right from it, and with the program there the folder holds one
            # whole version: put aside, and the race engineer starts as it is (a hand-over would only
            # end "stuck", every start).
            set_aside = True
            plan.lines.append(JOURNAL_SET_ASIDE)
        elif held:
            pass        # the apply program could not put it right and started this one: no hand-over
                        # again (that would loop); the held line says why, and this version runs
        else:
            j = j or {}
            source = upd / ("previous" if j.get("kind") == "go-back" else "new")
            kept = j.get("kept") if isinstance(j.get("kept"), list) else []
            # The exe moves out first and comes in last (unless it is the same in both versions and
            # never moves), so with it there the folder holds one whole version: the repair can wait
            # for a start with no game running.
            if launch.exists(home) and EXE.lower() not in kept and gate():
                plan.lines.append(FIX_LATER)
                return plan
            if launch.exists(source):
                release_held()
                launch.start(source, [APPLY_FLAG, "--recover", "--home", str(home), "--wait-pid",
                                      str(os.getpid()), "--", *argv])
                plan.lines.append(FIXING)
                plan.action = "exit"
                return plan
            # No copy to put it right from: only what moves no program file is done here (this
            # process runs from this folder, so its own exe and DLLs are in use).
            if j and swap.in_place_safe(j):
                try:
                    result = swap.recover(argv, retry_trial=False)
                except (UpdateError, OSError) as exc:
                    result = {"message": f"The update could not be put right ({exc})."}
                if result["message"]:
                    plan.lines.append(result["message"])
            else:
                plan.lines.append(JOURNAL_BAD if bad else REPAIR_BY_HAND)
    off = NO_CHECK_FLAG in argv or env.get(NO_CHECK_ENV) == "1" or \
        saved_mode(settings_path or home / "settings.json") == "off"
    if not off and not held and not set_aside and not journal.exists():
        pending = ready_update(home, version, env)
        if pending:
            v = pending["version"]
            if gate():
                plan.lines.append(GAME_LATER.format(v=v))
            elif launch.exists(upd / "new"):
                release_held()
                launch.start(upd / "new", [APPLY_FLAG, "--home", str(home), "--wait-pid", str(os.getpid()),
                                           "--", *argv])
                plan.lines.append(INSTALLING.format(v=v))
                plan.action = "exit"
                return plan
            else:                                   # its program went (antivirus?): fetched again later
                _unlink(upd / "pending.json")
                with contextlib.suppress(UpdateError, OSError):
                    _rmtree(upd / "new", home)
    if not journal.exists():
        state = _state_of(home)
        if state.get("cleanup") and not gate():
            cleanup(home)                           # with a game running it waits (the flag stays) for
                                                    # a start with none: deleting ~100 MB is disk work
        p = _read_json(upd / "pending.json")
        if p and not ready_update(home, version, env):
            _unlink(upd / "pending.json")           # stale: this version or older, failed, skipped or
                                                    # staged from another source
    return plan


def start_after(launch: Launch, home, args, result: dict) -> bool:
    """After a swap or a repair, make sure a race engineer opens (the start that handed over said it
    would). "installed": nothing more if the trial start from this run is up, else an ordinary start.
    "nothing" (no journal left to put right): an ordinary start. Anything else: the version now in the folder, with RACE_ENGINEER_UPDATE_HELD, so it runs as normal,
    says why, and does not hand over again (a busy port, a file in use, a damaged copy or a journal
    that cannot be put right would loop for ever). True if a race engineer is up or was started."""
    if result.get("outcome") == "installed" and result.get("running"):
        return True
    if not launch.exists(home):
        return False
    # "nothing" (no journal: another start put it right first) is no failure: an ordinary start too.
    env = child_env() if result.get("outcome") in ("installed", "nothing") else held_env(_held_value(result))
    try:
        launch.start(home, list(args), env=env)
    except OSError:
        return False
    return True


def _held_value(result: dict) -> str:
    """RACE_ENGINEER_UPDATE_HELD for the old version the apply program starts again: the line to show
    there (the apply program's own window closes), or "1"."""
    text = " ".join(str(result.get("message") or "").split())[:300]
    return text if text and text.isprintable() else "1"


def _held_line(held: str) -> str:
    text = " ".join(str(held).split())[:300]
    return HELD if text in ("", "1") or not text.isprintable() else text


def mark_started(home, version: str, env=None) -> bool:
    """On a trial start (RACE_ENGINEER_TRIAL=1), write update\\started.json: the new version is up.
    Call once the port is bound, App.start() has run and one poll-loop pass is done. From then on
    this is an ordinary run: the marker is taken out of this process's environment."""
    real = env is None
    env = os.environ if env is None else env
    if env.get(TRIAL_ENV) != "1":
        return False
    try:
        _write_json(Path(home) / UPDATE / "started.json",
                    {"version": version, "pid": os.getpid(), "at": time.time()})
    except OSError:
        return False
    if real:
        os.environ.pop(TRIAL_ENV, None)
    return True


def parse_apply_args(argv) -> dict:
    """--apply-update [--go-back | --recover] --home H [--wait-pid N] -- <the original arguments>"""
    argv = list(argv)
    rest: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, rest = argv[:i], argv[i + 1:]
    out = {"kind": "update", "home": None, "pid": 0, "args": rest}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == APPLY_FLAG:
            pass
        elif a == "--go-back":
            out["kind"] = "go-back"
        elif a == "--recover":
            out["kind"] = "recover"
        elif a == "--home" and i + 1 < len(argv):
            out["home"] = argv[i + 1]
            i += 1
        elif a == "--wait-pid" and i + 1 < len(argv):
            try:
                out["pid"] = int(argv[i + 1])
            except ValueError:
                pass
            i += 1
        i += 1
    return out


def apply_main(argv, *, exe=None, version: str = "", launch: Launch | None = None, say=print,
               wait_old: float = WAIT_OLD, swap_options: dict | None = None, pause=None) -> int:
    """RaceEngineer.exe --apply-update: runs from update\\new (or update\\previous for Go back), never
    from the folder it changes. Waits for the old copy to close, swaps, tries the new version, and
    starts the old one again if anything went wrong. A race engineer always opens at the end if one
    can: the start that handed over said so. If none can, `pause` (run.py: "Press Enter") keeps this
    window open so the last line can be read."""
    launch = launch or Launch()
    opts = parse_apply_args(argv)
    if not opts["home"]:
        say("--apply-update needs --home.")
        return 2
    home = Path(os.path.abspath(opts["home"]))
    here = Path(os.path.abspath(Path(exe or sys.executable).parent))
    allowed = {os.path.normcase(str(home / UPDATE / "new")), os.path.normcase(str(home / UPDATE / "previous"))}
    if os.path.normcase(str(here)) not in allowed:
        say("The updater only runs from the race engineer's update folder.")
        return 2
    if install_kind(home, True) != "packaged":
        say("This folder is not a downloaded race engineer, so the updater leaves it alone.")
        return 2
    if opts["pid"]:
        wait_pid(opts["pid"], wait_old)
    lock = FolderLock(home)
    if not lock.wait_free(wait_old):
        line = "Another race engineer from this folder is still running, so the update goes in next time."
        say(line)
        lock.release()
        if launch.exists(home) and opts["kind"] != "recover":
            launch.start(home, opts["args"], env=held_env(line))
        return 1
    swap = Swap(home, launch=launch, say=say, **(swap_options or {}))
    try:
        if opts["kind"] == "recover":
            result = swap.recover(opts["args"])
        else:
            result = swap.apply(opts["kind"], opts["args"])
    except Exception as exc:                        # put it right, whatever went wrong
        say(f"The update went wrong ({exc}). Putting the version before back.")
        try:
            result = swap.recover(opts["args"], retry_trial=False)
        except Exception as exc2:
            result = {"outcome": "stuck", "message": f"The update could not be put right ({exc2})."}
    lock.release()
    if result.get("message"):
        say(result["message"])
    if not start_after(launch, home, opts["args"], result) and pause is not None:
        pause()
    return 0 if result["outcome"] in ("installed", "nothing") else 1


# -- the Updater thread, for the app and /api/update ---------------------------------------------------------------

def issue_url(version: str, old: str, reason: str) -> str:
    """A GitHub issue form filled in with what went wrong. The driver reads it and sends it."""
    from urllib.parse import urlencode
    title = f"{version} did not start ({reason})"[:120]
    body = (f"Race engineer {version} did not start on my PC, so it went back to {old}.\n\n"
            f"Reason: {reason}\n\nWhat else I saw:\n")
    return f"{ISSUES_URL}?{urlencode({'title': title, 'body': body})}"


class Updater:
    """Checks, fetches and readies updates in a background thread; status() and the actions are what
    /api/update shows and does. Mode "auto" fetches by itself (packaged app only), "tell" only says,
    "off" does nothing. Nothing at all happens while a game runs."""

    def __init__(self, home, version: str, *, frozen: bool, argv=(), settings_path=None, live_game=None,
                 gate=None, no_check: bool = False, env=None, launch: Launch | None = None, opener=None,
                 clock=time.time, sleep=time.sleep, say=print, exit_app=None, background: bool = True,
                 rate: float | None = RATE, tick_every: float = 60.0, first_wait: float = 20.0):
        self.home = Path(home)
        self.upd = self.home / UPDATE
        self.version = version
        self.frozen = frozen
        self.kind = install_kind(self.home, frozen)
        self.argv = list(argv)
        self.env = os.environ if env is None else env
        self.settings_path = Path(settings_path) if settings_path else self.home / "settings.json"
        self.source = update_source(self.env)
        self.gate = gate or (lambda: game_running(live_game))
        self.no_check = no_check or NO_CHECK_FLAG in self.argv or self.env.get(NO_CHECK_ENV) == "1"
        # Started by the download's start window: the window's own Updater (which holds the folder)
        # fetches and installs; this one only checks and says what the state is.
        self.by_window = self.kind == "packaged" and self.env.get(WINDOW_ENV) == "1"
        self.launch = launch or Launch()
        self.opener = opener
        self.clock, self.sleep, self.say, self.exit_app = clock, sleep, say, exit_app
        self.background, self.rate = background, rate
        self.tick_every, self.first_wait = tick_every, first_wait
        self._lock = threading.RLock()
        self._busy: str | None = None
        self._progress: tuple[int, int] | None = None
        self._problem: str | None = None
        self._paused = False
        self._want_fetch = False
        self._want_check = False
        self._told: set[str] = set()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._memory: dict = {}                     # from source: the check state, never written to disk

    # -- state --
    def _state(self) -> dict:
        """update\\state.json. From source (or a git checkout) it is kept in memory only: the updater
        writes nothing into a source folder, so a source run checks once each time it starts."""
        if self.kind != "packaged":
            return json.loads(json.dumps(self._memory))
        return _read_json(self.upd / "state.json") or {}

    def _save(self, state: dict) -> None:
        if self.kind != "packaged":
            self._memory = json.loads(json.dumps(state))
            return
        _write_json(self.upd / "state.json", state)

    def _ready(self, *, discard: bool = False) -> dict | None:
        """The ready update (see ready_update), only while its program is still in update\\new. With
        discard, one whose program went (antivirus) is thrown away so the next fetch starts clean."""
        if self.kind != "packaged":
            return None
        ready = ready_update(self.home, self.version, self.env)
        if ready and not self.launch.exists(self.upd / "new"):
            if discard:
                self._discard_ready()
            return None
        return ready

    def _latest(self, state: dict | None = None) -> Manifest | None:
        state = self._state() if state is None else state
        raw = state.get("manifest")
        if not isinstance(raw, dict) or (state.get("manifest_from") or "github") != self.source.key:
            return None
        try:
            return parse_manifest(json.dumps(raw).encode("utf-8"), test=self.source.test)
        except ManifestError:
            return None

    def mode(self) -> str:
        if self.no_check or self.kind == "copy":
            return "off"
        mode = saved_mode(self.settings_path)
        if self.kind == "source" and mode == "auto":
            return "tell"
        return mode

    def latest(self) -> str | None:
        """The version latest.json named at the last good check (read from state.json: no network, no
        game gate)."""
        m = self._latest()
        return m.version if m else None

    def show_card(self) -> bool:
        """The one-time "Updates are on" card: not once a choice is made, nor when settings.json already
        says "tell" or "off" (written by hand), as updates are not on then."""
        saved = load_update_settings(self.settings_path)
        return self.kind == "packaged" and not self.no_check and not saved.get("card_done") and \
            saved.get("mode") not in ("tell", "off")

    def offer(self, m: Manifest | None, state: dict | None = None) -> str:
        """"none", "up_to_date", "available", "manual", "skipped" or "failed" for the latest version."""
        if m is None:
            return "none"
        state = self._state() if state is None else state
        if not is_newer(m.version, self.version) or m.version in m.blocked:
            return "up_to_date"
        if m.version in (state.get("failed") or {}):
            return "failed"
        if m.version in (state.get("skipped") or []):
            return "skipped"
        if m.manual_only:
            return "manual"
        return "available"

    def _journal(self) -> bool:
        return (self.upd / "journal.json").exists()

    # -- check --
    def due(self, state: dict, now: float) -> bool:
        nxt = state.get("next_check")
        if not isinstance(nxt, (int, float)):
            return True
        return now >= nxt or nxt > now + CHECK_EVERY + 3600     # the clock went back: check

    def check(self, *, force: bool = False) -> str:
        """Fetch and check latest.json if it is time (24 h after a good check; 1 h, 6 h, then 24 h
        after a failed one), or now with force. Returns the offer."""
        with self._lock:
            if self._busy:
                return "busy"
            if self.kind == "copy" or (self.mode() == "off" and not force) or self._journal():
                return "off"
            if self.gate():
                self._paused = True
                return "paused"
            self._paused = False
            state = self._state()
            now = self.clock()
            if not force and not self.due(state, now):
                return self.offer(self._latest(state), state)
            self._busy = "checking"
        try:
            raw = fetch_manifest(self.source, self.opener, self.version)
            m = parse_manifest(raw, test=self.source.test)
        except (UpdateError, OSError, http.client.HTTPException, ValueError) as exc:
            with self._lock:
                state = self._state()
                errors = int(state.get("errors", 0) or 0) + 1
                state.update(errors=errors, last_try=now, last_error=_short(exc),
                             next_check=now + BACK_OFF[min(errors, len(BACK_OFF)) - 1])
                self._save(state)
                self._busy = None
            return "error"
        with self._lock:
            state = self._state()
            state.update(errors=0, last_try=now, last_check=now, next_check=now + CHECK_EVERY, manifest=m.raw,
                         manifest_from=self.source.key)
            state.pop("last_error", None)
            notes = state.get("notes") if isinstance(state.get("notes"), dict) else {}
            if is_newer(m.version, self.version):
                notes[m.version] = list(m.notes)
            state["notes"] = {v: n for v, n in notes.items() if is_newer(v, self.version)}
            self._save(state)
            pending = _read_json(self.upd / "pending.json")
            if pending and pending.get("version") in m.blocked:
                self._discard_ready()
            self._busy = None
            return self.offer(m, state)

    # -- fetch: download, unpack, self-test, pending.json --
    def fetch(self, *, by_driver: bool = False) -> bool:
        """Download, check and unpack the latest version, self-test it, then write pending.json. Only for
        the packaged app, only with no game running. True once it is ready."""
        with self._lock:
            if self._busy or self.kind != "packaged" or self.by_window or self._journal():
                return False
            state = self._state()
            m = self._latest(state)
            if self.offer(m, state) != "available":
                return False
            ready = self._ready(discard=True)
            if ready and ready.get("version") == m.version:
                return True
            hold = state.get("self_test_failed") or {}
            if not by_driver and hold.get("version") == m.version and self.clock() - hold.get("at", 0) < SELF_TEST_HOLD:
                return False
            if not by_driver and self._fetch_held(state, m.version):
                return False
            if self.gate():
                self._paused = True
                return False
            self._paused = False
            self._busy = "downloading"
            self._problem = None
        try:
            with background_mode(self.background):
                return self._fetch(m)
        except Paused:
            self._paused = True
            return False
        except UpdateError as exc:
            self._problem = str(exc)
            self._fetch_failed(m.version, short=str(exc) == STOPPED or str(exc).startswith("Could not download"))
            return False
        except OSError as exc:
            self._problem = f"The update could not be saved ({exc.strerror or exc})."
            self._fetch_failed(m.version, short=False)
            return False
        finally:
            self._busy = None
            self._progress = None

    def _fetch_held(self, state: dict, version: str) -> bool:
        """A fetch of this version failed a short while ago: wait (no retry loop). Download skips it."""
        f = state.get("fetch_failed")
        if not isinstance(f, dict) or f.get("version") != version or not isinstance(f.get("next"), (int, float)):
            return False
        now = self.clock()
        return now < f["next"] <= now + CHECK_EVERY + 3600     # the clock went back: try

    def _fetch_failed(self, version: str, *, short: bool) -> None:
        """Back off after a failed fetch: a download cut off carries on after 5 min, then 20, 80 and so
        on up to a day; anything else (damaged, not found, refused, no room) after 1 h, 6 h, then 24 h."""
        with self._lock:
            state = self._state()
            f = state.get("fetch_failed")
            count = int(f.get("count", 0) or 0) if isinstance(f, dict) and f.get("version") == version else 0
            count += 1
            wait = min(FETCH_SHORT * 4 ** (count - 1), CHECK_EVERY) if short else \
                BACK_OFF[min(count, len(BACK_OFF)) - 1]
            state["fetch_failed"] = {"version": version, "count": count, "next": self.clock() + wait}
            self._save(state)

    def _fetch(self, m: Manifest) -> bool:
        old = read_files(self.home)
        if old is None:
            raise UpdateError("This folder has no files.txt, so it cannot be updated.")
        old_entries = old[0]
        reuse = voice_reusable(self.home, m, old_entries)
        assets = [m.app] + ([m.voice] if m.voice is not None and not reuse else [])
        installed = sum(e.size for e in old_entries)
        need = sum(a.size for a in assets) * 2 + installed + 64 * 1024 * 1024
        longest = max(len(e.path) for e in old_entries) + 16
        problem = folder_problem(self.home, need, longest)
        if problem:
            raise UpdateError(problem)
        folder = self.upd / "download"
        folder.mkdir(parents=True, exist_ok=True)
        names = {a.name for a in assets} | {a.name + ".part" for a in assets}
        for p in folder.iterdir():                  # zips of versions no longer wanted
            if p.name not in names and p.is_file():
                _unlink(p)
        total = sum(a.size for a in assets)
        zips = []
        before = 0
        for a in assets:
            def progress(done, _size, base=before):
                self._progress = (base + done, total)
            zips.append(download(a, self.source.asset_url(m.version, a.name), folder, test=self.source.test,
                                 opener=self.opener, gate=self.gate, stop=self._stop, rate=self.rate,
                                 progress=progress, agent=self.version))
            before += a.size
        if self.gate():
            raise Paused("Paused: a game is running")
        self._busy = "unpacking"
        entries = unpack(self.home, zips, old_entries=old_entries, reuse_voice=reuse, version=m.version,
                         gate=self.gate)
        clash = conflicts(self.home, old_entries, entries)
        problem = folder_problem(self.home, 0, max(len(e.path) for e in entries) + 16)
        if clash or problem:
            _rmtree(self.upd / "new", self.home)
            raise UpdateError(problem or IN_THE_WAY.format(name=clash[0], v=m.version))
        if self.gate():
            raise Paused("Paused: a game is running")
        self._busy = "testing"
        new = self.upd / "new"
        code, _out = (self.launch.run(new, [SELF_TEST_FLAG], timeout=SELF_TEST_WAIT, idle=True)
                      if self.launch.exists(new) else (None, "missing"))
        if code != 0:
            with contextlib.suppress(UpdateError, OSError):
                _rmtree(new, self.home)
            with self._lock:
                state = self._state()
                state["self_test_failed"] = {"version": m.version, "at": self.clock()}
                self._save(state)
            raise UpdateError(AV_BLOCKED.format(old=self.version))
        game = self.gate()                          # a game may have started during the self-test
        with self._lock:
            state = self._state()
            state.pop("self_test_failed", None)
            state.pop("fetch_failed", None)
            self._save(state)
            _write_json(self.upd / "pending.json",
                        {"version": m.version, "from": self.version, "at": self.clock(), "voice_reused": reuse,
                         "notes": list(m.notes), "source": self.source.key})
        if game:
            self._paused = True                     # the line waits for a tick with no game running
        elif m.version not in self._told:
            self._told.add(m.version)
            self.say(READY_LINE.format(v=m.version))
        return True

    def _discard_ready(self) -> None:
        if self.kind != "packaged":
            return                                  # never anything to throw away in a source folder
        _unlink(self.upd / "pending.json")
        with contextlib.suppress(UpdateError, OSError):
            _rmtree(self.upd / "new", self.home)

    # -- the thread --
    def tick(self) -> None:
        """One pass of the background thread."""
        if self.kind == "copy" or self._journal():
            return
        mode = self.mode()
        force, self._want_check = self._want_check, False
        if mode == "off" and not force:
            return
        if self.gate():
            self._paused = True
            return
        self._paused = False
        if self.by_window:                          # the start window's Updater fetches and tells
            if force:
                self.check(force=True)
            return
        offer = self.check(force=force)
        if offer not in ("available", "manual"):
            return
        m = self._latest()
        if m is None:
            return
        ready = self._ready(discard=True)
        if ready:
            if ready["version"] not in self._told:
                self._told.add(ready["version"])
                self.say(READY_LINE.format(v=ready["version"]))
            return
        if offer == "available" and self.kind == "packaged" and (mode == "auto" or self._want_fetch):
            by_driver, self._want_fetch = self._want_fetch, False
            self.fetch(by_driver=by_driver)
            return
        if m.version not in self._told and not self.gate():
            self._told.add(m.version)
            if self.kind == "source":
                self.say(OUT_SOURCE.format(v=m.version))
            elif offer == "manual":
                self.say(MANUAL.format(v=m.version))
            else:
                self.say(OUT_TELL.format(v=m.version))

    def _loop(self) -> None:
        if self._stop.wait(self.first_wait):
            return
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:                 # the updater must never stop the race engineer
                self._problem = f"Update problem: {_short(exc)}"
                self._busy = None
            self._wake.wait(self.tick_every)
            self._wake.clear()

    def start(self) -> None:
        if self._thread is None and self.kind != "copy":
            self._thread = threading.Thread(target=self._loop, name="updater", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    # -- actions (the Updates buttons on /setup, loopback only, the server checks; and the start window's) --
    def check_now(self) -> tuple[bool, str]:
        if self.kind == "copy":
            return False, "Updates are off for this copy."
        if self.gate():
            return False, CLOSE_GAME
        self._want_check = True
        self._wake.set()
        return True, "Checking for a new version."

    def download(self) -> tuple[bool, str]:
        if self.kind != "packaged":
            return False, "Updates are fetched only by the downloaded race engineer."
        if self.by_window:
            return False, BY_WINDOW
        m = self._latest()
        offer = self.offer(m)
        if offer == "manual":
            return False, MANUAL.format(v=m.version)
        if offer != "available":
            return False, "There is nothing new to download."
        if self.gate():
            return False, CLOSE_GAME
        self._want_fetch = True
        self._wake.set()
        return True, f"Downloading {m.version}."

    def install_now(self) -> tuple[bool, str]:
        """Hand over to update\\new\\RaceEngineer.exe --apply-update, then close this race engineer
        (exit_app). Refused while a game runs."""
        if self.kind != "packaged":
            return False, "Updates go in only in the downloaded race engineer."
        if self.by_window:
            return False, BY_WINDOW
        pending = self._ready(discard=True)
        if not pending:
            return False, "Nothing is ready to install."
        if self.gate():
            return False, CLOSE_GAME
        if self._journal() or self._busy:
            return False, "The updater is busy. Try again in a minute."
        return self._hand_over(self.upd / "new", [], INSTALLING.format(v=pending["version"]))

    def go_back(self) -> tuple[bool, str]:
        """Back to the version in update\\previous (it starts from there and swaps)."""
        if self.by_window:
            return False, BY_WINDOW
        prev = self.previous()
        if not prev:
            return False, "There is no version to go back to."
        if self.gate():
            return False, CLOSE_GAME
        if self._journal() or self._busy:
            return False, "The updater is busy. Try again in a minute."
        return self._hand_over(self.upd / "previous", ["--go-back"], GOING_BACK.format(v=prev))

    def _hand_over(self, folder: Path, extra: list[str], message: str) -> tuple[bool, str]:
        release_held()
        try:
            self.launch.start(folder, [APPLY_FLAG, *extra, "--home", str(self.home), "--wait-pid",
                                       str(os.getpid()), "--", *self.argv])
        except OSError as exc:
            _hold(FolderLock(self.home))
            return False, f"The update could not be started ({exc.strerror or exc})."
        self.say(message)
        if self.exit_app is not None:
            threading.Timer(1.0, self.exit_app).start()
        return True, message

    def skip(self, version: str | None = None) -> tuple[bool, str]:
        """Not this one: never offered again (the next version is)."""
        with self._lock:
            state = self._state()
            m = self._latest(state)
            v = version or (m.version if m else None)
            if not valid_version(v, test=True):
                return False, "There is nothing to skip."
            skipped = state.setdefault("skipped", [])
            if v not in skipped:
                skipped.append(v)
            self._save(state)
            pending = _read_json(self.upd / "pending.json")
            if pending and pending.get("version") == v:
                self._discard_ready()
        return True, f"{v} skipped. You will be told about the next one."

    def set_mode(self, mode: str) -> tuple[bool, str]:
        if mode not in MODES:
            return False, "Not an update choice."
        save_update_settings(self.settings_path, mode=mode, card_done=True)
        self._wake.set()
        return True, {"auto": "New versions are fetched for you.", "tell": "You will be told about new versions.",
                      "off": "Update checks are off."}[mode]

    def card(self, choice: str) -> tuple[bool, str]:
        """The first-run card: "keep" (fetch for me), "tell" (just tell me) or "off" (never check)."""
        if choice not in CARD_CHOICES:
            return False, "Not a choice."
        return self.set_mode(CARD_CHOICES[choice])

    def dismiss(self, card: str) -> tuple[bool, str]:
        """Close the one-time "updated", "rolled_back" or "went_back" card."""
        if card not in ("updated", "rolled_back", "went_back"):
            return False, "Not a card."
        with self._lock:
            state = self._state()
            if state.pop(card, None) is not None:
                self._save(state)
        return True, ""

    def previous(self) -> str | None:
        """The version Go back returns to, or None."""
        if self.kind != "packaged":
            return None
        prev = self._state().get("previous")
        folder = self.upd / "previous"
        got = read_files(folder)
        if not prev or got is None or got[1] != prev or not self.launch.exists(folder):
            return None
        return prev

    # -- status for /api/update --
    def status(self) -> dict:
        state = self._state()
        mode = self.mode()
        m = self._latest(state)
        offer = self.offer(m, state)
        ready = self._ready()
        try:
            game = bool(self.gate())
        except Exception:
            game = bool(self._paused)
        busy, progress = self._busy, self._progress
        latest = m.version if m else None
        if mode == "off":
            phase, line = "off", "Update checks are off."
        elif busy == "checking":
            phase, line = "checking", "Checking for a new version."
        elif busy == "downloading" and progress:
            done, total = progress
            phase, line = "downloading", f"Downloading {latest}: {done // 1048576} of {max(1, total // 1048576)} MB"
        elif busy in ("downloading", "unpacking", "testing"):
            phase, line = busy, f"Checking {latest}."
        elif ready:
            phase, line = "ready", f"{ready['version']} is ready: used next time you start."
        elif self._problem and offer == "available":
            phase, line = "problem", self._problem
        elif state.get("errors") and not m:
            phase, line = "error", "Could not check (no internet?)"
        elif offer == "available":
            phase = "available"
            line = OUT_SOURCE.format(v=latest) if self.kind == "source" else f"{latest} is out."
        elif offer == "manual":
            phase, line = "manual", MANUAL.format(v=latest)
        elif offer in ("up_to_date", "skipped", "failed"):
            phase, line = "up_to_date", "Up to date"
        elif state.get("errors"):
            phase, line = "error", "Could not check (no internet?)"
        else:
            phase, line = "idle", "Not checked yet."
        if self.by_window and phase == "ready":      # it goes in when the start window next opens
            line = BY_WINDOW_READY.format(v=ready["version"])
        elif self.by_window and phase == "available":
            line = BY_WINDOW_OUT.format(v=latest)
        notes = state.get("notes") if isinstance(state.get("notes"), dict) else {}
        failed = state.get("failed") if isinstance(state.get("failed"), dict) else {}
        shown = sorted((v for v in notes if is_newer(v, self.version) and v not in failed), key=parse_version,
                       reverse=True)      # never "What's new" for a version that did not start here
        rolled = state.get("rolled_back")
        if isinstance(rolled, dict):
            rolled = {**rolled, "issue_url": issue_url(rolled.get("version", "?"), rolled.get("from", "?"),
                                                       rolled.get("reason", "?"))}
        prev = self.previous()
        packaged = self.kind == "packaged" and not self.by_window   # by_window: the window does these
        idle = busy is None
        return {
            "version": self.version, "kind": self.kind, "mode": mode, "card": self.show_card(),
            "by_window": self.by_window,
            "card_text": CARD_TEXT if self.show_card() else None,
            "state": phase, "line": line, "latest": latest,
            "ready": ready["version"] if ready else None,
            "progress": {"done": progress[0], "total": progress[1]} if progress else None,
            "notes": [{"version": v, "notes": notes[v]} for v in shown],
            "notes_url": self.source.notes_url(latest) if latest else None,
            "previous": prev, "checked_at": state.get("last_check"),
            "updated": state.get("updated"), "rolled_back": rolled, "went_back": state.get("went_back"),
            "game": game, "test_source": self.source.test, "source_note": self.source.note or None,
            "can": {"download": packaged and idle and offer == "available" and not ready,
                    "install": packaged and idle and bool(ready),
                    "skip": idle and (offer in ("available", "manual") or bool(ready)),
                    "check": idle and self.kind != "copy",
                    "go_back": packaged and idle and bool(prev)},
        }


def _short(exc: BaseException) -> str:
    if isinstance(exc, UpdateError):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return "no connection"
    return exc.__class__.__name__
