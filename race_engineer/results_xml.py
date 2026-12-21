"""Le Mans Ultimate's own results file, read (never written) after each race: every car's stops
measured from it, and the live stop verdicts (stopwatch.py) checked against it.

LMU writes one XML file per session into its UserData\\Log\\Results folder ("2026_12_16_20_15_38-41R1.xml"
for a race). This module only ever reads that folder.

Finding the folder (find_folder), in order:
  1. the `lmu_results_dir` setting (settings.json; the start window and the Setup page set it): the
     Results folder itself, or the game's own folder;
  2. the running "Le Mans Ultimate.exe" (its path asked for with the smallest Windows right,
     PROCESS_QUERY_LIMITED_INFORMATION), plus UserData\\Log\\Results;
  3. Steam's libraries (the registry, read only, and libraryfolders.vdf): the library whose Results
     folder holds race files ("...R1.xml"). A PC can have two LMU folders (one may hold only a Plugins
     folder), so the first one found is not good enough.
The path stays in settings.json (a folder found automatically is kept in memory only); the screens
and the API say only "found" or "not found", and how.

The pending list (Watcher, logs\\pending-results.json). At a race's end (the flag + 60 s, a move to
another session, or the game gone) the App adds an entry: the lap log's stamp, the track, the class,
the session's start (wall clock), the race's length, the player's lap times and the stops file's
name. A low-priority thread looks at the list every CHECK_EVERY_S while no session is live AND no game
runs (menus too: the owner's rule), at every app start, and on check(force) (Review's Check now, to
come). An entry expires after KEEP_S (7 days) with "Results file not found". Only files written from
FILE_AFTER_S before the session began to RACE_SLACK_S after the race's end, or after the entry's
latest update if that is later, are looked at (LMU writes the file as the session ends; a paused
offline race ends later than its start and length say). Each file is tried once per entry while its size and time stay the
same (a file that cannot be read, for any reason, too), so a pass costs a folder listing. A race
checked or given up on is remembered (`done`, DONE_KEEP_S) and never added again.

Reading safely (read_results):
  - only a file whose last change is STEADY_S old, and whose size did not change while it was read;
  - nothing over MAX_BYTES (the largest real one is 6.3 MB);
  - every real file starts with rFactor's own internal DTD (<!DOCTYPE rF [<!ENTITY rFEnt "rFactor
    Entity">]>): exactly that is taken out first; any other DOCTYPE or ENTITY anywhere is refused,
    and the parser (expat with a tree builder of our own: no DTD, no entity declarations, no outside
    entities, parameter entities never parsed) refuses one again;
  - a parse error (a file cut short, or the odd one with junk after its last tag, which is cut off)
    means "not readable": tried again when the file changes or the app restarts;
  - the chat, the per-second scoring, the sector and the track-limits lines are dropped as the file is
    read. Names (drivers, teams) are used only while reading, to tie the stream's lines to cars by
    name, and are never kept: parse() returns none.

Matching the race (match): lap times decide, lap by lap. MATCH_SHARE or more of the player's logged
laps (at least MIN_LAPS) within LAP_MATCH_S of the same car's lap of the same number (one offset of
-1, 0 or +1 per car), with every other car well below (OTHER_SHARE); a time the file left out and
worked out from the next lap's start is never matched; the track (TrackVenue or TrackCourse,
normalised) equal to the live one when both are known; a session start within START_TIE_S breaks a
tie. Online every car says isPlayer 1, so the matched car is marked the player's. Other cars are paired with the live ones by car number (and class when two
share one), else by the slot ids the stream names.

What is taken, per car per stop (extract). Known file facts: a lap's `et` is its start; fuel, ve
(virtual energy) and the tyre wear (twfl..twrr, 1 = new) are end-of-lap readings, all four at 0.000
meaning not recorded; the lap with pit="1" is the in-lap (the lap the car turned into the pit lane
on); a lap written "--.----" has its time from the next lap's start; `Pitstops` is unreliable;
ClientFuelVisible 2 leaves out fuel, energy and wear.
  - a local reference lap: the median of up to 3 clean laps before the in-lap and 3 after the out-lap
    (fuel, tyre and track changes cancel out), else the car's race median;
  - the whole field slow (yellow_windows): Le Mans Ultimate has no full-course yellow of its own
    and the files carry no marker, so this is measured, never read from a flag: a span where the
    field's median lap is over FCY_RATIO x each car's own median (a league running its own
    full-course yellow by hand, a pile-up everyone slowed for). A stop whose in-lap or out-lap
    touches one is marked ("fcy") and kept out of the lane and total-loss samples (rain can look
    the same: the safe way round);
  - the time lost: in-lap + out-lap - 2 x the reference (box before or after the line alike);
  - the fill: fuel at the end of the out-lap - fuel at the end of the lap before the in-lap + 2 x
    the car's median used a lap (two laps were driven between the readings); energy likewise;
  - tyres per wheel: wear after (the best of the in-lap's and the out-lap's readings) over the wear
    before by more than stopwatch.WEAR_RISE (0.005), or the compound changed;
  - a driver swap (a <Swap> starting on the out-lap or the lap after, with another name than the
    last; or a DriverChange line in the stop's time), a penalty served (a "served" line in the stop's
    time; its kind and seconds from the "received" line), contacts since the car's last stop, a
    garage visit (over GARAGE_LOSS_S lost) or retirement (no out-lap), and a second visit (two
    pit laps in a row: their loss is not split, so neither has one). A first lap flagged with no
    time written is a start from the pit lane, not a stop, unless a penalty was served before the
    end of lap 2.
In the owner's 119 race files (read only, December 2026): 4,136 stops, all 119 files read (the one
with junk after its last tag too), 5,614 lap times missing from the files worked out from the next
lap's start; matched lap by lap, every car with 50 or more laps found itself in its own file (766 of
766; 9 of 1,601 shorter ones did not), the next car at most 0.4; each of the 4 real race lap logs
(18, 23, 24 and 75 laps) matched one file only, every logged lap, the next car at most 0.04; no field
span reached FCY_RATIO (the slowest was 1.13 x the field's medians).

The check (check): each live stop (the stops file) is paired with the file's stop of the same car
within one lap. Per stop: tyres, fill, swap, penalty and compound agreed, differed (and how) or not
known (a penalty seen on both sides agrees unless both kinds are known and differ); the pit lane
sample (the file's total loss - the live stand). With fuel hidden in the file (ClientFuelVisible 2)
the fill and the wear-based tyre count are not known; the stop laps, the time lost, the compounds,
driver changes and penalties are still compared. The result goes to
logs\\<track>\\<stamp>-results.json (no names, no paths), a "check" line is added to the race's stops
file, and a short summary is kept for state["stops"]["check"]. The stand book then learns from the
race (pitbook.py, through Watcher's `learn`): `samples` (per class: loss, lane, fill, tyres, swap,
repair, drive_through) is shaped for it.

Standard library only.
"""
from __future__ import annotations

import json
import math
import os
import re
import statistics
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.parsers import expat

from .stopwatch import NO_FILL, WEAR_RISE, WHEELS

SETTING = "lmu_results_dir"                 # settings.json: the Results folder set by hand
RESULTS_PARTS = ("UserData", "Log", "Results")
GAME_EXE = "le mans ultimate.exe"
GAME_FOLDER = "Le Mans Ultimate"
PENDING_NAME = "pending-results.json"
RACE_FILE = re.compile(r"^[\w\-]{1,80}R\d{1,2}\.xml$", re.I)   # a race session's file ("...-41R1.xml")
STAMP = re.compile(r"^[0-9]{8}-[0-9]{6}\Z")
STOPS_NAME = re.compile(r"^[0-9]{8}-[0-9]{6}-stops\.jsonl\Z")      # a race's stops file (stopwatch.py), by name only

