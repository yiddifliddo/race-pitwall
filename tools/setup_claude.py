"""Set up the optional Claude link: Anthropic's package and your API key.

    python tools/setup_claude.py            from the project folder: install the package if
                                            needed (or update it if it is too old), then
                                            add your key (typed hidden)
    python tools/setup_claude.py --check    only say what is set up (changes nothing)
    python tools/setup_claude.py --remove   delete the saved key

The key is checked with Anthropic first (a free look-up, no tokens), then saved as your
Windows user's ANTHROPIC_API_KEY, the same as setting it by hand in "Edit environment
variables for your account". It is never printed, logged or written to a file here.
The main page of the running app has the same "Add key" box (on the PC running the app).

Exit code 0 when it worked (with --check: when the link is ready), 1 when not.
"""
from __future__ import annotations

import argparse
import getpass
import importlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from race_engineer import claude_key  # noqa: E402
from race_engineer.strategist import CRED_ENV, CRED_SAVED, MODEL, request_params, resolve_credentials  # noqa: E402

WHERE_TO_GET_A_KEY = f"""\
Where to get a key:
  - Make one at {claude_key.KEYS_URL}
    (the Claude Console, platform.claude.com). It is separate from claude.ai and has
    its own billing: it needs credit before a key works.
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


def report(sdk, store, environ, out) -> bool:
    """Say what is set up, never the key itself. True when the link has a package and a key."""
    old = sdk is not None and too_old(sdk)
    if sdk is None:
        out("Claude's package: not installed")
    else:
        version = getattr(sdk, "__version__", "?")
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


def main(argv=None, *, run=subprocess.run, ask=getpass.getpass, store=None, importer=import_anthropic,
         environ=None, out=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--check", action="store_true", help="only say what is set up")
    what.add_argument("--remove", action="store_true", help="delete the saved key")
    args = ap.parse_args(argv)
    environ = os.environ if environ is None else environ
    store = store if store is not None else claude_key.default_store()

    if args.check:
        return 0 if report(importer(), store, environ, out) else 1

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
        out("A race engineer that is running keeps using it until you remove it on the main page or restart it.")
        return 0

    sdk = importer()
    if sdk is None:
        if not install(run, out):
            return 1
        sdk = importer()
        if sdk is None:
            out("The package installed but cannot be loaded yet. Run this again.")
            return 1
        out(f"Claude's package is installed (version {getattr(sdk, '__version__', '?')}).")
    elif too_old(sdk):
        # The old version stays loaded in this window; it is only used for the key check below.
        if not install(run, out, upgrade=True):
            return 1
        out("Claude's package is updated.")
    else:
        out(f"Claude's package is installed (version {getattr(sdk, '__version__', '?')}).")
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
    out("Start (or restart) the race engineer: its start-up message should say \"Claude link: ready (saved key)\".")
    out("A race engineer that is already running does not see it until it restarts. Adding the key on its")
    out("main page instead uses it at once.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
