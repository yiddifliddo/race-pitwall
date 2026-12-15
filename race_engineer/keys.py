"""Keys that pick the plan while driving: Shift+A, Shift+B and Shift+C by default, and any key a
Stream Deck "Hotkey" button sends.

The keys are watched, never taken: every key still reaches the game and every other program
(a low-level keyboard hook that passes each key on, not RegisterHotKey, which would stop
capital A, B and C being typed anywhere). By default they only count while Le Mans Ultimate or
iRacing is the window in front, so typing "A" in a chat window changes nothing.

The same actions can be sent to POST /api/key {"action": "plan_a"} from this PC (server.py).
Settings are kept in settings.json under "keys": {"on": true, "game_only": true,
"bind": {"plan_a": "Shift+A", ...}}; the start window edits them.
"""
from __future__ import annotations

import queue
import sys
import threading
from typing import Callable

# The actions, in the order the start window lists them, with the words it shows.
ACTIONS = {
    "plan_a": "Plan A", "plan_b": "Plan B", "plan_c": "Plan C",
    "undercut": "Undercut", "cover": "Cover", "unlock": "Unlock the plan",
    "plans": "Read the plans out", "repeat": "Say the last call again", "voice": "Voice on or off",
    "tyres": "Tyre report", "temps": "Track and air temperatures",
}
PLAN_IDS = {"plan_a": "A", "plan_b": "B", "plan_c": "C", "undercut": "U", "cover": "D"}
DEFAULT_BIND = {"plan_a": "Shift+A", "plan_b": "Shift+B", "plan_c": "Shift+C"}
DEFAULTS = {"on": True, "game_only": True, "bind": dict(DEFAULT_BIND)}
# The games' programs: the keys only count while one of these is the window in front (game_only).
GAME_PROGRAMS = {"le mans ultimate.exe", "iracingsim64dx11.exe", "iracingsim64.exe"}

MODS = ("Ctrl", "Alt", "Shift", "Win")
_MOD_NAMES = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "windows": "Win"}
# Windows virtual-key codes for the keys that can be used: letters, digits, F1-F24, the number pad.
VK: dict[str, int] = {}
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK[_c] = ord(_c)
for _n in range(1, 25):
    VK[f"F{_n}"] = 0x6F + _n
for _n in range(10):
    VK[f"NumPad{_n}"] = 0x60 + _n
VK.update({"Space": 0x20, "Home": 0x24, "End": 0x23, "Insert": 0x2D, "Delete": 0x2E,
           "PageUp": 0x21, "PageDown": 0x22})
_VK_NAMES = {k.lower(): k for k in VK}
_NAME_OF_VK = {v: k for k, v in VK.items()}


def parse_combo(text: str) -> tuple[frozenset[str], int]:
    """"Shift+A" -> ({"Shift"}, 0x41). Raises ValueError with plain words when it is not a key."""
    parts = [p.strip() for p in str(text).replace(" ", "").split("+")]
    if not text or not all(parts):
        raise ValueError(f'"{text}" is not a key: write it like Shift+A or Ctrl+Alt+F5')
    *mods, key = parts
    out = set()
    for m in mods:
        name = _MOD_NAMES.get(m.lower())
        if name is None:
            raise ValueError(f'"{m}" in "{text}" is not Ctrl, Alt, Shift or Win')
        out.add(name)
    name = _VK_NAMES.get(key.lower())
    if name is None:
        raise ValueError(f'"{key}" in "{text}" is not a key that can be used (A-Z, 0-9, F1-F24, NumPad0-9, ...)')
    return frozenset(out), VK[name]


def format_combo(mods, vk: int) -> str:
    return "+".join([m for m in MODS if m in mods] + [_NAME_OF_VK[vk]])


def normal(text: str) -> str:
    """The combination written the standard way ("shift + a" -> "Shift+A"); "" stays "" (no key)."""
    if not str(text).strip():
        return ""
    return format_combo(*parse_combo(text))


def load(settings: dict) -> dict:
    """The "keys" entry of settings.json on top of the defaults; anything wrong is left out."""
    saved = settings.get("keys") if isinstance(settings, dict) else None
    out = {"on": DEFAULTS["on"], "game_only": DEFAULTS["game_only"], "bind": dict(DEFAULT_BIND)}
    if not isinstance(saved, dict):
        return out
    for k in ("on", "game_only"):
        if isinstance(saved.get(k), bool):
            out[k] = saved[k]
    bind = saved.get("bind")
    if isinstance(bind, dict):
        for action in ACTIONS:
            if action in bind and isinstance(bind[action], str):
                try:
                    out["bind"][action] = normal(bind[action])
                except ValueError:
                    pass
    return out


