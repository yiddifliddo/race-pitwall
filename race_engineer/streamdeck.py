"""One Stream Deck key that starts the race engineer: what its "System > Open" action should run on
this install, where the key icons are, and the steps to set it up.

From source the key opens "Start race engineer.bat" (the start window; tick "Start the race engineer
when this window opens" there so one press starts everything). The download has no start window: the
key runs RaceEngineer.exe itself. The start window (launcher.py) shows this in its Stream Deck box, and
the Setup page (/setup) asks GET /api/streamdeck (server.py), which gives the path to this PC only, never to a
tablet or another PC on the network. Standard library only.

Newer Stream Deck software lists two actions under System that sound alike: "Open" and "Open
Application". The key wants "Open". "Open Application" has options of its own (Long Press: Quit
Application, Bring to front) and they do not apply to a .bat file, which is what the key runs from
source. So the first step says which one to use.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

START_BAT = "Start race engineer.bat"
ICONS = Path("streamdeck") / "png"                 # the key icons, under the install folder
START_ICON = "start.png"


def frozen() -> bool:
    """Running as the packaged RaceEngineer.exe."""
    return bool(getattr(sys, "frozen", False))


def home(is_frozen: bool | None = None, executable: str | None = None) -> Path:
    """The install folder: RaceEngineer.exe's folder in the download, the project folder from source."""
    is_frozen = frozen() if is_frozen is None else is_frozen
    if is_frozen:
        return Path(executable or sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def start_path(is_frozen: bool | None = None, executable: str | None = None,
               root: Path | None = None) -> Path | None:
    """What a Stream Deck "System > Open" key should run: RaceEngineer.exe in the download, else
    "Start race engineer.bat" in the project folder. None from source when the .bat is not there."""
    is_frozen = frozen() if is_frozen is None else is_frozen
    if is_frozen:
        return Path(executable or sys.executable).resolve()
    bat = Path(root or home(False)) / START_BAT
    return bat if bat.is_file() else None


def icons_folder(is_frozen: bool | None = None, executable: str | None = None,
                 root: Path | None = None) -> Path:
    """The folder of key icons (streamdeck\\png) next to what the key starts."""
    return Path(root or home(is_frozen, executable)) / ICONS


def steps(is_frozen: bool | None = None, where: str = "(bottom left)", icon: str | None = None) -> list[str]:
    """The set-up, one short step each. `where`: where the start window's tick is, as the reader sees
    it; `icon`: the start icon's path as shown (streamdeck\\png\\start.png by default). The download has
    no start window, so no tick to set."""
    is_frozen = frozen() if is_frozen is None else is_frozen
    out = ["In Stream Deck drag System > Open onto a key. If it lists both Open and Open Application, "
           "use Open.",
           "Paste the path into App/File.",
           f"Set the icon from file: {icon or ICONS / START_ICON}."]
    if not is_frozen:
        out.append(f"Tick 'Start the race engineer when this window opens' {where} so one press starts "
                   "everything.")
    return out


def steps_line(is_frozen: bool | None = None) -> str:
    """The steps numbered on one line: "1 In Stream Deck ... use Open. 2 Paste ..."."""
    return " ".join(f"{n} {s}" for n, s in enumerate(steps(is_frozen), 1))


def info(is_frozen: bool | None = None, executable: str | None = None, root: Path | None = None) -> dict:
    """What GET /api/streamdeck gives this PC: the path to run ("" when there is none), whether it is
    the exe or the .bat, the icons folder and whether it is there, and the steps."""
    is_frozen = frozen() if is_frozen is None else is_frozen
    path = start_path(is_frozen, executable, root)
    icons = icons_folder(is_frozen, executable, root)
    return {"path": str(path) if path else "", "kind": "exe" if is_frozen else "bat",
            "icons": str(icons), "icons_found": icons.is_dir(),
            "steps": steps(is_frozen, "in the start window", str(icons / START_ICON))}


def open_folder(folder: Path, startfile=None) -> str:
    """Open `folder` in Explorer. Returns "" when it opened, else what went wrong in plain words.
    `startfile` is os.startfile (the tests give their own)."""
    folder = Path(folder)
    if not folder.is_dir():
        return f"No icons folder at {folder}."
    opener = startfile or getattr(os, "startfile", None)
    if opener is None:
        return f"Open {folder} yourself (Explorer is only on Windows)."
    try:
        opener(str(folder))
    except OSError as exc:
        return f"Could not open {folder}: {exc.strerror or exc}."
    return ""
