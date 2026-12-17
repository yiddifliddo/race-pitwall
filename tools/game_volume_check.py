"""List the sound of every program in the Windows volume mixer, on every active output device:
its process, its state and its volume. Read only: nothing is changed.

    python tools/game_volume_check.py

It checks that the race engineer can see the mixer (race_engineer/ducking.py lowers the game's
own volume while a call is said). Le Mans Ultimate or iRacing shows as "game" once it has played
a sound. Standard library only, Windows only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer.ducking import CoreAudioMixer, is_game  # noqa: E402


def main() -> int:
    if sys.platform != "win32":
        print("Windows only.")
        return 1
    mixer = CoreAudioMixer()
    try:
        rows = mixer.all_sessions()
    finally:
        mixer.close()
    print(f"{len(rows)} sound sessions on the active output devices (read only, nothing changed):")
    print(f"{'device':>6}  {'pid':>6}  {'state':<8}  {'volume':>6}  process (as its sound session names it)")
    for r in sorted(rows, key=lambda r: (r["device"], r["process"].lower(), r["pid"])):
        game = "  (game)" if is_game(r["process"]) else ""
        print(f"{r['device']:>6}  {r['pid']:>6}  {r['state']:<8}  {r['volume']:>6.3f}  {r['process']}"
              f" ({r.get('session_name') or '-'}){game}")
    if mixer.unnamed:
        print(f"Programs Windows would not name: process {', '.join(str(p) for p in sorted(mixer.unnamed))}")
    if not any(is_game(r["process"]) for r in rows):
        print("No game session: Le Mans Ultimate or iRacing is not running, or has not played a sound yet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