MAX_BYTES = 64 * 1024 * 1024    # a bigger file is refused (the largest real one is 6.3 MB)
STEADY_S = 3.0                  # a file changed in the last this many seconds may still be being written
KEEP_S = 7 * 86400.0            # a race waits this long for its results file (the owner's choice)
CHECK_EVERY_S = 10.0            # the pending list is looked at this often (no session live, no game running)
FOLDER_EVERY_S = 300.0          # the folder is looked for again this often when not found
LAP_MATCH_S = 0.01              # a logged lap and the file's lap of the same number this close: the same lap
LAP_OFFSETS = (0, -1, 1)        # the file's lap numbers may be one off the log's (one offset per car)
MATCH_SHARE = 0.8               # ... this share of the logged laps: the player's car in this file
OTHER_SHARE = 0.4               # ... and every other car at most this share (well below)
MIN_LAPS = 5                    # fewer logged laps than this: no match is tried
START_TIE_S = 15 * 60.0         # session starts this close: the tie-breaker
FILE_AFTER_S = 120.0            # a file written more than this before the session began is not its file
RACE_SLACK_S = 6 * 3600.0       # ... nor one written more than this after the race's end (pauses, the results screen)
DONE_KEEP_S = KEEP_S + 86400.0  # a race checked (or given up on) is remembered this long, never added again
REPAIR_EXCESS_S = 60.0          # a stop after contact losing this much over its class's median: a repair
FCY_RATIO = 1.15                # the field's laps this much over their own medians: the whole field slowed
FCY_MIN_LAPS = 3                # ... with at least this many laps in the span
CLEAN_RATIO = 1.10              # a lap over this x the car's median is not clean (a spin, an off, traffic)
REF_LAPS = 3                    # clean laps either side of a stop for its local reference
GARAGE_LOSS_S = 300.0           # a stop losing more than this: a garage visit
FILE_VERSION = 1

_RF_DTD = re.compile(rb'<!DOCTYPE\s+rF\s*\[\s*<!ENTITY\s+rFEnt\s+"rFactor Entity"\s*>\s*\]\s*>')
_HOSTILE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)", re.I)
_END_TAG = b"</rFactorXML>"
_DROP = {"ChatMessage", "Score", "TrackLimits", "Sector"}     # dropped as read (chat, per-second lines)
_COMPOUND = re.compile(r"^\s*\d+\s*,\s*")
_CONTACT = re.compile(r"^(.*?)\((\d+)\) reported contact \((\d+(?:\.\d+)?)\)(?: with another vehicle (.*?)\((\d+)\))?")
_PEN_TEXT = re.compile(r"\b(received|served)\b.*?\b(Drive Thru|Drive Through|Stop/Go|Stop and Go|Time)\b penalty"
                       r"(?:, (\d+(?:\.\d+)?)s)?", re.I)
_PEN_KINDS = {"drive thru": "drive-through", "drive through": "drive-through", "stop/go": "stop-go",
              "stop and go": "stop-go", "time": "time"}
_DC = re.compile(r'Slot=(\d+)\s+Vehicle="([^"]*)"')


class NotReady(Exception):
    """The file cannot be read yet (still being written, cut short, malformed): try again later."""


class Refused(Exception):
    """The file is never read (too big, or a DTD or entity other than rFactor's own)."""


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _r(v, nd: int = 1):
    return None if v is None else round(v, nd)


def _norm(name) -> str:
    """A track name to compare: lower case, letters and digits only."""
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


def slug(name: str) -> str:
    """The track's log folder name (as Engineer's _slug)."""
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in str(name)).strip("-") or "unknown-track"


# -- the setting -----------------------------------------------------------------------------------

