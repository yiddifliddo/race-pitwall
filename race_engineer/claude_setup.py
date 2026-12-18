"""Set up the optional Claude link: Anthropic's package and your API key.

One implementation for both ways in:

    python tools/setup_claude.py [--check | --remove]           from source
    RaceEngineer.exe --setup-claude [--check | --remove]         the download
                                                                ("Set up Claude link.bat")

With no option: make sure the package is there, say where to get a key, ask for it (typed
hidden), check it with Anthropic (a free look-up, no tokens) and save it as the Windows user's
ANTHROPIC_API_KEY, the same as setting it by hand in "Edit environment variables for your
account". --check only says what is set up (changes nothing). --remove deletes the saved key.

From source, a missing package is installed with pip (or updated, if it is too old). The
download has the package built in and never runs pip.

The key is never printed, logged or written to a file here. The Setup page (/setup) of the running
app has the same "Add key" box (on the PC running the app). Exit code 0 when it worked (with
--check: when the link is ready), 1 when not.
"""
from __future__ import annotations

import argparse
import getpass
import importlib
import os
import subprocess
import sys

from . import claude_key
from .strategist import CRED_ENV, CRED_SAVED, MODEL, request_params, resolve_credentials

RELEASES_URL = "https://github.com/yiddifliddo/race-pitwall/releases"

WHERE_TO_GET_A_KEY = f"""\
Where to get a key:
  - Make one at {claude_key.KEYS_URL}
    (the Claude Console, platform.claude.com). It is separate from claude.ai and has
    its own billing: it needs credit before a key works.
  - Each call Claude answers costs a little of that credit. The app asks at most once
    every 20 seconds, and only when the race changes. Start it with --no-claude to stop.
  - Instead of a key, signing in through your browser with Anthropic's command-line
    tool also works: ant auth login. Then you need no key here.
  - Never paste a key into a chat, an issue or a file in the project."""


def import_anthropic():
    """The `anthropic` module, or None when it is not installed."""
    importlib.invalidate_caches()
    try:
        return importlib.import_module("anthropic")
    except ImportError:
        return None


def too_old(sdk) -> bool:
    """The installed package cannot send the app's request (it is older than the request needs)."""
    return claude_key.package_too_old(sdk, request_params("", "low"))


def install(run, out, upgrade=False) -> bool:
    """From source only: pip install (or update) the package. Never called in the download."""
    cmd = [sys.executable, "-m", "pip", "install", *(["-U"] if upgrade else []), "anthropic"]
    if upgrade:
        out("Claude's package (anthropic) is too old for the Claude link. Updating it now with:")
    else:
        out("Claude's package (anthropic) is not installed. Installing it now with:")
    out("  " + " ".join(cmd))
    try:
        done = run(cmd)
    except OSError as exc:
        out(f"Could not run pip: {exc}")
        return False
    if done.returncode != 0:
        out(f"pip could not {'update' if upgrade else 'install'} it (see above). Nothing else was changed.")
        return False
    return True


def report(sdk, store, environ, out, frozen=False) -> bool:
    """Say what is set up, never the key itself. True when the link has a package and a key."""
    old = sdk is not None and too_old(sdk)
    version = getattr(sdk, "__version__", "?")
    if sdk is None:
        out("Claude's package: not included in this build" if frozen else "Claude's package: not installed")
    elif frozen:
        out(f"Claude's package: built in, version {version}"
            + (" - too old for the Claude link: download the latest zip" if old else ""))
    else:
        out(f"Claude's package: installed, version {version}"
            + (f" - too old for the Claude link: {claude_key.UPGRADE_HINT}" if old else ""))
    credential, _ = resolve_credentials(environ, store)
    if credential == CRED_SAVED:
        out("Key: a saved key (your Windows user's ANTHROPIC_API_KEY)")
    elif credential == CRED_ENV:
        out("Key: ANTHROPIC_API_KEY is set in this window (not the saved one)")
    else:
        out("Key: none found (a browser sign-in with ant auth login may still work)")
    return sdk is not None and not old and credential is not None


def _package(importer, run, out, frozen):
    """The `anthropic` module, ready for the key check, or None (and why, said) when it is not.
    From source a missing or too old package is installed or updated with pip; the download
    has it built in, so there it only says so."""
    sdk = importer()
    if frozen:
        if sdk is None:
            out("Claude's package is not included in this build, so the Claude link cannot work here.")
            out(f"Download the latest zip from {RELEASES_URL}")
            return None
        if too_old(sdk):
            out("The Claude package built into this program is too old for the Claude link.")
            out(f"Download the latest zip from {RELEASES_URL}")
            return None
        out(f"Claude's package is built into this program (version {getattr(sdk, '__version__', '?')}).")
        return sdk
    if sdk is None:
        if not install(run, out):
            return None
        sdk = importer()
        if sdk is None:
            out("The package installed but cannot be loaded yet. Run this again.")
            return None
        out(f"Claude's package is installed (version {getattr(sdk, '__version__', '?')}).")
    elif too_old(sdk):
        # The old version stays loaded in this window; it is only used for the key check below.
        if not install(run, out, upgrade=True):
            return None
        out("Claude's package is updated.")
    else:
        out(f"Claude's package is installed (version {getattr(sdk, '__version__', '?')}).")
    return sdk


def main(argv=None, *, frozen=None, prog=None, run=subprocess.run, ask=getpass.getpass, store=None,
         importer=import_anthropic, environ=None, out=print) -> int:
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    ap = argparse.ArgumentParser(prog=prog, description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--check", action="store_true", help="only say what is set up")
    what.add_argument("--remove", action="store_true", help="delete the saved key")
    args = ap.parse_args(argv)
    environ = os.environ if environ is None else environ
    store = store if store is not None else claude_key.default_store()

    if args.check:
        return 0 if report(importer(), store, environ, out, frozen) else 1

    if args.remove:
        try:
            removed = store.remove()
        except claude_key.NotSupported as exc:
            out(str(exc))
            return 1
        except OSError:
            out("Could not remove the saved key (Windows refused).")
            return 1
        out("The saved key is removed." if removed else "There was no saved key.")
        if environ.get(claude_key.ENV_NAME):
            out("This window still has ANTHROPIC_API_KEY until it is closed; new windows will not.")
        if removed:
            out("A race engineer that is running stops using it by itself within about 10 seconds"
                " (unless ANTHROPIC_API_KEY is set in its own window).")
        return 0

    sdk = _package(importer, run, out, frozen)
    if sdk is None:
        return 1
    out("")
    out(WHERE_TO_GET_A_KEY)
    out("")
    try:
        key = ask("Paste your API key and press Enter (it will not show): ").strip()
    except (EOFError, KeyboardInterrupt):
        out("")
        out("No key entered. Nothing was changed.")
        return 1
    if not key:
        out("No key entered. Nothing was changed.")
        return 1
    if not claude_key.valid_format(key):
        out(claude_key.BAD_FORMAT + ". Nothing was changed.")
        return 1
    out("Checking the key with Anthropic...")
    outcome, message = claude_key.check_key(key, sdk, MODEL)
    if outcome != "ok":
        out(f"{message}. Nothing was saved.")
        return 1
    try:
        store.save(key)
    except claude_key.NotSupported as exc:
        out(str(exc))
        return 1
    except OSError:
        out("Anthropic accepted the key, but Windows would not save it. Nothing was saved.")
        return 1
    out("Anthropic accepted the key, and it is saved for your Windows user.")
    out("A race engineer that is already running picks it up by itself within about 10 seconds:")
    out("its Setup page then says \"Claude link: Ready (saved key)\". Nothing to restart.")
    return 0
