r"""Keys for the race engineer while driving: lock a plan, unlock it, read the plans out, say the last
call again, the voice on or off, the tyre, temperature, gaps, pace, sector, consistency and
track limits reports, and Ask Bernie.
Any key a Stream Deck "Hotkey" button sends works the same.

The suggested keys (SUGGESTED, December 2026) were tested on the sim PC in Le Mans Ultimate, in Windows
and with the overlays, and matched on a Stream Deck:

    Plan A Shift+[   Plan B Shift+-   Plan C Shift+B   Undercut Shift+'   Cover Ctrl+[   Unlock Alt+'
    Read the plans out Shift+\   Say the last call again Ctrl+\   Voice on or off Alt+\
    Tyre report Alt+8   Temperatures Ctrl+'   Gaps Shift+G   Pace Shift+D   Sectors Shift+X
    Consistency Shift+U   Track limits Shift+8   Ask Bernie ` (the backtick, alone)

Le Mans Ultimate ignores Shift, Ctrl and Alt: Shift+P is P to it (Pit Request), Shift+A is A
(Throttle), Shift+C changes the camera, ] toggles the cursor, the comma and full stop are steering in
the default map (the comma changed the field of view in testing) and / is Launch Control. P, S and K
come from the driver's testing; the rest from the game's Presets\keyboard.json. So every suggested key is on a key it leaves alone; Right Shift and Right Ctrl
change its MFD pages, so the keys are pressed with the left ones. The punctuation keys are named as on
a US keyboard; a character is looked up on the layout in use (_layout_vk), so on another layout it
may be another key. A suggested key the layout cannot type (the [ of a German keyboard needs AltGr)
is left off (suggested()), and so is one the saved keys already use for another action (load()).

Track limits, Shift+8 (added December 2026, not yet pressed in the game): Le Mans Ultimate's active
and default keyboard maps on the sim PC leave the 8 key alone (its DirectInput code 9 is in neither),
as they do the tyre report's Alt+8. A figure is the same key on every layout, unlike the punctuation.
The five keys free in both games with any modifier (', \ with Shift, Ctrl or Alt) are all taken, so
it is on a figure: iRacing's published template has no Shift+8, and Windows, Steam, Discord and AMD
use none. The one doubt is iRacing's: there a figure alone can be a chat message (the sim PC's old
iRacing controls send "Ok" on 8), and whether Shift+8 also sends it was not tried; 8 shares that
doubt with Alt+8 rather than adding another figure.

Ask Bernie, the backtick ` pressed alone (added December 2026): the one suggested key with no
Shift, Ctrl or Alt. The key under Esc was checked free in Le Mans Ultimate (in neither keyboard map),
iRacing (not in its published template; its chat is T), Windows, Discord, Steam, SimHub, the Stream
Deck app and G HUB. On a US keyboard it is VK_OEM_3 (0xC0); on a UK one the same key is VK_OEM_8
(0xDF), and _layout_vk finds it either way, so "`" reads back as "`" (said "backtick"). A Stream
Deck Hotkey button sends it as the key named QuoteLeft (Backquote), with no modifier. A second press
while the plan is on offer locks it (bernie.py).

The keys are watched, never taken: every key still reaches the game and every other program
(a low-level keyboard hook that passes each key on, not RegisterHotKey, which would stop
capital B being typed anywhere). By default they only count while Le Mans Ultimate or
iRacing is the window in front, so typing "B" in a chat window changes nothing.

The same actions can be sent to POST /api/key {"action": "plan_a"} from this PC (server.py).
Settings are kept in settings.json under "keys": {"on": true, "game_only": true,
"bind": {"plan_a": "Shift+[", ...}}; the start window edits them, and its "Suggested keys" button
fills in this set.
"""
from __future__ import annotations

import queue
import re
import sys
import threading
from typing import Callable