def _load(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def saved_dir(settings_path) -> str | None:
    """The Results folder set by hand (settings.json `lmu_results_dir`), or None."""
    if settings_path is None:
        return None
    v = _load(settings_path).get(SETTING)
    return v.strip() if isinstance(v, str) and v.strip() else None


def check_dir(text) -> Path | None:
    """A folder typed by hand: the Results folder itself, or the game's folder (its UserData\\Log\\Results
    is taken). None if it is not a folder (or not a sensible path)."""
    if not isinstance(text, str) or not text.strip() or len(text) > 400 or "\x00" in text:
        return None
    p = Path(text.strip().strip('"'))
    try:
        if p.joinpath(*RESULTS_PARTS).is_dir():
            return p.joinpath(*RESULTS_PARTS)
        if p.is_dir():
            return p
    except (OSError, ValueError):
        return None
    return None


def save_dir(settings_path, text: str | None) -> None:
    """Keep the folder set by hand (None or "": cleared, found automatically again). Every other
    setting is left as it was."""
    if settings_path is None:
        return
    path = Path(settings_path)
    data = _load(path)
    if text and str(text).strip():
        data[SETTING] = str(text).strip().strip('"')
    else:
        data.pop(SETTING, None)
    tmp = path.with_suffix(".results.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# -- finding the folder ----------------------------------------------------------------------------

def game_dirs() -> list[Path]:
    """The folders of the running Le Mans Ultimate.exe (its path asked for with the smallest right,
    PROCESS_QUERY_LIMITED_INFORMATION). Empty when it is not running, or off Windows."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class ENTRY(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                        ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)      # our own: no other module's types change
        k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ENTRY)]
        k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ENTRY)]
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p,
                                                 ctypes.POINTER(wintypes.DWORD)]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        snap = k.CreateToolhelp32Snapshot(0x2, 0)                # TH32CS_SNAPPROCESS
        if not snap or snap == ctypes.c_void_p(-1).value:
            return []
        pids = []
        try:
            e = ENTRY()
            e.dwSize = ctypes.sizeof(ENTRY)
            ok = k.Process32FirstW(snap, ctypes.byref(e))
            while ok:
                if e.szExeFile.lower() == GAME_EXE:
                    pids.append(int(e.th32ProcessID))
                ok = k.Process32NextW(snap, ctypes.byref(e))
        finally:
            k.CloseHandle(snap)
        out = []
        for pid in pids:
            h = k.OpenProcess(0x1000, False, pid)                # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                continue
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(len(buf))
                if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    out.append(Path(buf.value).parent)
            finally:
                k.CloseHandle(h)
        return out
    except (OSError, AttributeError, ValueError):
        return []


def steam_libraries() -> list[Path]:
    """Steam's library folders: Steam's own folder (the registry, read only) and every path in its
    steamapps\\libraryfolders.vdf. Empty off Windows or without Steam."""
    if sys.platform != "win32":
        return []
    roots: list[Path] = []
    try:
        import winreg
        for hive, key, value in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ) as h:
                    v, _ = winreg.QueryValueEx(h, value)
                if isinstance(v, str) and v:
                    roots.append(Path(v))
            except OSError:
                continue
    except ImportError:
        return []
    libs: list[Path] = []
    for root in roots:
        libs.append(root)
        try:
            text = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libs.append(Path(m.group(1).replace("\\\\", "\\")))
    seen, out = set(), []
    for p in libs:
        k = str(p).lower().rstrip("\\/")
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def _has_races(folder: Path) -> bool:
    try:
        return any(RACE_FILE.match(n) for n in os.listdir(folder))
    except OSError:
        return False


def find_folder(setting: str | None = None, *, exe_dirs=game_dirs, libraries=steam_libraries) -> tuple[Path | None, str | None]:
    """(the Results folder, how it was found: "setting", "game" or "steam"), or (None, None)."""
    if setting:
        p = check_dir(setting)
        if p is not None:
            return p, "setting"
    for d in exe_dirs() or []:
        p = Path(d).joinpath(*RESULTS_PARTS)
        if p.is_dir():
            return p, "game"
    found = []
    for lib in libraries() or []:
        p = Path(lib).joinpath("steamapps", "common", GAME_FOLDER, *RESULTS_PARTS)
        try:
            if p.is_dir():
                found.append(p)
        except OSError:
            continue
    with_races = [p for p in found if _has_races(p)]
    if with_races:
        return with_races[0], "steam"
    return (found[0], "steam") if found else (None, None)


# -- reading safely --------------------------------------------------------------------------------

def read_results(path, now: float | None = None) -> ET.Element:
    """The file's XML, read safely (see the module notes). Raises NotReady or Refused."""
    path = Path(path)
    now = time.time() if now is None else now
    try:
        st = path.stat()
    except OSError as exc:
        raise NotReady("cannot be read") from exc
    if st.st_size > MAX_BYTES:
        raise Refused("too big")
    if now - st.st_mtime < STEADY_S:
        raise NotReady("still being written")
    try:
        with path.open("rb") as f:                       # read only, in binary
            data = f.read(MAX_BYTES + 1)
    except OSError as exc:
        raise NotReady("cannot be read") from exc
    if len(data) > MAX_BYTES:
        raise Refused("too big")
    if len(data) != st.st_size:
        raise NotReady("changed while read")
    return parse_bytes(data)


def parse_bytes(data: bytes) -> ET.Element:
    """Safe parse of a results file's bytes (rFactor's own DTD taken out, any other refused)."""
    m = _RF_DTD.search(data, 0, 4096)
    if m:
        data = data[:m.start()] + data[m.end():]
    if _HOSTILE.search(data):
        raise Refused("a DTD or an entity")
    end = data.rfind(_END_TAG)
    if end < 0:
        raise NotReady("cut short")
    data = data[:end + len(_END_TAG)]             # the odd file has junk after its last tag
    return _safe_tree(data)


def _safe_tree(data: bytes) -> ET.Element:
    builder = ET.TreeBuilder()
    p = expat.ParserCreate()
    p.buffer_text = True
    skip = [0]

    def forbid(*_args):
        raise Refused("a DTD or an entity")

    def start(tag, attrs):
        if skip[0] or tag in _DROP:
            skip[0] += 1
            return
        builder.start(tag, attrs)

    def end(tag):
        if skip[0]:
            skip[0] -= 1
            return
        builder.end(tag)

    def text(t):
        if not skip[0]:
            builder.data(t)

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, text
    p.StartDoctypeDeclHandler = forbid
    p.EntityDeclHandler = forbid
    p.UnparsedEntityDeclHandler = forbid
    p.ExternalEntityRefHandler = forbid
    p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    try:
        p.Parse(data, True)
        root = builder.close()
    except expat.ExpatError as exc:
        raise NotReady("malformed") from exc
    except (AssertionError, IndexError) as exc:   # a tree builder left open
        raise NotReady("malformed") from exc
    return root


# -- what the file says (names dropped) -----------------------------------------------------------

def _compound(v) -> str | None:
    if not v:
        return None
    c = _COMPOUND.sub("", str(v)).strip()
    return c or None


def _lap(e) -> dict:
    a = e.attrib
    t = _num((e.text or "").strip())
    wear = [_num(a.get(k)) for k in ("twfl", "twfr", "twrl", "twrr")]
    comp = [_compound(a.get(w)) for w in WHEELS]
    if not any(comp):
        f, r = _compound(a.get("fcompound")), _compound(a.get("rcompound"))
        comp = [f, f, r, r]
    return {"n": int(_num(a.get("num")) or 0), "p": int(_num(a.get("p")) or 0), "et": _num(a.get("et")),
            "t": t if t and t > 0 else None, "t_from_et": False,
            "fuel": _num(a.get("fuel")), "fuel_used": _num(a.get("fuelUsed")),
            "ve": _num(a.get("ve")), "ve_used": _num(a.get("veUsed")),
            # All four at 0.000: not recorded (as the live side: stopwatch.readings), not four worn-out tyres.
            "wear": wear if all(w is not None for w in wear) and any(w > 0 for w in wear) else None,
            "compound": comp if any(comp) else None, "pit": a.get("pit") == "1"}


def _fill_times(laps: list[dict]) -> None:
    """A lap the file writes with no time ("--.----"): its time from the next lap's start (on every
    real lap with a time the two agree within 0.02 s), marked `t_from_et` (match() leaves it out: the
    live log has no time for it either)."""
    for a, b in zip(laps, laps[1:]):
        if a["t"] is None and a["et"] is not None and b["et"] is not None and b["n"] == a["n"] + 1:
            d = b["et"] - a["et"]
            if d > 0:
                a["t"], a["t_from_et"] = d, True


def _slot_id(v) -> int | None:
    v = str(v or "").strip()
    return int(v) if v.isascii() and v.isdigit() else None


def parse(root: ET.Element) -> dict:
    """The race in a results file, with no names: {"venue", "course", "track_length_m",
    "session_start", "race_minutes", "online", "cfv", "fuel_visible", "cars": [{"i", "number", "cls",
    "model", "player", "control", "slot", "laps": [...], "swaps": [lap, ...], "finish", "dnf"}],
    "penalties": [{"car", "et", "what", "kind", "s"}], "driver_changes": [{"car", "et"}],
    "contacts": [{"car", "other", "et", "force"}]}. Raises NotReady when it is not a race file."""
    rr = root.find("RaceResults") if root.tag == "rFactorXML" else None
    race = rr.find("Race") if rr is not None else None
    if race is None:
        raise NotReady("not a race")
    cfv = _num(rr.findtext("ClientFuelVisible"))
    online = rr.find("ServerName") is not None
    names: dict[str, int] = {}                    # only while reading: name -> car index
    vehicles: dict[str, int] = {}                 # the vehicle's full name -> car index
    cars = []
    for i, d in enumerate(race.findall("Driver")):
        name = (d.findtext("Name") or "").strip()
        if name:
            names.setdefault(name, i)
        veh = (d.findtext("VehName") or "").strip()
        if veh:
            vehicles.setdefault(veh, i)
        swaps, last = [], name
        for s in d.findall("Swap"):
            who = (s.text or "").strip()
            if who:
                names.setdefault(who, i)
            start = _num(s.get("startLap"))
            if start is not None and start > 1 and who and last and who != last:
                swaps.append(int(start))          # the driver in the car from this lap on is another
            last = who or last
        ca = " ".join((c.text or "") for c in d.findall("ControlAndAids"))
        if online:
            # Online every car says isPlayer 1 and PlayerControl: the player's car is the one matched
            # (Watcher._write marks it), every other human car is "online".
            player, control = False, "ai" if "AIControl" in ca else "online"
        else:
            player = (d.findtext("isPlayer") or "").strip() == "1"
            control = "ai" if "AIControl" in ca else "player" if player else "online" if "PlayerControl" in ca else None
        laps = sorted((_lap(e) for e in d.findall("Lap")), key=lambda x: x["n"])
        _fill_times(laps)
        cars.append({"i": i, "number": (d.findtext("CarNumber") or "").strip() or None,
                     "cls": (d.findtext("CarClass") or "").strip() or None,
                     "model": (d.findtext("CarType") or "").strip() or None, "player": player,
                     "control": control, "slot": None, "laps": laps, "swaps": swaps,
                     "finish": (d.findtext("FinishStatus") or "").strip() or None,
                     "dnf": (d.findtext("DNFReason") or "").strip() or None})

    def who(text: str) -> int | None:
        """The car whose driver's name begins the line (the longest name that fits)."""
        best = None
        for n, i in names.items():
            if text.startswith(n + " ") and (best is None or len(n) > len(best[0])):
                best = (n, i)
        return best[1] if best else None

    slots: dict[int, int] = {}
    pens, changes, contacts = [], [], []
    stream = race.find("Stream")
    for e in (stream if stream is not None else []):
        et = _num(e.get("et"))
        text = (e.text or "").strip()
        if e.tag == "Incident":
            m = _CONTACT.match(text)
            if not m:
                continue
            car = names.get(m.group(1).strip())
            if car is not None:
                slots.setdefault(int(m.group(2)), car)
            car = car if car is not None else slots.get(int(m.group(2)))
            other = None
            if m.group(5):
                other = names.get((m.group(4) or "").strip())
                if other is not None:
                    slots.setdefault(int(m.group(5)), other)
                other = other if other is not None else slots.get(int(m.group(5)))
            if car is not None:
                contacts.append({"car": car, "other": other, "et": et, "force": _num(m.group(3))})
        elif e.tag == "Penalty":
            m = _PEN_TEXT.search(text)
            car = None
            sid = _slot_id(e.get("ID"))
            if sid is not None:
                drv = (e.get("Driver") or "").strip()
                car = names.get(drv)
                if car is not None:
                    slots.setdefault(sid, car)
                car = car if car is not None else slots.get(sid)
            if car is None:
                car = who(text)
            if car is None or m is None:
                continue
            kind = _PEN_KINDS.get(m.group(2).lower())
            s = _num(e.get("Time")) if e.get("Time") is not None else _num(m.group(3))
            pens.append({"car": car, "et": et, "what": m.group(1).lower(), "kind": kind, "s": s})
        elif e.tag == "DriverChange":
            m = _DC.search(text)
            if not m:
                continue
            car = vehicles.get(m.group(2).strip())
            if car is not None:
                slots.setdefault(int(m.group(1)), car)
                changes.append({"car": car, "et": et})
    for s, i in slots.items():
        if cars[i]["slot"] is None:
            cars[i]["slot"] = s
    # The seconds of a served penalty: from the last one received by that car before it.
    for p in pens:
        if p["what"] == "served" and not p["s"]:
            got = [q for q in pens if q["car"] == p["car"] and q["what"] == "received" and q["kind"] == p["kind"]
                   and (q["et"] or 0) <= (p["et"] or 0)]
            if got:
                p["s"] = got[-1]["s"]
    fuel_seen = any(lap["fuel"] is not None for c in cars for lap in c["laps"])
    return {"venue": (rr.findtext("TrackVenue") or "").strip() or None,
            "course": (rr.findtext("TrackCourse") or "").strip() or None,
            "track_length_m": _num(rr.findtext("TrackLength")),
            "session_start": _num(race.findtext("DateTime")),
            "race_minutes": _num(race.findtext("Minutes")),
            "online": online,
            "cfv": int(cfv) if cfv is not None else None,
            "fuel_visible": fuel_seen and cfv != 2,
            "cars": cars, "penalties": pens, "driver_changes": changes, "contacts": contacts}


# -- matching the race ----------------------------------------------------------------------------

def track_matches(parsed: dict, track: str | None) -> bool | None:
    """The file's venue or course is the live track (None: the live track is not known)."""
    if not track:
        return None
    t = _norm(track)
    return any(t and _norm(x) == t for x in (parsed.get("venue"), parsed.get("course")))


def match(parsed: dict, entry: dict) -> dict | None:
    """Is this file the race in `entry` (the pending list's: "track", "session_start", "laps":
    [[lap, lap time], ...])? {"car" (our car's index), "share", "laps", "next_share", "start_gap_s",
    "score"}, or None."""
    logged: dict[int, float] = {}
    for x in entry.get("laps") or []:
        if isinstance(x, (list, tuple)) and len(x) == 2 and isinstance(x[0], int) and _num(x[1]):
            logged[x[0]] = float(x[1])
    if len(logged) < MIN_LAPS:
        return None
    if track_matches(parsed, entry.get("track")) is False:
        return None
    # By lap number: in a long race another car of the same model covers the whole band of lap times,
    # but not the same times on the same laps. One offset (-1, 0 or +1) per car, the best one.
    shares = []
    for c in parsed["cars"]:
        theirs = {lap["n"]: lap["t"] for lap in c["laps"] if lap["t"] and not lap.get("t_from_et")}
        hit = 0
        for off in LAP_OFFSETS:
            got = sum(1 for n, t in logged.items()
                      if (ft := theirs.get(n + off)) is not None and abs(ft - t) <= LAP_MATCH_S + 1e-9)
            hit = max(hit, got)
        shares.append(hit / len(logged))
    if not shares:
        return None
    best = max(range(len(shares)), key=lambda i: shares[i])
    rest = max((s for i, s in enumerate(shares) if i != best), default=0.0)
    if shares[best] < MATCH_SHARE or rest > OTHER_SHARE:
        return None
    gap = None
    if _num(entry.get("session_start")) is not None and parsed.get("session_start") is not None:
        gap = abs(float(entry["session_start"]) - parsed["session_start"])
    score = shares[best] + (0.05 if gap is not None and gap <= START_TIE_S else 0.0)
    return {"car": best, "share": round(shares[best], 3), "laps": len(logged), "next_share": round(rest, 3),
            "start_gap_s": None if gap is None else round(gap), "score": round(score, 3)}


# -- the stops in it -------------------------------------------------------------------------------

def _median(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def _car_median(c: dict) -> float | None:
    pits = {lap["n"] for lap in c["laps"] if lap["pit"]}
    return _median([lap["t"] for lap in c["laps"] if lap["n"] >= 2 and not lap["pit"]
                    and lap["n"] - 1 not in pits])


def yellow_windows(parsed: dict) -> list[list[float]]:
    """Spans with the whole field slow, measured from the lap times (never from a flag: the module
    notes): [[start, end], ...] (session seconds) where the field's median lap was over FCY_RATIO x
    each car's own median."""
    pts, refs = [], []
    for c in parsed["cars"]:
        ref = _car_median(c)
        if not ref:
            continue
        refs.append(ref)
        pits = {lap["n"] for lap in c["laps"] if lap["pit"]}
        for lap in c["laps"]:
            if lap["n"] < 2 or lap["pit"] or lap["n"] - 1 in pits or not lap["t"] or lap["et"] is None:
                continue
            pts.append((lap["et"], lap["et"] + lap["t"], lap["t"] / ref))
    if len(pts) < 10 or not refs:
        return []
    span = statistics.median(refs)
    buckets: dict[int, list] = {}
    for p in pts:
        buckets.setdefault(int(p[1] // span), []).append(p)
    wins = []
    for b in sorted(buckets):
        got = buckets[b]
        if len(got) >= FCY_MIN_LAPS and statistics.median(x[2] for x in got) > FCY_RATIO:
            slow = [x for x in got if x[2] > FCY_RATIO]
            wins.append([min(x[0] for x in slow), max(x[1] for x in slow)])
    wins.sort()
    merged: list[list[float]] = []
    for w in wins:
        if merged and w[0] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], w[1])
        else:
            merged.append(list(w))
    return [[round(a, 1), round(b, 1)] for a, b in merged]


def _touches(a: float | None, b: float | None, wins) -> bool:
    if a is None or b is None:
        return False
    return any(a < w1 and b > w0 for w0, w1 in wins)


def _ref_lap(c: dict, at: int, wins, med: float | None) -> tuple[float | None, str]:
    """The local reference around a stop on lap `at`: up to REF_LAPS clean laps before the in-lap and
    after the out-lap (median), else the car's race median."""
    by = {lap["n"]: lap for lap in c["laps"]}
    pits = {lap["n"] for lap in c["laps"] if lap["pit"]}

    def clean(n):
        lap = by.get(n)
        if lap is None or n < 2 or lap["pit"] or n - 1 in pits or not lap["t"]:
            return None
        if med and lap["t"] > CLEAN_RATIO * med:
            return None
        if lap["et"] is not None and _touches(lap["et"], lap["et"] + lap["t"], wins):
            return None
        return lap["t"]

    before, after = [], []
    n = at - 1
    while n >= 2 and len(before) < REF_LAPS and at - n <= 12:
        if n in pits:
            break
        t = clean(n)
        if t:
            before.append(t)
        n -= 1
    n = at + 2
    last = max(by) if by else 0
    while n <= last and len(after) < REF_LAPS and n - at <= 14:
        if n in pits:
            break
        t = clean(n)
        if t:
            after.append(t)
        n += 1
    got = before + after
    if len(got) >= 2:
        return statistics.median(got), "local"
    return med, "race"


def _rise(before, after) -> list[bool] | None:
    if not before or not after:
        return None
    return [a - b > WEAR_RISE for b, a in zip(before, after)]


def _side(changed) -> str | None:
    return {(1, 1, 0, 0): "front", (0, 0, 1, 1): "rear", (1, 0, 1, 0): "left", (0, 1, 0, 1): "right"}.get(
        tuple(int(x) for x in changed))


def extract(parsed: dict) -> dict:
    """Every car's stops in the file (see the module notes), and the yellow windows:
    {"yellows": [[start, end]], "cars": [{"i", "number", "cls", "model", "control", "player", "laps",
    "finish", "ref_lap_s", "stops": [...]}]}. No names."""
    wins = yellow_windows(parsed)
    out = []
    for c in parsed["cars"]:
        by = {lap["n"]: lap for lap in c["laps"]}
        pits = sorted(lap["n"] for lap in c["laps"] if lap["pit"] and not _pit_lane_start(lap, by, c["i"], parsed))
        med = _car_median(c)
        used = _median([lap["fuel_used"] for lap in c["laps"] if not lap["pit"] and (lap["fuel_used"] or 0) > 0])
        ve_used = _median([lap["ve_used"] for lap in c["laps"] if not lap["pit"] and (lap["ve_used"] or 0) > 0])
        last_lap = max(by) if by else 0
        stops, prev_end = [], None
        for L in pits:
            inl, outl, bef = by.get(L), by.get(L + 1), by.get(L - 1)
            second = (L - 1) in pits
            then_again = (L + 1) in pits
            start = inl["et"] if inl else None
            end = None
            if outl is not None and outl["et"] is not None and outl["t"]:
                end = outl["et"] + outl["t"]
            elif inl is not None and inl["et"] is not None and inl["t"]:
                end = inl["et"] + inl["t"]
            ref, ref_from = _ref_lap(c, L, wins, med)
            loss = None
            if inl and outl and inl["t"] and outl["t"] and ref and not second and not then_again:
                loss = inl["t"] + outl["t"] - 2.0 * ref
            retired = outl is None and L >= last_lap
            garage = loss is not None and loss > GARAGE_LOSS_S
            fcy = _touches(start, end, wins)
            # The fill: before = the end of the lap before the in-lap; after = the end of the out-lap.
            fill = ve = None
            if bef and outl and not then_again:
                if bef["fuel"] is not None and outl["fuel"] is not None and used is not None:
                    fill = max(0.0, min(1.0, outl["fuel"] - bef["fuel"] + 2.0 * used))
                if bef["ve"] is not None and outl["ve"] is not None and ve_used is not None:
                    ve = max(0.0, min(1.0, outl["ve"] - bef["ve"] + 2.0 * ve_used))
            # Tyres: the wear after is the newest of the in-lap's and the out-lap's readings.
            wb = bef["wear"] if bef else None
            wa = None
            cands = [x["wear"] for x in (inl, outl) if x and x["wear"]]
            if cands:
                wa = [max(w[k] for w in cands) for k in range(4)]
            rose = _rise(wb, wa)
            cb = bef["compound"] if bef else None
            ca = (outl or inl or {}).get("compound") if (outl or inl) else None
            comp_changed = [bool(cb and ca and cb[k] and ca[k] and cb[k] != ca[k]) for k in range(4)] \
                if cb and ca else None
            changed, tyres, tyres_from = None, None, None
            if rose is not None:
                changed = [r or bool(comp_changed and comp_changed[k]) for k, r in enumerate(rose)]
                tyres, tyres_from = sum(changed), "wear"
            elif comp_changed and any(comp_changed):
                changed, tyres, tyres_from = comp_changed, sum(comp_changed), "compound"
            swap_lap = any(L <= s - 1 <= L + 1 for s in c["swaps"])
            swap_dc = any(d["car"] == c["i"] and _within(d["et"], start, end) for d in parsed["driver_changes"])
            pen = [p for p in parsed["penalties"] if p["car"] == c["i"] and p["what"] == "served"
                   and _within(p["et"], start, end)]
            hits = [x for x in parsed["contacts"] if c["i"] in (x["car"], x["other"]) and x["et"] is not None
                    and (prev_end is None or x["et"] > prev_end) and (start is None or x["et"] < (start + (inl["t"] or 0)))]
            stops.append({
                "lap": L, "in_lap_s": _r(inl["t"], 3) if inl else None, "out_lap_s": _r(outl["t"], 3) if outl else None,
                "ref_lap_s": _r(ref, 3), "ref_from": ref_from, "loss_s": _r(loss),
                "in_s": _r(start), "out_end_s": _r(end), "fcy": fcy, "second_visit": second,
                "then_again": then_again, "garage": garage, "retired": retired,
                "fill": _r(fill, 3), "ve": _r(ve, 3),
                "fuel_before": bef["fuel"] if bef else None, "fuel_after": outl["fuel"] if outl else None,
                "tyres": tyres, "tyres_from": tyres_from, "changed": changed,
                "side": _side(changed) if changed and sum(changed) == 2 else None,
                "compound_before": _comp_words(cb), "compound_after": _comp_words(ca),
                "swap": bool(swap_lap or swap_dc),
                "penalty": {"kind": pen[-1]["kind"], "s": pen[-1]["s"]} if pen else None,
                "contacts": len(hits), "max_force": _r(max((x["force"] or 0.0) for x in hits), 1) if hits else None,
            })
            prev_end = end
        out.append({"i": c["i"], "number": c["number"], "cls": c["cls"], "model": c["model"],
                    "control": c["control"], "player": c["player"], "slot": c["slot"],
                    "laps": len(c["laps"]), "finish": c["finish"], "ref_lap_s": _r(med, 3),
                    "fuel_used_lap": _r(used, 4), "ve_used_lap": _r(ve_used, 4), "stops": stops})
    return {"yellows": wins, "cars": out}


def _pit_lane_start(lap: dict, by: dict, car: int, parsed: dict) -> bool:
    """A first lap flagged pit with no time written: a start from the pit lane (or the garage), not a
    stop; unless the car served a penalty between lap 1's start and the end of lap 2 (a lap-1
    drive-through: a real visit)."""
    if lap["n"] != 1 or (lap["t"] and not lap.get("t_from_et")):
        return False
    a = lap["et"]
    nxt, third = by.get(2), by.get(3)
    b = third["et"] if third and third["et"] is not None else (
        nxt["et"] + nxt["t"] if nxt and nxt["et"] is not None and nxt["t"] else None)
    if a is None or b is None:
        return True
    return not any(p["car"] == car and p["what"] == "served" and _within(p["et"], a, b) for p in parsed["penalties"])


def _within(et, start, end) -> bool:
    return et is not None and start is not None and end is not None and start - 1.0 <= et <= end + 1.0


def _comp_words(comp) -> str | None:
    """"Medium", or "Soft / Medium" (front / rear) when the axles differ."""
    if not comp:
        return None
    f = comp[0] or comp[1]
    r = comp[2] or comp[3]
    if f and r and f != r:
        return f"{f} / {r}"
    return f or r


# -- the check -------------------------------------------------------------------------------------

def read_stops(path) -> tuple[dict, list[dict]]:
    """The stops file's header and its stops (each with its latest verdict), read only."""
    header, stops, by_key = {}, [], {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return header, stops
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        kind = row.get("type")
        if kind == "stops":
            header = row
        elif kind == "stop":
            stops.append(row)
            by_key[(row.get("car"), row.get("n"), row.get("lap"))] = row
        elif kind == "verdict":
            rec = by_key.get((row.get("car"), row.get("n"), row.get("lap")))
            if rec is not None and isinstance(row.get("verdict"), dict):
                rec["verdict"] = row["verdict"]
    return header, stops


def _file_car(ex: dict, number, cls, slot) -> dict | None:
    """The file's car for a live car: by number (and class when two share it), else by slot id."""
    cands = [c for c in ex["cars"] if number is not None and c["number"] == str(number)]
    if len(cands) > 1 and cls:
        same = [c for c in cands if _norm(c["cls"]) and _norm(c["cls"]) in _norm(cls)
                or _norm(cls) in _norm(c["cls"] or "")]
        cands = same or cands
    if len(cands) == 1:
        return cands[0]
    if isinstance(slot, int):
        by_slot = [c for c in ex["cars"] if c["slot"] == slot]
        if len(by_slot) == 1:
            return by_slot[0]
    return None


def _tyre_count(n) -> int | None:
    if n is None:
        return None
    return 4 if n >= 3 else 2 if n >= 1 else 0


def _words_tyres(n) -> str:
    return {None: "not known", 0: "kept", 2: "2 tyres", 4: "4 tyres"}.get(_tyre_count(n), f"{n} tyres")


def check(live: list[dict], ex: dict, ours: int | None, fuel_visible: bool) -> dict:
    """The live verdicts checked against the file (see the module notes): {"stops": [...], "summary": {...}}."""
    rows, used = [], set()
    for rec in live:
        if rec.get("partial"):
            continue
        fc = None
        if rec.get("own") and ours is not None:
            fc = next((c for c in ex["cars"] if c["i"] == ours), None)
        if fc is None:
            fc = _file_car(ex, rec.get("number"), rec.get("cls"), rec.get("car"))
        lap = rec.get("lap")
        fs = None
        if fc is not None and isinstance(lap, int):
            cands = [s for s in fc["stops"] if abs(s["lap"] - lap) <= 1 and (fc["i"], s["lap"]) not in used]
            if cands:
                fs = min(cands, key=lambda s: abs(s["lap"] - lap))
                used.add((fc["i"], fs["lap"]))
        v = rec.get("verdict") or {}
        row = {"number": rec.get("number"), "cls": rec.get("cls"), "own": bool(rec.get("own")), "n": rec.get("n"),
               "lap": lap, "file_lap": fs["lap"] if fs else None, "paired": fs is not None,
               "stand_s": rec.get("stand_s"), "loss_s": fs["loss_s"] if fs else None, "lane_s": None,
               "kind": v.get("kind"), "result": None, "how": []}
        if fs is None:
            row["result"] = "not in the file"
            row["how"].append("no stop within a lap in the results file" if fc else "car not found in the results file")
            rows.append(row)
            continue
        agreed, differed = [], []
        # Tyres
        lt, ft = v.get("tyres"), (fs["tyres"] if fuel_visible or fs["tyres_from"] == "compound" else None)
        if fs["tyres_from"] == "compound" and fs["tyres"] == 0:
            ft = None                             # same compound with wear hidden: not known
        t_res = "unknown" if lt is None or ft is None else "agreed" if _tyre_count(lt) == _tyre_count(ft) else "differed"
        row["tyres"] = {"live": lt, "how": v.get("tyres_how"), "file": ft, "result": t_res}
        if t_res == "agreed":
            agreed.append("tyres")
        elif t_res == "differed":
            differed.append(f"tyres: {_words_tyres(lt)} ({v.get('tyres_how') or 'live'}), the file says {_words_tyres(ft)}")
        # Fill
        lf = v.get("fuel")
        if fuel_visible and lf is not None and fs["fill"] is not None:
            err = round(lf - fs["fill"], 3)
            ok = abs(err) <= 0.1
            row["fill"] = {"live": lf, "how": v.get("fuel_how"), "file": fs["fill"], "error": err,
                           "result": "agreed" if ok else "differed"}
            (agreed if ok else differed).append(
                "fill" if ok else f"fill: {round(lf * 100)}% ({v.get('fuel_how') or 'live'}), the file says {round(fs['fill'] * 100)}%")
        else:
            row["fill"] = {"live": lf, "how": v.get("fuel_how"), "file": fs["fill"] if fuel_visible else None,
                           "error": None, "result": "unknown"}
        # Driver swap
        ls = bool(v.get("swap"))
        row["swap"] = {"live": ls, "file": fs["swap"], "result": "agreed" if ls == fs["swap"] else "differed"}
        if ls == fs["swap"]:
            agreed.append("swap")
        else:
            differed.append("driver change: " + ("seen live, not in the file" if ls else "in the file, not seen live"))
        # Penalty
        # Seen or not first: the live side has no kind for some penalties (a time penalty), so only two
        # known kinds that differ count against it.
        lseen, fseen = bool(v.get("penalty")), bool(fs["penalty"])
        lp = v["penalty"].get("kind") if lseen and isinstance(v["penalty"], dict) else None
        fp = fs["penalty"].get("kind") if fseen else None
        p_same = lseen == fseen and (not lp or not fp or lp == fp)
        lw = lp or ("penalty" if lseen else None)
        fw = fp or ("penalty" if fseen else None)
        row["penalty"] = {"live": lw, "file": fw, "result": "agreed" if p_same else "differed"}
        if p_same:
            agreed.append("penalty")
        else:
            differed.append(f"penalty: {lw or 'none'} live, {fw or 'none'} in the file")
        # Compound after
        lc, fcmp = rec.get("compound_after"), fs["compound_after"]
        if lc and fcmp:
            same = _norm(lc) == _norm(fcmp)
            row["compound"] = {"live": lc, "file": fcmp, "result": "agreed" if same else "differed"}
            if same:
                agreed.append("compound")
            else:
                differed.append(f"compound: {lc} live, {fcmp} in the file")
        else:
            row["compound"] = {"live": lc, "file": fcmp, "result": "unknown"}
        # The pit lane sample: the total loss less the stand seen live (clean stops only).
        if fs["loss_s"] is not None and _num(rec.get("stand_s")) is not None and not fs["fcy"] \
                and not fs["garage"] and not rec.get("drive_through") and not fs["penalty"]:
            row["lane_s"] = round(fs["loss_s"] - float(rec["stand_s"]), 1)
        elif fs["loss_s"] is not None and rec.get("drive_through") and not fs["fcy"]:
            row["lane_s"] = round(fs["loss_s"], 1)      # a drive-through: the whole loss is the lane
        row["fcy"] = fs["fcy"]
        row["result"] = "differed" if differed else "agreed"
        row["how"] = differed or (["agreed: " + ", ".join(agreed)] if agreed else [])
        rows.append(row)
    unpaired_file = [{"number": c["number"], "cls": c["cls"], "lap": s["lap"]}
                     for c in ex["cars"] for s in c["stops"] if (c["i"], s["lap"]) not in used]
    return {"stops": rows, "file_only": unpaired_file, "summary": summarise(rows, unpaired_file, fuel_visible)}


def summarise(rows: list[dict], file_only: list, fuel_visible: bool) -> dict:
    paired = [r for r in rows if r["paired"]]
    tyres = {"agreed": 0, "differed": 0, "unknown": 0}
    guesses = {"right": 0, "wrong": 0}
    for r in paired:
        t = r.get("tyres") or {}
        tyres[t.get("result") or "unknown"] += 1
        if t.get("how") in ("guess", "strong") and t.get("result") in ("agreed", "differed"):
            guesses["right" if t["result"] == "agreed" else "wrong"] += 1
    errs = [abs(r["fill"]["error"]) for r in paired if (r.get("fill") or {}).get("error") is not None]
    return {"stops_live": len(rows), "paired": len(paired), "not_in_file": len(rows) - len(paired),
            "file_only": len(file_only), "agreed": sum(1 for r in paired if r["result"] == "agreed"),
            "differed": sum(1 for r in paired if r["result"] == "differed"), "tyres": tyres, "guesses": guesses,
            "fill_error": round(statistics.mean(errs), 3) if errs else None, "fuel_visible": fuel_visible,
            "swaps": {k: sum(1 for r in paired if (r.get("swap") or {}).get("result") == k) for k in ("agreed", "differed")},
            "penalties": {k: sum(1 for r in paired if (r.get("penalty") or {}).get("result") == k)
                          for k in ("agreed", "differed")}}


def samples(ex: dict, checked: dict | None, fuel_visible: bool) -> dict:
    """The file's stops shaped for the learning (pitbook.py), per class: "loss" (total loss of
    clean stops), "lane" (total loss - the live stand, from the check), "fill", "tyres", "swap",
    "repair", "drive_through". A clean stop: no yellow, no second visit, no garage, not the car's
    last, no penalty served in it. A clean stop after contact that lost over REPAIR_EXCESS_S more
    than its class's median goes to "repair" only. A drive-through penalty served with no yellow, no
    second visit and no garage goes to "drive_through" only: its whole loss is the pit lane. Each
    sample says where it came from (control: ai, online or player) and carries the contacts before it."""
    lanes = {}
    for r in (checked or {}).get("stops") or []:
        if r.get("lane_s") is not None:
            lanes[(str(r["number"]), r["file_lap"])] = r["lane_s"]

    def is_clean(s):
        return s["loss_s"] is not None and not (s["fcy"] or s["second_visit"] or s["then_again"]
                                                or s["garage"] or s["retired"] or s["penalty"])
    medians = {}
    for c in ex["cars"]:
        medians.setdefault(c["cls"] or "", []).extend(s["loss_s"] for s in c["stops"] if is_clean(s))
    medians = {k: _median(v) for k, v in medians.items()}
    out: dict[str, dict] = {}
    for c in ex["cars"]:
        book = out.setdefault(c["cls"] or "", {"loss": [], "lane": [], "fill": [], "tyres": [], "swap": [], "repair": [],
                                               "drive_through": []})
        med = medians.get(c["cls"] or "")
        for s in c["stops"]:
            if (s["penalty"] or {}).get("kind") == "drive-through" and s["loss_s"] is not None and not (
                    s["fcy"] or s["second_visit"] or s["then_again"] or s["garage"] or s["retired"]) \
                    and not (s["fill"] or 0) >= NO_FILL and not s["tyres"]:
                # A drive-through: nothing was done to the car, so all it lost is the pit lane.
                book["drive_through"].append({"loss_s": s["loss_s"], "control": c["control"], "model": c["model"],
                                              "lap": s["lap"], "contacts": s["contacts"], "max_force": s["max_force"]})
            if not is_clean(s):
                continue
            base = {"loss_s": s["loss_s"], "control": c["control"], "model": c["model"], "lap": s["lap"],
                    "contacts": s["contacts"], "max_force": s["max_force"]}
            if s["contacts"] and med is not None and s["loss_s"] > med + REPAIR_EXCESS_S:
                book["repair"].append({**base, "fill": s["fill"], "ve": s["ve"], "tyres": s["tyres"], "swap": s["swap"],
                                       "only": True})
                continue                          # a repair: kept out of the loss, lane, fill and tyres
            book["loss"].append(base)
            lane = lanes.get((str(c["number"]), s["lap"]))
            if lane is not None:
                book["lane"].append({**base, "lane_s": lane})
            if fuel_visible and (s["fill"] is not None or s["ve"] is not None):
                book["fill"].append({**base, "fill": s["fill"], "ve": s["ve"], "tyres": s["tyres"], "swap": s["swap"]})
            if s["tyres"] is not None:
                book["tyres"].append({**base, "tyres": s["tyres"], "side": s["side"], "fill": s["fill"],
                                      "swap": s["swap"]})
            if s["swap"]:
                book["swap"].append({**base, "fill": s["fill"], "tyres": s["tyres"]})
            if s["contacts"]:
                book["repair"].append({**base, "fill": s["fill"], "ve": s["ve"], "tyres": s["tyres"], "swap": s["swap"],
                                       "only": False})
    return out


# -- the pending list ------------------------------------------------------------------------------

def _clean_entry(e) -> dict | None:
    """A pending entry as written by Engineer.results_entry, checked (the file can be edited)."""
    if not isinstance(e, dict) or not isinstance(e.get("stamp"), str) or not STAMP.match(e["stamp"]):
        return None
    if not isinstance(e.get("track"), str) or not e["track"].strip():
        return None
    laps = []
    for x in e.get("laps") if isinstance(e.get("laps"), list) else []:
        if isinstance(x, (list, tuple)) and len(x) == 2 and isinstance(x[0], int) and not isinstance(x[0], bool) \
                and _num(x[1]):
            laps.append([x[0], round(float(x[1]), 3)])
    sf = e.get("stops_file")
    race_s = _num(e.get("race_s"))
    return {"stamp": e["stamp"], "track": e["track"][:120], "class": str(e.get("class") or "")[:40] or None,
            "session_start": _num(e.get("session_start")), "laps": laps[-2000:],
            "race_s": race_s if race_s and race_s > 0 else None,
            "stops_file": sf if isinstance(sf, str) and STOPS_NAME.match(sf) else None,
            "added": _num(e.get("added")) or 0.0, "updated": _num(e.get("updated")), "game": "lmu"}


_LAST_KEYS = {"status", "stamp", "track", "at", "online", "fuel_visible", "live_stops", "words", "paired",
              "agreed", "differed", "not_in_file", "file_only", "guesses", "tyres", "fill_error"}


def _simple(v) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def _clean_last(last) -> dict | None:
    """The latest check's summary as kept in pending-results.json, checked (the file can be edited)."""
    if not isinstance(last, dict) or not isinstance(last.get("status"), str) or not isinstance(last.get("words"), str):
        return None
    out = {}
    for k, v in last.items():
        if k not in _LAST_KEYS:
            continue
        if isinstance(v, dict):
            v = {str(a): b for a, b in v.items() if isinstance(b, (int, float)) and not isinstance(b, bool)}
        elif not _simple(v):
            continue
        out[k] = v[:200] if isinstance(v, str) else v
    return out


def _same(a: dict, b: dict) -> bool:
    """The same pending entry, but for when it was added and last updated."""
    skip = ("added", "updated")
    return {k: v for k, v in a.items() if k not in skip} == {k: v for k, v in b.items() if k not in skip}


def file_window(e: dict) -> tuple[float, float] | None:
    """When the race's results file can have been written (LMU writes it as the session ends): from
    FILE_AFTER_S before the session began to RACE_SLACK_S after the race's end (its length, or the
    logged laps' total if longer), or after the entry's latest update if that is later: the session
    start is taken once, and pausing an offline race (overnight, say) does not move it, but the App
    updates the entry at the flag + 60 s and once more when the player leaves the session or the
    game goes, even with no new laps (Watcher.add's `touch`), after any pause or time on the results
    screen. With no session start, around the time the race was added."""
    length = max(e.get("race_s") or 0.0, sum(t for _, t in e.get("laps") or []))
    start = e.get("session_start")
    added = e.get("added")
    latest = max(added or 0.0, e.get("updated") or 0.0)
    if start is not None:
        return start - FILE_AFTER_S, max(start + length, latest) + RACE_SLACK_S
    if not added:
        return None
    return added - length - RACE_SLACK_S, latest + RACE_SLACK_S


class Watcher:
    """The races waiting for their results file, and the checks made (see the module notes).

    `gate()`: True while a game runs (updater.game_running); `busy()`: True while a session is live.
    Nothing is read while either says so, Check now included. `finder(setting)`: find_folder."""

    def __init__(self, log_dir, settings_path=None, *, gate=None, busy=None, wall=time.time, finder=find_folder,
                 learn=None):
        self.log_dir = Path(log_dir) if log_dir else None    # None: no logs, nothing kept or checked
        # learn(entry, file name, file size, parsed, extracted, samples, checked, live stops): the
        # stand book's (pitbook.py, through the App), called once a race's file is read and checked.
        self.learn = learn
        self.settings_path = settings_path
        self.gate = gate or (lambda: False)
        self.busy = busy or (lambda: False)
        self.wall = wall
        self.finder = finder
        self.lock = threading.Lock()              # the list and the summary only: held for moments
        self._checking = threading.Lock()         # one check pass at a time
        self.races: list[dict] = []
        self.last: dict | None = None             # the latest check's short summary (state["stops"]["check"])
        self.done: dict[str, float] = {}          # stamp -> when checked or given up on: never added again
        self._tried: dict[str, dict[str, tuple]] = {}   # stamp -> {file name: (size, mtime)} (memory only)
        self._folder: tuple[Path | None, str | None] = (None, None)
        self._folder_at: float | None = None
        self._game_at: float | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._load()

    # -- the list on disk --------------------------------------------------------------------------
    @property
    def path(self) -> Path | None:
        return None if self.log_dir is None else self.log_dir / PENDING_NAME

    def _load(self) -> None:
        if self.path is None:
            return
        # A damaged side file (valid JSON, wrong types) never stops the app: whatever is wrong is dropped.
        try:
            data = _load(self.path)
            races = data.get("races")
            self.races = [e for e in (_clean_entry(x) for x in (races if isinstance(races, list) else [])) if e]
            self.last = _clean_last(data.get("last"))
            done = data.get("done")
            now = self.wall()
            self.done = {k: float(v) for k, v in (done.items() if isinstance(done, dict) else [])
                         if isinstance(k, str) and STAMP.match(k) and _num(v) is not None
                         and now - float(v) <= DONE_KEEP_S}
        except Exception:                         # noqa: BLE001 - never stop the app over it
            self.races, self.last, self.done = [], None, {}

    def _save(self) -> None:
        if self.path is None:
            return
        now = self.wall()
        self.done = {k: v for k, v in self.done.items() if now - v <= DONE_KEEP_S}
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": FILE_VERSION, "races": self.races, "last": self.last,
                                       "done": self.done}, indent=1) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def add(self, entry: dict | None, touch: bool = False) -> bool:
        """A race to look for (Engineer.results_entry). The same race again (its stamp) is updated
        with its newer laps (or stops file, or length) and the time of this update (`updated`: the
        file window's end, see file_window). With `touch` (the App's add when the player leaves the
        session or the game goes), the time is saved even when nothing else changed: LMU can write
        the file then, hours after the flag. A race already checked or given up on (`done`) is never
        added again. True when the list changed."""
        if self.log_dir is None or not entry:
            return False
        now = self.wall()
        e = _clean_entry(dict(entry, added=entry.get("added") or now, updated=entry.get("updated") or now))
        if e is None or len(e["laps"]) < MIN_LAPS:
            return False
        with self.lock:
            if e["stamp"] in self.done:
                return False
            old = next((r for r in self.races if r["stamp"] == e["stamp"]), None)
            if old is not None:
                e["added"] = old["added"]
                # Nothing new: kept as it was, but for the leaving's time when `touch` says so.
                if _same(old, e) and (not touch or (e["updated"] or 0.0) <= (old.get("updated") or 0.0)):
                    return False
                self.races[self.races.index(old)] = e
            else:
                self.races.append(e)
            self._save()
        return True

    # -- finding the folder ------------------------------------------------------------------------
    def folder(self, refresh: bool = False) -> tuple[Path | None, str | None]:
        """The Results folder and how it was found. The setting is read afresh each time; a folder
        found automatically is kept (memory only) and looked for again every FOLDER_EVERY_S."""
        setting = saved_dir(self.settings_path)
        if setting:
            p = check_dir(setting)
            if p is not None:
                return p, "setting"
        now = self.wall()
        if refresh or (self._folder[0] is None and (self._folder_at is None or now - self._folder_at >= FOLDER_EVERY_S)):
            try:
                self._folder = self.finder(None)
            except Exception:                     # noqa: BLE001 - never stop the app over it
                self._folder = (None, None)
            self._folder_at = now
        return self._folder

    def _folder_game(self) -> None:
        """While the game runs: the folder from its own path (find_folder's second way), kept in memory."""
        now = self.wall()
        if self._game_at is not None and now - self._game_at < FOLDER_EVERY_S:
            return
        self._game_at = now
        try:
            got = self.finder(None, libraries=lambda: [])
        except TypeError:                         # a finder that takes the setting only (tests)
            got = (None, None)
        except Exception:                         # noqa: BLE001 - never stop the app over it
            got = (None, None)
        if got and got[0] is not None:
            self._folder, self._folder_at = got, now

    def status(self) -> dict:
        """For the Setup page and the start window: found or not, how, whether a folder is set by hand
        and whether that one is good. Never the path."""
        setting = saved_dir(self.settings_path)
        p, how = self.folder()
        return {"found": p is not None, "how": how, "set": bool(setting),
                "set_ok": None if not setting else check_dir(setting) is not None,
                "pending": len(self.races)}

    # -- the check ---------------------------------------------------------------------------------
    def check(self, force: bool = False) -> dict:
        """One pass over the pending list: {"ran": bool, "why", "done": [...]}. Refused while a game
        runs or a session is live (force too: it only skips the wait for the next pass)."""
        if self.gate() or self.busy():
            return {"ran": False, "why": "a game is running or a session is live", "done": []}
        with self._checking:                      # one pass at a time (the thread, Check now)
            now = self.wall()
            with self.lock:
                races = list(self.races)
            gone = [e for e in races if now - e["added"] > KEEP_S]
            found: list[tuple[dict, dict]] = []
            waiting = [e for e in races if e not in gone]
            if waiting:
                # The reading is done outside the lock: the app's loop (add, summary) never waits on it.
                folder, _how = self.folder()
                files = self._candidates(folder) if folder is not None else []
                for e in waiting:
                    if self.gate() or self.busy():
                        break                     # a game or a session started: stop at once
                    try:
                        got = self._look(e, files, now)
                    except Exception:             # noqa: BLE001 - one bad entry never loses the rest
                        got = None
                    if got is not None:
                        found.append((e, got))
            done = []
            with self.lock:
                for e in gone:
                    self._drop(e["stamp"], now)
                    self.last = {"status": "not found", "stamp": e["stamp"], "track": e["track"],
                                 "words": "Results file not found", "at": round(now)}
                    done.append(self.last)
                for e, got in found:
                    self._drop(e["stamp"], now)
                    self.last = got
                    done.append(got)
                if done:
                    self._save()
        return {"ran": True, "why": None, "done": done}

    def _drop(self, stamp: str, now: float) -> None:
        """A race checked or given up on: off the list, and remembered (`done`) so the App's next
        add() of the same race (its engineer lives on until a new session) does not put it back."""
        self.races = [r for r in self.races if r["stamp"] != stamp]
        self._tried.pop(stamp, None)
        self.done[stamp] = now

    def _candidates(self, folder: Path) -> list[tuple[str, Path, int, float]]:
        out = []
        try:
            with os.scandir(folder) as it:
                for d in it:
                    if not RACE_FILE.match(d.name) or not d.is_file():
                        continue
                    st = d.stat()
                    out.append((d.name, Path(d.path), st.st_size, st.st_mtime))
        except OSError:
            return []
        return out

    def _look(self, e: dict, files, now: float) -> dict | None:
        """The best file for one pending race, read, extracted, checked and written. None: not yet."""
        tried = self._tried.setdefault(e["stamp"], {})
        window = file_window(e)
        best = None
        for name, path, size, mtime in files:
            # LMU writes the file as the session ends: one written well outside the race is another's.
            if window is not None and not window[0] <= mtime <= window[1]:
                continue
            if tried.get(name) == (size, mtime):
                continue
            if now - mtime < STEADY_S:
                continue                          # still being written: next pass
            tried[name] = (size, mtime)           # again only once it changes (or the app restarts)
            try:
                parsed = parse(read_results(path, now))
            except Exception:                     # noqa: BLE001 - not ready, refused, or anything else: skipped
                continue
            m = match(parsed, e)
            if m is not None and (best is None or m["score"] > best[1]["score"]):
                best = (name, m, parsed, size)
        if best is None:
            return None
        name, m, parsed, size = best
        return self._write(e, name, m, parsed, now, size)

    def _write(self, e: dict, name: str, m: dict, parsed: dict, now: float, size: int | None = None) -> dict:
        ours = parsed["cars"][m["car"]]
        ours["player"], ours["control"] = True, "player"     # the matched car is ours (online: every car says isPlayer)
        ex = extract(parsed)
        folder = self.log_dir / slug(e["track"])
        # The race's stops file: its own name (a restart mid-race resumes an older one), else the stamp's.
        stops_path = folder / f"{e['stamp']}-stops.jsonl"
        if e.get("stops_file") and (folder / e["stops_file"]).is_file():
            stops_path = folder / e["stops_file"]
        _header, live = read_stops(stops_path) if stops_path.is_file() else ({}, [])
        checked = check(live, ex, m["car"], parsed["fuel_visible"]) if live else None
        sm = samples(ex, checked, parsed["fuel_visible"])
        result = {"type": "results", "version": FILE_VERSION, "file": name, "stamp": e["stamp"],
                  "track": e["track"], "venue": parsed["venue"], "course": parsed["course"],
                  "session_start": parsed["session_start"], "online": parsed["online"], "cfv": parsed["cfv"],
                  "fuel_visible": parsed["fuel_visible"], "match": m, "our_car": m["car"],
                  "yellows": ex["yellows"], "cars": ex["cars"],
                  "samples": sm,
                  "check": checked}
        if self.learn is not None:
            try:                                  # the stand book learns from the race (pitbook.py)
                self.learn(e, name, size, parsed, ex, sm, checked, live)
            except Exception:                     # noqa: BLE001 - learning never stops the check
                pass
        try:
            folder.mkdir(parents=True, exist_ok=True)
            out = folder / f"{e['stamp']}-results.json"
            tmp = out.with_suffix(".tmp")
            tmp.write_text(json.dumps(result) + "\n", encoding="utf-8")
            os.replace(tmp, out)
        except OSError:
            pass
        summary = (checked or {}).get("summary") or {}
        if checked is not None and stops_path.is_file():
            try:
                with stops_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"type": "check", "file": name, "fuel_visible": parsed["fuel_visible"],
                                        **summary}) + "\n")
            except OSError:
                pass
        return {"status": "checked", "stamp": e["stamp"], "track": e["track"], "at": round(now),
                "online": parsed["online"], "fuel_visible": parsed["fuel_visible"], "live_stops": bool(live),
                "words": _summary_words(summary, bool(live)), **{k: summary.get(k) for k in
                ("paired", "agreed", "differed", "not_in_file", "file_only", "guesses", "tyres", "fill_error")}}

    def summary(self) -> dict:
        """state["stops"]["check"]: the latest check in short, and how many races still wait. No lock
        (read every update of the app's loop: two plain reads)."""
        return {"last": self.last, "pending": len(self.races)}

    # -- the thread --------------------------------------------------------------------------------
    def start(self) -> threading.Thread:
        """The low-priority thread: one pass at start, then every CHECK_EVERY_S (each refused while a
        game runs or a session is live)."""
        if self._thread is not None:
            return self._thread

        def run() -> None:
            try:
                from .updater import background_mode
            except ImportError:                   # pragma: no cover
                background_mode = None
            while not self._stop.is_set():
                try:
                    if self.gate():
                        # The game is running: its own path is the surest way to the folder (the
                        # folder is only found here, never read). Looked for at most every FOLDER_EVERY_S.
                        if self._folder[0] is None:
                            self._folder_game()
                    elif self.races:
                        if background_mode is not None:
                            with background_mode():
                                self.check()
                        else:
                            self.check()
                except Exception:                 # noqa: BLE001 - never stop the app over it
                    pass
                self._stop.wait(CHECK_EVERY_S)

        self._thread = threading.Thread(target=run, name="results-check", daemon=True)
        self._thread.start()
        return self._thread

    def stop(self) -> None:
        self._stop.set()


def _summary_words(s: dict, live: bool) -> str:
    if not live:
        return "Results file read: no live stops to check"
    if not s.get("paired"):
        return "Results file read: no stops to compare"
    g = s.get("guesses") or {}
    words = f"Checked against the game's results: {s['agreed']} of {s['paired']} stops agreed"
    if g.get("right") or g.get("wrong"):
        words += f"; tyre guesses {g.get('right', 0)} right, {g.get('wrong', 0)} wrong"
    return words
