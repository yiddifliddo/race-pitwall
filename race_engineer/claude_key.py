"""Where the Claude link's API key is kept, and how a new key is checked before it is kept.

The key is kept as the Windows user's own environment variable ANTHROPIC_API_KEY (in the
registry under HKEY_CURRENT_USER\\Environment), the same place as setting it by hand in
Windows' "Edit environment variables for your account". Programs started afterwards see it.
The app also reads it from there at start-up, so it finds the key even when it is started
from a window opened before the key was saved. An app that is already running looks again
every few seconds (strategist.Strategist.refresh), so a key saved by tools/setup_claude.py
or the download's "Set up Claude link.bat" (RaceEngineer.exe --setup-claude) is picked up by
itself; a key added on its Setup page (/setup) or in the start window is used at once.

Nothing here ever prints, logs or returns the key itself. The store and the check take their
Windows and Anthropic parts as arguments, so the tests use fakes and never touch the real
registry or the network.
"""
from __future__ import annotations

import inspect
import re
import sys

ENV_NAME = "ANTHROPIC_API_KEY"
KEYS_URL = "https://platform.claude.com/settings/keys"
MIN_LEN, MAX_LEN = 20, 300
# The key is added with the same double-click file in the download and from source: the download's
# runs RaceEngineer.exe --setup-claude (the package built in), the project folder's runs
# tools/setup_claude.py with this PC's Python (and installs the package first when it is missing).
SETUP_BAT = "Set up Claude link.bat"
PACKAGED_HINT = f'double-click "{SETUP_BAT}"'
# From source with no package: the same double-click file, which installs it before asking for the key.
INSTALL_HINT = PACKAGED_HINT


def setup_hint(frozen: bool) -> str:
    """How to add a key: double-click "Set up Claude link.bat", which is in the download's folder and
    in the project folder alike, so a driver reads the same words either way. (`frozen` is kept for
    the callers; the words no longer depend on it.)"""
    return PACKAGED_HINT


# What check_key() says, by outcome. None of them includes the key.
REJECTED = "Anthropic did not accept that key"
UNREACHABLE = "Could not reach Anthropic to check the key - try again"
NOT_INSTALLED = f"Claude's package is not installed: {INSTALL_HINT}"
BAD_FORMAT = f"That does not look like an API key: one line of {MIN_LEN} to {MAX_LEN} characters, no spaces"
# A 402 billing_error: the key is real, but its Console account has no credit to spend.
NO_CREDIT = "No credit on the Claude Console account - add some at platform.claude.com"
UPGRADE_HINT = "run python -m pip install -U anthropic"
TOO_OLD = f"Claude's package is too old: {UPGRADE_HINT}"


def is_billing_error(exc) -> bool:
    """A 402 `billing_error` from Anthropic: no credit (the Python package has no class for it)."""
    return getattr(exc, "status_code", None) == 402 or getattr(exc, "type", None) == "billing_error"


def package_too_old(sdk, request: dict) -> bool:
    """True when this version of Anthropic's package cannot send `request` through
    client.beta.messages.create: an older one has no `fallbacks`, say, and refuses the call
    with a TypeError. False when it can, or when it cannot tell. Nothing is sent: the client
    is only made to read the method's arguments, with a placeholder instead of a key."""
    try:
        client = sdk.Anthropic(api_key="placeholder-not-a-key", timeout=20.0, max_retries=0)
        params = inspect.signature(client.beta.messages.create).parameters
    except Exception:
        return False
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return False
    return not all(name in params for name in request)


class NotSupported(OSError):
    """Saving the key is only done on Windows."""


def valid_format(key) -> bool:
    """One line of 20 to 300 printable characters with no spaces: what an API key looks like.
    Anything else is refused before it goes near Anthropic or the registry."""
    return (isinstance(key, str) and MIN_LEN <= len(key) <= MAX_LEN
            and all(33 <= ord(c) <= 126 for c in key))