def problems(bind: dict) -> list[str]:
    """Plain-words problems with a set of keys: not a key, or one key for two actions."""
    out, seen = [], {}
    for action, text in bind.items():
        if not text:
            continue
        try:
            combo = normal(text)
        except ValueError as exc:
            out.append(f"{ACTIONS.get(action, action)}: {exc}")
            continue
        if combo in seen:
            out.append(f"{combo} is set for both {ACTIONS[seen[combo]]} and {ACTIONS.get(action, action)}.")
        seen[combo] = action
    return out


class KeyWatcher:
    """Watches the keyboard on its own thread and calls `on_action(action)` (on another thread, so the
    keyboard is never held up) when a set combination is pressed. Keys are passed on, never taken."""

    def __init__(self, bind: dict, on_action: Callable[[str], None], game_only: bool = True,
                 foreground: Callable[[], str] | None = None):
        self.combos = {}
        for action, text in bind.items():
            if text and action in ACTIONS:
                self.combos[parse_combo(text)] = action
        self.on_action = on_action
        self.game_only = game_only
        self.foreground = foreground or foreground_program
        self.problem: str | None = None
        self.running = False
        self._down: set[int] = set()
        self._jobs: queue.Queue = queue.Queue()
        self._thread_id = None
        self._hook = None
        self._proc = None

    def status(self) -> dict:
        return {"on": self.running, "problem": self.problem, "game_only": self.game_only,
                "keys": {a: format_combo(*c) for c, a in self.combos.items()}}

    # -- what a key press does (separate from Windows, for the tests) ------------------------------
    def key_down(self, vk: int, mods: frozenset) -> str | None:
        """A key went down with these modifiers held: the action to run, if any. A key held down
        (Windows repeats it) counts once."""
        if vk in self._down:
            return None
        self._down.add(vk)
        action = self.combos.get((frozenset(mods), vk))
        if action is None:
            return None
        if self.game_only and self.foreground().lower() not in GAME_PROGRAMS:
            return None
        self._jobs.put(action)
        return action

    def key_up(self, vk: int) -> None:
        self._down.discard(vk)

    def _work(self) -> None:
        while True:
            action = self._jobs.get()
            if action is None:
                return
            try:
                self.on_action(action)
            except Exception as exc:              # a key must never stop the watcher
                print(f"Key action {action} failed: {exc}")

    # -- Windows -------------------------------------------------------------------------------------
    def start(self) -> bool:
        """Start watching. False (with `problem` set) when it cannot, e.g. not on Windows."""
        if not self.combos:
            self.problem = "no keys set"
            return False
        if sys.platform != "win32":
            self.problem = "keys work on Windows only"
            return False
        threading.Thread(target=self._work, name="key-actions", daemon=True).start()
        ready = threading.Event()
        threading.Thread(target=self._loop, args=(ready,), name="key-watch", daemon=True).start()
        ready.wait(5)
        return self.running

    def stop(self) -> None:
        if self._thread_id is not None:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)   # WM_QUIT
        self._jobs.put(None)

    def _loop(self, ready: threading.Event) -> None:
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32

        class KBD(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        LRESULT = ctypes.c_ssize_t
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = LRESULT
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.GetAsyncKeyState.restype = ctypes.c_short

        def held(vk: int) -> bool:
            return bool(user32.GetAsyncKeyState(vk) & 0x8000)

        def proc(code, wparam, lparam):
            try:
                if code == 0:
                    kb = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
                    vk = kb.vkCode
                    if vk not in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5):
                        if wparam in (0x0100, 0x0104):              # WM_KEYDOWN, WM_SYSKEYDOWN
                            mods = frozenset(n for n, k in (("Shift", 0x10), ("Ctrl", 0x11), ("Alt", 0x12))
                                             if held(k)) | (frozenset({"Win"}) if held(0x5B) or held(0x5C)
                                                            else frozenset())
                            self.key_down(vk, mods)
                        elif wparam in (0x0101, 0x0105):            # WM_KEYUP, WM_SYSKEYUP
                            self.key_up(vk)
            except Exception:
                pass
            return user32.CallNextHookEx(None, code, wparam, lparam)   # always pass the key on

        self._proc = HOOKPROC(proc)
        self._thread_id = kernel32.GetCurrentThreadId()
        self._hook = user32.SetWindowsHookExW(13, self._proc, None, 0)   # WH_KEYBOARD_LL
        if not self._hook:
            self.problem = f"Windows refused the keyboard watch (error {ctypes.get_last_error() or 'unknown'})"
            ready.set()
            return
        self.running, self.problem = True, None
        ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(self._hook)
        self._hook, self.running = None, False


def foreground_program() -> str:
    """The program file name of the window in front ("Le Mans Ultimate.exe"), or "" if not known."""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    kernel32.OpenProcess.restype = wintypes.HANDLE
    h = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value.rsplit("\\", 1)[-1]
    finally:
        kernel32.CloseHandle(h)