# The actions, in the order the start window lists them, with the words it shows.
ACTIONS = {
    "plan_a": "Plan A", "plan_b": "Plan B", "plan_c": "Plan C",
    "undercut": "Undercut", "cover": "Cover", "unlock": "Unlock the plan",
    "plans": "Read the plans out", "repeat": "Say the last call again", "voice": "Voice on or off",
    "tyres": "Tyre report", "temps": "Track and air temperatures", "gaps": "Gaps now",
    "pace": "Pace", "sectors": "Sector times", "consistency": "Consistency", "limits": "Track limits now",
    "ask": "Ask Bernie",
}
PLAN_IDS = {"plan_a": "A", "plan_b": "B", "plan_c": "C", "undercut": "U", "cover": "D"}
# The suggested keys, for every action: free in Le Mans Ultimate (none is on a key its controls use,
# whatever Shift, Ctrl or Alt is held), in Windows and with the overlays on the sim PC (see above).
SUGGESTED = {"plan_a": "Shift+[", "plan_b": "Shift+-", "plan_c": "Shift+B", "undercut": "Shift+'",
             "cover": "Ctrl+[", "unlock": "Alt+'", "plans": "Shift+\\", "repeat": "Ctrl+\\",
             "voice": "Alt+\\", "tyres": "Alt+8", "temps": "Ctrl+'", "gaps": "Shift+G", "pace": "Shift+D",
             "sectors": "Shift+X", "consistency": "Shift+U", "limits": "Shift+8", "ask": "`"}
DEFAULT_BIND = SUGGESTED          # a driver with no saved keys starts with the suggested ones
DEFAULTS = {"on": True, "game_only": True, "bind": dict(DEFAULT_BIND)}
# The games' programs: the keys only count while one of these is the window in front (game_only).
GAME_PROGRAMS = {"le mans ultimate.exe", "iracingsim64dx11.exe", "iracingsim64.exe"}

MODS = ("Ctrl", "Alt", "Shift", "Win")
_MOD_NAMES = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "windows": "Win"}
# Windows virtual-key codes for the named keys: letters, digits, F1-F24, the number pad, arrows and the rest.
VK: dict[str, int] = {}
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK[_c] = ord(_c)
for _n in range(1, 25):
    VK[f"F{_n}"] = 0x6F + _n
for _n in range(10):
    VK[f"NumPad{_n}"] = 0x60 + _n
VK.update({"Space": 0x20, "Home": 0x24, "End": 0x23, "Insert": 0x2D, "Delete": 0x2E,
           "PageUp": 0x21, "PageDown": 0x22, "Up": 0x26, "Down": 0x28, "Left": 0x25, "Right": 0x27,
           "Pause": 0x13, "ScrollLock": 0x91, "NumPad*": 0x6A, "NumPadPlus": 0x6B, "NumPad-": 0x6D,
           "NumPad.": 0x6E, "NumPad/": 0x6F})
_NAME_OF_VK = {v: k for k, v in VK.items()}
# The punctuation keys. Their codes depend on the keyboard layout, so on Windows a character is looked
# up on the layout in use (VkKeyScanW); these are the US and UK codes, used elsewhere and as a fallback.
PUNCT = {"-": 0xBD, "=": 0xBB, ",": 0xBC, ".": 0xBE, "/": 0xBF, ";": 0xBA, "[": 0xDB, "]": 0xDD,
         "'": 0xDE, "`": 0xC0, "\\": 0xDC}
# The characters typed with Shift on those keys (US and UK); "{" is written Shift+[.
SHIFTED = {"{": "[", "}": "]", "_": "-", "<": ",", ">": ".", "?": "/", ":": ";", '"': "'", "~": "`",
           "|": "\\"}
# Every punctuation ("OEM") key code a layout can use.
_PUNCT_VKS = set(range(0xBA, 0xC1)) | set(range(0xDB, 0xE0)) | {0xE2}
# A punctuation key whose character cannot be written back on this layout is written with a word
# ("LeftBracket" where that key types a letter), or Key<code> ("Key222") when there is no word.
_PUNCT_WORD = {0xBD: "Minus", 0xBB: "Plus", 0xBC: "Comma", 0xBE: "Period", 0xBF: "Slash",
               0xBA: "Semicolon", 0xDB: "LeftBracket", 0xDD: "RightBracket"}
