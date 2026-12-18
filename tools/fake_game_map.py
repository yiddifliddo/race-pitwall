"""Pretend a game is running, for trying the updater's game gate with no game installed or started.

    python tools\\fake_game_map.py lmu              Le Mans Ultimate's shared memory, until Enter is pressed
    python tools\\fake_game_map.py iracing          iRacing's, with its "connected" bit set
    python tools\\fake_game_map.py lmu --seconds 60 for a minute

It makes the game's shared memory name ("LMU_Data", or "Local\\IRSDKMemMapFileName") the way the game
does, so updater.game_running() says a game is running: nothing is checked, fetched or put in while it
is there. Le Mans Ultimate's map names this window (or the desktop) as the game's window, as the
game names its own; the gate counts LMU's map only while the window it names is open (the map
outlives a closed game while another program keeps it open). The memory is all zeros apart from that,
so a race engineer reading it says the game is running and waits for a session.

Never run it with the real game running: it stops if the name is there already (the game, or a
program still holding a closed game's map). Ctrl+C or Enter takes it away, and first marks the game
closed (as the games do), so a program that opened the map meanwhile, such as a race engineer started
with --source auto or the start window, stops seeing a game. Standard library only.
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import time
from ctypes import c_size_t, c_ulong, c_void_p
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import auto_source  # noqa: E402

ERROR_ALREADY_EXISTS = 183
PAGE_READWRITE = 0x04
FILE_MAP_ALL_ACCESS = 0x000F001F
INVALID_HANDLE_VALUE = c_void_p(-1).value
IRACING_SIZE = 1024 * 1024
LMU_SMALL = 64 * 1024


def _k32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileMappingW.restype = c_void_p
    k.CreateFileMappingW.argtypes = [c_void_p, c_void_p, c_ulong, c_ulong, c_ulong, ctypes.c_wchar_p]
    k.MapViewOfFile.restype = c_void_p
    k.MapViewOfFile.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong, c_size_t]
    k.UnmapViewOfFile.argtypes = [c_void_p]
    k.CloseHandle.argtypes = [c_void_p]
    k.GetConsoleWindow.restype = c_void_p
    return k


def lmu_size() -> int:
    """The size of LMU's real map (lmu_source's layout), so a race engineer reading it sees a whole one."""
    try:
        from race_engineer import lmu_source
        return ctypes.sizeof(lmu_source._Layout)
    except Exception:                             # noqa: BLE001 - a smaller map still closes the gate
        return LMU_SMALL


class FakeGameMap:
    """One game's shared memory, made here. close() takes it away."""

    def __init__(self, game: str, name: str | None = None, window: int | None = None):
        if sys.platform != "win32":
            raise SystemExit("Shared memory names are a Windows thing: nothing to do here.")
        if game not in ("lmu", "iracing"):
            raise ValueError("game must be lmu or iracing")
        self.game = game
        self.name = name or (auto_source.LMU_MAP if game == "lmu" else auto_source.IRACING_MAP)
        size = lmu_size() if game == "lmu" else IRACING_SIZE
        k = self.k = _k32()
        self.handle = k.CreateFileMappingW(INVALID_HANDLE_VALUE, None, PAGE_READWRITE, 0, size, self.name)
        err = ctypes.get_last_error()
        if not self.handle:
            raise OSError(f"Could not make {self.name} (Windows error {err})")
        if err == ERROR_ALREADY_EXISTS:
            k.CloseHandle(self.handle)
            self.handle = None
            raise RuntimeError(f"{self.name} is there already: the game is running, or a program still holds "
                               "a closed game's map. Nothing was changed.")
        self.view = k.MapViewOfFile(self.handle, FILE_MAP_ALL_ACCESS, 0, 0, 0)
        if not self.view:
            k.CloseHandle(self.handle)
            self.handle = None
            raise OSError(f"Could not open {self.name} (Windows error {ctypes.get_last_error()})")
        if game == "lmu":
            user32 = ctypes.WinDLL("user32")
            user32.GetDesktopWindow.restype = c_void_p
            hwnd = window if window is not None else (k.GetConsoleWindow() or user32.GetDesktopWindow())
            ctypes.c_void_p.from_address(self.view + auto_source.LMU_WINDOW_AT).value = hwnd
        else:
            ctypes.c_int.from_address(self.view).value = 2          # header: version
            ctypes.c_int.from_address(self.view + 4).value = 1      # status: connected

    def close(self) -> None:
        """Say the game has closed, then let go. Another program that opened the map meanwhile (a race
        engineer started with --source auto, or the start window) keeps it there after this one lets
        go, so the game is marked closed first, as the games do: iRacing's "connected" bit is cleared
        and LMU's map names no window. Otherwise the update gate would stay shut, and that program
        would go on seeing a game, until it closed the map itself."""
        if getattr(self, "view", None):
            if self.game == "lmu":
                ctypes.c_void_p.from_address(self.view + auto_source.LMU_WINDOW_AT).value = 0
            else:
                ctypes.c_int.from_address(self.view + 4).value = 0     # status: not connected
            self.k.UnmapViewOfFile(self.view)
            self.view = None
        if getattr(self, "handle", None):
            self.k.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game", choices=["lmu", "iracing"])
    ap.add_argument("--seconds", type=float, default=None, help="take it away after this long (default: on Enter)")
    args = ap.parse_args(argv)
    try:
        fake = FakeGameMap(args.game)
    except (RuntimeError, OSError) as exc:
        print(exc)
        return 1
    with fake:
        print(f"{fake.name} is there: the updater's game gate is closed.")
        try:
            if args.seconds is not None:
                time.sleep(args.seconds)
            else:
                input("Press Enter to take it away. ")
        except (KeyboardInterrupt, EOFError):
            pass
    print("Taken away: the gate opens again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
