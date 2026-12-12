"""Start the race engineer.

    python run.py                    simulated race at 20x speed, this PC only
    python run.py --lan              also reachable from another PC or tablet on the same network;
                                     the address to type there is printed at start-up
    python run.py --speed 1          simulated race in real time
    python run.py --source lmu       live Le Mans Ultimate (start it before or after the game)
    python run.py --voice on         speak the pit calls in the simulator too

The packaged app (RaceEngineer.exe) starts with --source lmu --lan, and keeps its logs and
track maps in the folder it is in. RaceEngineer.exe --source sim runs the demo race.

Pages: /  the full screen     /pit  the big pit screen for driving     /review  past laps
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from race_engineer import __version__
from race_engineer.server import App, serve

PACKAGED = getattr(sys, "frozen", False)          # running as RaceEngineer.exe, not from source
HOME = Path(sys.executable).parent if PACKAGED else Path(".")


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)    # the address lines appear at once, even in a log file
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["sim", "lmu"], default="lmu" if PACKAGED else "sim")
    ap.add_argument("--speed", type=float, default=20.0, help="simulator time multiplier")
    ap.add_argument("--race-minutes", type=float, default=120.0, help="simulated race length")
    ap.add_argument("--tyre-sets", type=int, default=4, help="tyre sets allowed for the race, 0 = unlimited")
    ap.add_argument("--port", type=int, default=8765)
    lan = ap.add_mutually_exclusive_group()
    lan.add_argument("--lan", action="store_true", default=PACKAGED,
                     help="allow other devices on the network to connect" + (" (on by default)" if PACKAGED else ""))
    lan.add_argument("--no-lan", dest="lan", action="store_false", help="this PC only")
    ap.add_argument("--no-claude", action="store_true", help="never call Claude; show calculated plans only")
    ap.add_argument("--logs", default=str(HOME / "logs"), help="folder for lap-by-lap race logs")
    ap.add_argument("--tracks", default=str(HOME / "tracks"), help="folder for track maps recorded from the live game")
    ap.add_argument("--no-web-api", action="store_true",
                    help="live game: read shared memory only, never ask the game's web API (no tyre count or pit timing)")
    ap.add_argument("--voice", choices=["on", "off"], default=None,
                    help="speak pit calls through this PC's speakers (default: on with the live game, off in the simulator)")
    ap.add_argument("--version", action="version", version=f"Race engineer {__version__}")
    args = ap.parse_args()
    voice = args.voice == "on" if args.voice else args.source == "lmu"

    if args.source == "sim":
        from race_engineer.simulator import Simulator

        def make_source():
            return Simulator(race_minutes=args.race_minutes, speed=args.speed)
    else:
        from race_engineer.lmu_source import LmuSource

        def make_source():
            return LmuSource(cache_dir=args.tracks, **({"web_api_port": None} if args.no_web_api else {}))

    print(f"Race engineer {__version__} ({'live Le Mans Ultimate' if args.source == 'lmu' else 'simulated race'})")
    app = App(make_source, log_dir=args.logs, tyre_sets=args.tyre_sets or None,
              use_claude=not args.no_claude, restart_after_finish=args.source == "sim", voice=voice)
    serve(app, "0.0.0.0" if args.lan else "127.0.0.1", args.port)


def _pause(message: str) -> None:
    try:
        input(message)
    except (EOFError, KeyboardInterrupt):        # started from a script with no keyboard: just close
        pass


def run_packaged() -> None:
    """Double-clicked: keep the window open on an error, or the tester never sees what went wrong."""
    try:
        main()
    except SystemExit as exc:
        if exc.code not in (0, None):
            _pause("\nPress Enter to close this window.")
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        _pause("\nSomething went wrong (details above). Press Enter to close this window.")
        raise SystemExit(1)


if __name__ == "__main__":
    run_packaged() if PACKAGED else main()