# Words for keys that are awkward to write ("+" joins the keys, so the = and + key is "Plus").
_WORDS = {"minus": 0xBD, "equals": 0xBB, "plus": 0xBB, "comma": 0xBC, "period": 0xBE, "dot": 0xBE,
          "fullstop": 0xBE, "slash": 0xBF, "semicolon": 0xBA, "leftbracket": 0xDB, "rightbracket": 0xDD,
          "uparrow": 0x26, "downarrow": 0x28, "leftarrow": 0x25, "rightarrow": 0x27,
          "numpadminus": 0x6D, "numpadmultiply": 0x6A, "numpaddivide": 0x6F, "numpaddecimal": 0x6E}
_WORDS.update({f"key{v}": v for v in _PUNCT_VKS})
_VK_NAMES = {k.lower(): v for k, v in VK.items()} | _WORDS
# Keys Windows changes before the race engineer sees them: Shift with a number-pad figure or its dot
# comes in as Home, End, Delete and so on; Ctrl with Pause comes in as Break.
_NO_SHIFT = {VK[f"NumPad{n}"] for n in range(10)} | {VK["NumPad."]}
USABLE = "A-Z, 0-9, F1-F24, NumPad0-9, arrows, - = , . / ; [ ] { } and more"
# How the keys are said aloud when the plans are read out.
_SPOKEN = {"-": "minus", "=": "equals", "Plus": "plus", ",": "comma", ".": "dot", "/": "slash",
           ";": "semicolon", "[": "left bracket", "]": "right bracket", "'": "quote", "#": "hash",
           "`": "backtick", "\\": "backslash", "NumPad*": "number pad star", "NumPad-": "number pad minus",
           "NumPadPlus": "number pad plus", "NumPad/": "number pad slash", "NumPad.": "number pad dot",
           "Minus": "minus", "Comma": "comma", "Period": "dot", "Slash": "slash", "Semicolon": "semicolon",
           "LeftBracket": "left bracket", "RightBracket": "right bracket", "ScrollLock": "scroll lock",
           "PageUp": "page up", "PageDown": "page down"}


def _layout_vk(ch: str) -> tuple[int, bool] | None:
    """The code of the punctuation key that types `ch` on this PC's keyboard layout, and whether Shift
    is needed for it; None if it needs Ctrl or AltGr, or the layout has no such key."""
    if sys.platform != "win32":
        if ch in PUNCT:
            return PUNCT[ch], False
        return (PUNCT[SHIFTED[ch]], True) if ch in SHIFTED else None
    import ctypes
    r = ctypes.windll.user32.VkKeyScanW(ord(ch))
    if r == -1 or r & 0xFF00 not in (0, 0x100) or r & 0xFF not in _PUNCT_VKS:
        return None
    return r & 0xFF, bool(r & 0x100)


def _layout_char(vk: int) -> str | None:
    """The character a punctuation key types without Shift on this PC's layout, when that character
    reads back as the same key ("[" on a US keyboard; nothing for the German ü key)."""
    if sys.platform == "win32":
        import ctypes
        c = ctypes.windll.user32.MapVirtualKeyW(vk, 2) & 0x7FFF    # MAPVK_VK_TO_CHAR
        ch = chr(c) if 32 < c < 127 and not chr(c).isalnum() else None
    else:
        ch = next((k for k, v in PUNCT.items() if v == vk), None)
    if ch is None or ch == "+" or _layout_vk(ch) != (vk, False):
        return None
    return ch


