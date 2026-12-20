"""Run the game data saved beside an error through a fresh race engineer, to see the fault again.

    python tools/replay_error.py logs/error-data-20261220-213000.json

The app writes such a file (driver, team and car names removed) each time its screens say "Data
stopped" (race_engineer/debuglog.py). This feeds its few updates, in order, to a new Engineer that
writes no logs and no track files, and prints where it fails. An error that needs what the app had
learnt earlier in the session will not show: the file holds the last updates only, and this says so.
Exit code 1 when the error shows again, 0 when it does not, 2 for a file that cannot be read.
"""
from __future__ import annotations

import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import debuglog                     # noqa: E402
from race_engineer.engineer import Engineer            # noqa: E402


def replay(path) -> int:
    try:
        header, snaps = debuglog.load_error_data(path)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Cannot read {Path(path).name}: {type(exc).__name__}: {exc}")
        return 2
    print(f"{Path(path).name}: version {header.get('version')}, saved {header.get('saved')}")
    print(f"The error then: {header.get('error')}")
    with tempfile.TemporaryDirectory() as tmp:
        eng = Engineer(log_dir=None, tracks_dir=Path(tmp))
        for n, snap in enumerate(snaps, 1):
            try:
                eng.update(snap)
            except Exception as exc:                   # noqa: BLE001 - this is what we came to see
                print(f"Update {n} of {len(snaps)} fails: {type(exc).__name__}: {exc}")
                for f in traceback.extract_tb(exc.__traceback__):
                    print(f"  {Path(f.filename).name}:{f.lineno} in {f.name}: {f.line}")
                return 1
    print(f"No error in these {len(snaps)} updates: the fault needs what the app had learnt before them.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(replay(sys.argv[1]))