def scrub(text: str, *secrets: str | None) -> str:
    """Text safe to show: any of the secrets in it replaced. Belt and braces, for error text
    that comes from somewhere else."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[key]")
    return _KEY_LIKE.sub("[key]", text)


_KEY_LIKE = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")


class RegistryStore:
    """ANTHROPIC_API_KEY in HKEY_CURRENT_USER\\Environment, the Windows user's environment.

    `winreg` and `broadcast` can be replaced (the tests use a fake registry); by default they
    are Python's winreg and a WM_SETTINGCHANGE "Environment" message to every window, so
    programs started afterwards (Explorer, new PowerShell windows) see the change."""

    SUBKEY = "Environment"

    def __init__(self, winreg=None, broadcast=None):
        if winreg is None:
            import winreg                            # Windows only; default_store() checks first
        self.winreg = winreg
        self.broadcast = broadcast if broadcast is not None else broadcast_environment_change

    def _open(self, write: bool):
        w = self.winreg
        access = w.KEY_READ | (w.KEY_SET_VALUE if write else 0)
        return w.OpenKey(w.HKEY_CURRENT_USER, self.SUBKEY, 0, access)

    def read(self) -> str | None:
        """The saved key, or None. Never shown anywhere: only handed to Anthropic's package."""
        try:
            with self._open(write=False) as k:
                value, _kind = self.winreg.QueryValueEx(k, ENV_NAME)
        except FileNotFoundError:
            return None
        return value.strip() if isinstance(value, str) and value.strip() else None

    def save(self, key: str) -> None:
        if not valid_format(key):
            raise ValueError(BAD_FORMAT)
        w = self.winreg
        with self._open(write=True) as k:
            try:
                _old, kind = w.QueryValueEx(k, ENV_NAME)      # keep the kind a value made by hand has
            except FileNotFoundError:
                kind = w.REG_SZ
            if kind not in (w.REG_SZ, w.REG_EXPAND_SZ):
                kind = w.REG_SZ
            w.SetValueEx(k, ENV_NAME, 0, kind, key)
        self.broadcast()

    def remove(self) -> bool:
        """Delete the saved key. False if there was none."""
        with self._open(write=True) as k:
            try:
                self.winreg.DeleteValue(k, ENV_NAME)
            except FileNotFoundError:
                return False
        self.broadcast()
        return True


class UnsupportedStore:
    """Anywhere but Windows: nothing is saved; set ANTHROPIC_API_KEY yourself."""

    MESSAGE = "Saving the key is only supported on Windows. Set ANTHROPIC_API_KEY yourself instead."

    def read(self) -> str | None:
        return None

    def save(self, key: str) -> None:
        raise NotSupported(self.MESSAGE)

    def remove(self) -> bool:
        raise NotSupported(self.MESSAGE)


def default_store(platform: str | None = None):
    return RegistryStore() if (platform or sys.platform) == "win32" else UnsupportedStore()


def broadcast_environment_change(timeout_ms: int = 500) -> None:
    """Tell running programs the user's environment changed (as Windows' own settings page does).
    Each window gets `timeout_ms` to answer and hung ones are skipped; a failure is ignored,
    since the key is saved either way and new programs read it from the registry."""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        send = user32.SendMessageTimeoutW
        send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR,
                         wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
        send.restype = wintypes.LPARAM
        result = ctypes.c_size_t()
        HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x001A, 0x0002
        send(HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", SMTO_ABORTIFHUNG, timeout_ms,
             ctypes.byref(result))
    except Exception:
        pass


def check_key(key: str, sdk, model: str) -> tuple[str, str]:
    """Ask Anthropic whether it accepts `key`, before it is saved: (outcome, message).

    Outcome is "ok", "rejected", "unreachable", "not_installed" or "error". It looks up the
    model the app uses (models.retrieve), which uses no tokens and costs nothing. `sdk` is the
    `anthropic` module, or None when it is not installed. Only "ok" means save it."""
    if sdk is None:
        return "not_installed", NOT_INSTALLED
    if not valid_format(key):
        return "error", BAD_FORMAT
    try:
        client = sdk.Anthropic(api_key=key, timeout=20.0, max_retries=1)
        client.models.retrieve(model)
    except (sdk.AuthenticationError, sdk.PermissionDeniedError):
        return "rejected", REJECTED
    except sdk.APIConnectionError:                  # a timeout too: it is one of these
        return "unreachable", UNREACHABLE
    except sdk.NotFoundError:
        return "error", f"Anthropic accepted the key but does not offer {model} to it"
    except sdk.RateLimitError:
        return "error", "Anthropic is busy (rate limited) - try again in a minute"
    except sdk.APIStatusError as exc:
        if is_billing_error(exc):                    # trying again will not help until credit is added
            return "error", NO_CREDIT
        return "error", f"Anthropic could not check the key (error {getattr(exc, 'status_code', '?')}) - try again"
    except Exception as exc:                         # the message is not shown: it might hold anything
        return "error", f"Could not check the key ({type(exc).__name__}) - try again"
    return "ok", "Anthropic accepted the key"
