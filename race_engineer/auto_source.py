"""Use whichever game is running: Le Mans Ultimate or iRacing.

`--source auto` (the packaged app's default) waits until one of the two games
publishes its shared memory, then reads that one. Each poll it checks the game it
is reading is still there; if that game has gone, or has nothing to show while the
other game has, it switches. The game is part of `session_id`, so a switch
always starts a fresh session in the app.

The check only opens each game's shared memory for reading, the same way the
readers do. Each reader is made the first time its game is seen and then kept, so
a track map it is recording survives a switch and back.
"""
from __future__ import annotations

import ctypes
import struct
import sys
from ctypes import c_size_t, c_ulong, c_void_p

from .model import Snapshot, SourceNotReady

WAITING = "Waiting for Le Mans Ultimate or iRacing. Start one, then join a session."
LMU_MAP = "LMU_Data"
IRACING_MAP = "Local\\IRSDKMemMapFileName"
# Where LMU's map keeps the game's window handle: SharedMemoryGeneric's 16 event words (64 bytes),
# gameVersion and FFBTorque (4 bytes each), then ApplicationStateV01.mAppWindow (lmu_source.py).
LMU_WINDOW_AT = 72

_FILE_MAP_READ = 0x0004
_k32 = None


def _api():
    global _k32
    if _k32 is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenFileMappingW.restype = c_void_p
        k32.OpenFileMappingW.argtypes = [c_ulong, ctypes.c_int, ctypes.c_wchar_p]
        k32.MapViewOfFile.restype = c_void_p
        k32.MapViewOfFile.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong, c_size_t]
        k32.UnmapViewOfFile.argtypes = [c_void_p]
        k32.CloseHandle.argtypes = [c_void_p]
        _k32 = k32
    return _k32


def peek(map_name: str, n: int = 0) -> bytes | None:
    """The first `n` bytes of a shared memory mapping, read-only; None if it does not exist."""
    if sys.platform != "win32":
        return None
    k32 = _api()
    handle = k32.OpenFileMappingW(_FILE_MAP_READ, 0, map_name)
    if not handle:
        return None
    try:
        if n <= 0:
            return b""
        view = k32.MapViewOfFile(handle, _FILE_MAP_READ, 0, 0, 0)
        if not view:
            return None
        try:
            return ctypes.string_at(view, n)
        finally:
            k32.UnmapViewOfFile(view)
    finally:
        k32.CloseHandle(handle)


def lmu_running(map_name: str = LMU_MAP) -> bool:
    return peek(map_name) is not None


def lmu_window_alive(map_name: str = LMU_MAP) -> bool:
    """LMU's map is there and the game window it names (SharedMemoryGeneric.appInfo.mAppWindow) is
    open. The map outlives the game while another program keeps it open, but the window it names is
    then closed (lmu_source.read_raw checks the same). The updater's game gate uses this, and
    tools/fake_game_map.py writes a live window into its stand-in map so the gate closes."""
    size = ctypes.sizeof(c_void_p)
    head = peek(map_name, LMU_WINDOW_AT + size)
    if not head or len(head) < LMU_WINDOW_AT + size:
        return False
    hwnd = int.from_bytes(head[LMU_WINDOW_AT:LMU_WINDOW_AT + size], "little")
    if not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32")
        user32.IsWindow.argtypes = [c_void_p]
        return bool(user32.IsWindow(hwnd))
    except (OSError, AttributeError):
        return False


def iracing_running(map_name: str = IRACING_MAP) -> bool:
    """iRacing's mapping is there and its header says the sim is connected."""
    head = peek(map_name, 8)
    return bool(head) and len(head) == 8 and bool(struct.unpack("<ii", head)[1] & 1)


class AutoSource:
    """Reads whichever game is running. `games`: (name, is it running?, make its reader), in order of
    preference when both are."""

    def __init__(self, games):
        self.games = list(games)
        self.name: str | None = None             # the game being read now
        self.source = None
        self._made: dict = {}
        self.session_id: tuple | None = None
        self.outline_rev = 0                     # a plain number: the page compares it as one
        self._rev_key = None

    def _running(self, name: str) -> bool:
        return next(running for n, running, _make in self.games if n == name)()

    def _use(self, name: str) -> None:
        if name not in self._made:
            self._made[name] = next(make for n, _running, make in self.games if n == name)()
        self.name, self.source = name, self._made[name]

    def poll(self) -> Snapshot:
        if self.name is None or not self._running(self.name):
            live = next((n for n, running, _make in self.games if running()), None)
            if live is None:
                self.name = self.source = None
                raise SourceNotReady(WAITING)
            self._use(live)
        try:
            snap = self.source.poll()
        except SourceNotReady as not_ready:
            # Its game is there but has nothing to show (a menu, or a closed game whose memory
            # another program keeps open). If the other game is running and has something to
            # show, read that one instead; if not, stay put and keep this game's message, so
            # the screen does not flick between the two games' messages.
            other = next((n for n, running, _make in self.games if n != self.name and running()), None)
            if other is None:
                raise
            name = self.name
            self._use(other)
            try:
                snap = self.source.poll()
            except SourceNotReady:
                self._use(name)
                raise not_ready from None
        self.session_id = (self.name, getattr(self.source, "session_id", None))
        key = (self.name, getattr(self.source, "outline_rev", 0))
        if key != self._rev_key:
            self._rev_key = key
            self.outline_rev += 1
        return snap

    def track_outline(self) -> list[list[float]]:
        return self.source.track_outline() if self.source else []

    def track_extra(self) -> dict:
        return self.source.track_extra() if self.source is not None and hasattr(self.source, "track_extra") else {}

    def close(self) -> None:
        for source in self._made.values():
            if hasattr(source, "close"):
                source.close()


def make_auto(tracks: str | None = "tracks", web_api: bool = True) -> AutoSource:
    """The source --source auto uses. Each game's reader is imported only when its game is seen."""
    def lmu():
        from .lmu_source import LmuSource
        return LmuSource(cache_dir=tracks, **({} if web_api else {"web_api_port": None}))

    def iracing():
        from .iracing_source import IracingSource
        return IracingSource(cache_dir=tracks)

    return AutoSource([("lmu", lmu_running, lmu), ("iracing", iracing_running, iracing)])