def parse_combo(text: str) -> tuple[frozenset[str], int]:
    """"Shift+A" -> ({"Shift"}, 0x41). Raises ValueError with plain words when it is not a key."""
    s = re.sub(r"(?i)numpad\+", "NumPadPlus", re.sub(r"\s+", "", str(text)))
    if s.endswith("+") and (len(s) == 1 or s[-2] == "+"):     # "Ctrl++": the last + is the key
        s = s[:-1] + "Plus"
    parts = s.split("+")
    if not s or not all(parts):
        raise ValueError(f'"{text}" is not a key: write it like Shift+B or Ctrl+Alt+F5')
    *mods, key = parts
    out = set()
    for m in mods:
        name = _MOD_NAMES.get(m.lower())
        if name is None:
            raise ValueError(f'"{m}" in "{text}" is not Ctrl, Alt, Shift or Win')
        out.add(name)
    vk = _VK_NAMES.get(key.lower())
    if vk is None and len(key) == 1 and key.isprintable() and not key.isalnum() and ord(key) < 0x10000:
        found = _layout_vk(key)            # a character typed with Shift ("{") is Shift and its key ("[")
        if found:
            vk = found[0]
            if found[1]:
                out.add("Shift")
    if vk is None:
        raise ValueError(f'"{key}" in "{text}" is not a key that can be used ({USABLE})')
    if "Shift" in out and vk in _NO_SHIFT:
        raise ValueError(f'"{text}" cannot be used: Windows turns Shift with a number-pad key into another key')
    if "Ctrl" in out and vk == VK["Pause"]:
        raise ValueError(f'"{text}" cannot be used: Windows turns Ctrl+Pause into Break')
    return frozenset(out), vk


def key_name(vk: int) -> str:
    """The name a key is written with ("A", "F5", "-"); it always reads back as the same key."""
    name = _NAME_OF_VK.get(vk)
    if name is None and vk in _PUNCT_VKS:
        name = _layout_char(vk) or _PUNCT_WORD.get(vk) or f"Key{vk}"
    return name or f"Key{vk}"


def spoken(name: str) -> str:
    """A key's name as said aloud ("-" -> "minus")."""
    return _SPOKEN.get(name, name)


def format_combo(mods, vk: int) -> str:
    return "+".join([m for m in MODS if m in mods] + [key_name(vk)])


def normal(text: str) -> str:
    """The combination written the standard way ("shift + a" -> "Shift+A"); "" stays "" (no key)."""
    if not str(text).strip():
        return ""
    return format_combo(*parse_combo(text))


def suggested() -> dict:
    """The suggested keys (SUGGESTED) written as they read on this PC's keyboard layout; a key the
    layout cannot type (the [ of a German keyboard needs AltGr) is "" (no key)."""
    out = {}
    for action, combo in SUGGESTED.items():
        try:
            out[action] = normal(combo)
        except ValueError:
            out[action] = ""
    return out


def load(settings: dict) -> dict:
    """The "keys" entry of settings.json on top of the suggested keys; anything wrong is left out.
    An action the driver saved keeps the driver's key, even saved as none ("")."""
    saved = settings.get("keys") if isinstance(settings, dict) else None
    default = suggested()
    out = {"on": DEFAULTS["on"], "game_only": DEFAULTS["game_only"], "bind": dict(default)}
    if not isinstance(saved, dict):
        return out
    for k in ("on", "game_only"):
        if isinstance(saved.get(k), bool):
            out[k] = saved[k]
    bind = saved.get("bind")
    if isinstance(bind, dict):
        kept = set()                     # the actions with a key the driver saved
        for action in ACTIONS:
            if action in bind and isinstance(bind[action], str):
                try:
                    out["bind"][action] = normal(bind[action])
                    kept.add(action)
                except ValueError:
                    pass
        # A suggested key the saved keys already use for another action is left off (a suggested
        # key for an action the driver never saved, such as one added in a new version, never takes
        # a key the driver set for something else).
        for action, combo in default.items():
            if combo and action not in kept and any(a != action and out["bind"].get(a) == combo
                                                    for a in out["bind"]):
                out["bind"][action] = ""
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
