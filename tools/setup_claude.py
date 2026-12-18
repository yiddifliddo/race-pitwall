"""Set up the optional Claude link: Anthropic's package and your API key.

    python tools/setup_claude.py            from the project folder: install the package if
                                            needed (or update it if it is too old), then
                                            add your key (typed hidden)
    python tools/setup_claude.py --check    only say what is set up (changes nothing)
    python tools/setup_claude.py --remove   delete the saved key

The key is checked with Anthropic first (a free look-up, no tokens), then saved as your
Windows user's ANTHROPIC_API_KEY, the same as setting it by hand in "Edit environment
variables for your account". It is never printed, logged or written to a file here.
The Setup page (/setup) of the running app has the same "Add key" box (on the PC running the app).

The work is done by race_engineer/claude_setup.py, which the download's
RaceEngineer.exe --setup-claude uses too.

Exit code 0 when it worked (with --check: when the link is ready), 1 when not.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from race_engineer.claude_setup import (WHERE_TO_GET_A_KEY, import_anthropic, install, main,  # noqa: E402,F401
                                        report, too_old)

if __name__ == "__main__":
    raise SystemExit(main(prog="python tools/setup_claude.py"))
