"""Start the race engineer.

    python run.py                    simulated race at 20x speed, this PC only
    python run.py --lan              also reachable from another PC or tablet on the same network;
                                     the address to type there is printed at start-up
    python run.py --speed 1          simulated race in real time
    python run.py --source lmu       live Le Mans Ultimate (start it before or after the game)
    python run.py --source iracing   live iRacing (start it before or after the game)
    python run.py --source auto      whichever of the two is running
    python run.py --voice on         speak the pit calls in the simulator too
    python run.py --voice-engine windows --voice-speed 1
                                     Windows' own voice instead of Piper, at its normal speed
    python run.py --duck-percent 40  the game 40% quieter while the engineer speaks
                                     (--duck-game off: the game's volume left alone)
    python run.py --gap-calls off --sector-calls off
                                     only the pit calls: no gaps, no fastest sectors
    python run.py --race-minutes 360 --drivers "Test Driver,Test Driver 2,Test Driver 3" --max-stint-min 120
                                     a simulated 6-hour team race with driver swaps
    python run.py --race-minutes 60 --weather "rain-at:10,dry-at:30"
                                     a simulated race with rain from minute 10 to minute 30
    python run.py --demo-spin 12     a simulated race in which your car spins on lap 12
    python tools/setup_claude.py     set up the optional Claude link (or add the key on the main page)
    python run.py --setup-claude     the same (with --check or --remove too)

The packaged app (RaceEngineer.exe) starts with --source auto --lan, and keeps its logs and
track maps in the folder it is in. RaceEngineer.exe --source sim runs the demo race.
RaceEngineer.exe --setup-claude adds the Claude link's key ("Set up Claude link.bat" runs it):
the package is built in, so nothing is installed.

Pages: /  the full screen     /pit  the big pit screen for driving     /review  past laps
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from race_engineer import __version__, claude_key, ducking, keys, traffic
from race_engineer.server import App, serve
from race_engineer.voice import (DEFAULT_SPEAKER, DEFAULT_SPEED, SPEAKER_ID, SPEED_MAX, SPEED_MIN, find_piper,
                                 saved_voice, speaker_ids)

PACKAGED = getattr(sys, "frozen", False)          # running as RaceEngineer.exe, not from source
HOME = Path(sys.executable).parent if PACKAGED else Path(".")
SOURCES = {"sim": "simulated race", "lmu": "live Le Mans Ultimate", "iracing": "live iRacing",
           "auto": "live Le Mans Ultimate or iRacing, whichever is running"}


SETUP_FLAG = "--setup-claude"


def setup_claude(argv: list[str]) -> int:
    """--setup-claude: the Claude link's key set-up (race_engineer/claude_setup.py), the same as
    python tools/setup_claude.py. Every other argument goes to it (--check, --remove). In the
    download the package is built in, so it never runs pip."""
    from race_engineer import claude_setup
    rest = [a for a in argv if a != SETUP_FLAG]
    prog = "RaceEngineer.exe --setup-claude" if PACKAGED else "python run.py --setup-claude"
    print(f"Race engineer {__version__}: Claude link set-up")
    return claude_setup.main(rest, frozen=PACKAGED, prog=prog)


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)    # the address lines appear at once, even in a log file
    if SETUP_FLAG in sys.argv[1:]:
        raise SystemExit(setup_claude(sys.argv[1:]))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=list(SOURCES), default="auto" if PACKAGED else "sim",
                    help="sim = the demo race, lmu = Le Mans Ultimate, iracing = iRacing, auto = whichever "
                         f"game is running (default: {'auto' if PACKAGED else 'sim'})")
    ap.add_argument("--speed", type=float, default=20.0, help="simulator time multiplier")
    ap.add_argument("--race-minutes", type=float, default=120.0, help="simulated race length")
    ap.add_argument("--weather", default=None, metavar='"rain-at:20,dry-at:45"',
                    help="simulator only: simulated rain, times in race minutes (rain-at:MIN[:0-1 intensity], "
                         "dry-at:MIN, start-wet:0-1)")
    ap.add_argument("--demo-spin", default=None, metavar="LAP[,LAP]",
                    help="simulator only: your car spins on these laps (LAP:0.05-0.95 for where on the lap), "
                         "losing tread unevenly and taking damage that the next stop repairs")
    follow = ap.add_mutually_exclusive_group()
    follow.add_argument("--follow-calls", dest="follow_calls", action="store_true", default=None,
                        help="simulator only: the simulated driver boxes when the screen calls a change of "
                             "tyres (on with --weather)")
    follow.add_argument("--no-follow-calls", dest="follow_calls", action="store_false",
                        help="simulator only: the simulated driver ignores tyre-change calls")
    ap.add_argument("--tyre-sets", type=int, default=4, help="tyre sets allowed for the race, 0 = unlimited")
    ap.add_argument("--port", type=int, default=8765)
    lan = ap.add_mutually_exclusive_group()
    lan.add_argument("--lan", action="store_true", default=PACKAGED,
                     help="allow other devices on the network to connect" + (" (on by default)" if PACKAGED else ""))
    lan.add_argument("--no-lan", dest="lan", action="store_false", help="this PC only")
    ap.add_argument("--no-claude", action="store_true",
                    help="never call Claude; show calculated plans only (to set the Claude link up instead, "
                         f"{claude_key.setup_hint(PACKAGED)} or add the key on the main page)")
    ap.add_argument("--setup-claude", action="store_true",
                    help="add the Claude link's API key (typed hidden), checked with Anthropic and saved for your "
                         "Windows user, then stop; with --check only say what is set up, with --remove delete "
                         "the saved key. A running race engineer picks the key up by itself")
    ap.add_argument("--logs", default=str(HOME / "logs"), help="folder for lap-by-lap race logs")
    ap.add_argument("--tracks", default=str(HOME / "tracks"),
                    help="folder for track maps recorded from the live game, and each track's pit lane as measured")
    ap.add_argument("--no-web-api", action="store_true",
                    help="Le Mans Ultimate: read shared memory only, never ask the game's web API "
                         "(no tyre count or pit timing)")
    ap.add_argument("--voice", choices=["on", "off"], default=None,
                    help="speak pit calls through this PC's speakers (default: on with a live game, off in the simulator)")
    ap.add_argument("--voice-engine", choices=["auto", "piper", "windows"], default=None,
                    help="which voice says the calls: piper = the Piper neural British voice (VCTK), windows = "
                         "Windows' own voice, auto = Piper when it is installed, else Windows (default: the "
                         "choice last made on the main page, else auto)")
    ap.add_argument("--voice-speaker", default=None, metavar="pNNN",
                    help=f"the Piper voice's VCTK speaker, e.g. p254 Surrey male, p226 Surrey male, p232 Southern "
                         f"English male, p228 Southern English female (default: the page's last choice, else "
                         f"{DEFAULT_SPEAKER})")
    ap.add_argument("--voice-speed", type=float, default=None, metavar="SPEED",
                    help=f"how fast the voice speaks, {SPEED_MIN} to {SPEED_MAX}; 1 is the voice's normal speed "
                         f"(default: the page's last choice, else {DEFAULT_SPEED})")
    ap.add_argument("--duck-game", choices=["on", "off"], default=None,
                    help="while the engineer speaks, lower the running game's own volume (Le Mans Ultimate or "
                         "iRacing, in the Windows volume mixer) and put it back after; Discord, music and the "
                         "engineer's voice are not touched (default: as saved in the start window, else on)")
    ap.add_argument("--duck-percent", default=None, metavar="0-60",
                    help=f"how much quieter the game is during a call, in percent of its own volume, 0 to "
                         f"{ducking.MAX_PERCENT} (default: as saved in the start window, else "
                         f"{ducking.DEFAULT_PERCENT})")
    ap.add_argument("--gap-calls", choices=["on", "off"], default="on",
                    help="with the voice on, say once a lap in a race the gaps to the cars one place ahead and "
                         "behind in your class, when more than 1 second (default: on; in the simulator above "
                         "--speed 1 a lap lasts seconds, so with the voice on these calls fall behind the screen)")
    ap.add_argument("--sector-calls", choices=["on", "off"], default="on",
                    help="with the voice on, say your new best sector times in the session (default: on; "
                         "falls behind the screen in the sped-up simulator, as above)")
    ap.add_argument("--plan-calls", choices=["on", "off"], default="on",
                    help="with the voice on, read the plans out once in a race when they are ready and none is "
                         "locked, and ask which one (default: on)")
    ap.add_argument("--traffic-calls", choices=["on", "off"], default=None,
                    help="with the voice on, say a faster class closing from behind (5, 3 and 1 seconds) and a "
                         "blue flag (default: as last switched on the main page, else on)")
    for opt, what in (("--lap-calls", "over the line, the lap time, the average of the last five laps and the gaps "
                                      "ahead and behind with what was gained or lost (it carries the gap call)"),
                      ("--tyre-calls", "cold tyres after a stop, when they reach the window, and a tyre report "
                                       "every 12 laps"),
                      ("--temp-calls", "the track temperature up or down more than 5 C, with the air"),
                      ("--out-calls", "a car of your class out of the race"),
                      ("--pace-calls", "every 5 laps of a stint, the pace to the car ahead and inconsistent sectors"),
                      ("--close-calls", "hold the information calls while a car is close; 'Clear.' after a pass, "
                                        "and 'Nice move, that's P5.' after an overtake"),
                      ("--limits-calls", "in Le Mans Ultimate, 'Track limits, 3 of 4.' when your track limits points "
                                         "go up, with 'Next one is a penalty.' when one point is left")):
        ap.add_argument(opt, choices=["on", "off"], default="on", help=f"with the voice on, {what} (default: on)")
    ap.add_argument("--keys", choices=["on", "off"], default=None,
                    help="keys for the race engineer while driving (Plan A, B and C on Shift+[, Shift+- and "
                         "Shift+B with the suggested keys) as set in the start window (settings.json); a Stream "
                         "Deck's Hotkey buttons can send them. They only "
                         "count while the game is the window in front, and still reach the game "
                         "(default: as saved, else on)")
    team = ap.add_argument_group(
        "team races", "Driver swaps on the pit stops. The games do not give the race's driver rules, so set them "
        "here. Le Mans Ultimate names the team from its pit menu; otherwise use --drivers. With one driver "
        "these change nothing.")
    team.add_argument("--drivers", default="", metavar='"A,B,C"',
                      help="the team's drivers, the one starting first; in the simulator the player's car "
                           "becomes a team car with these drivers")
    team.add_argument("--max-stint-min", type=float, default=None, metavar="MIN",
                      help="longest one driver may stay in the car, in minutes")
    team.add_argument("--min-drive-min", type=float, default=None, metavar="MIN",
                      help="least each driver must drive in the race, in minutes")
    team.add_argument("--share", default=None, metavar='"2,1,1"',
                      help="how to share the driving, in --drivers order (default: equally)")
    ap.add_argument("--version", action="version", version=f"Race engineer {__version__}")
    args = ap.parse_args()
    voice = args.voice == "on" if args.voice else args.source != "sim"
    from race_engineer.team import Rules, parse_names, parse_share
    try:
        share = parse_share(args.share)
    except ValueError as exc:
        ap.error(str(exc))
    for opt, value in (("--max-stint-min", args.max_stint_min), ("--min-drive-min", args.min_drive_min)):
        if value is not None and value <= 0:
            ap.error(f"{opt} must be more than 0")
    drivers = parse_names(args.drivers)
    rules = Rules(drivers=drivers, share=share,
                  max_stint_s=None if args.max_stint_min is None else args.max_stint_min * 60.0,
                  min_drive_s=None if args.min_drive_min is None else args.min_drive_min * 60.0)

    if args.source != "sim" and (args.weather or args.follow_calls is not None):
        ap.error("--weather and --follow-calls are for the simulator only (--source sim); a live game has its own weather")
    if args.source != "sim" and args.demo_spin:
        ap.error("--demo-spin is for the simulator only (--source sim)")
    # Each game's reader is imported in its own branch, so one game's code is never loaded for another.
    if args.source == "sim":
        from race_engineer.simulator import Simulator, parse_spins, parse_weather
        if args.weather:
            try:
                parse_weather(args.weather)
            except ValueError as exc:
                ap.error(f"--weather: {exc}")
        spins = None
        if args.demo_spin:
            try:
                spins = parse_spins(args.demo_spin)
            except ValueError as exc:
                ap.error(f"--demo-spin: {exc}")
        follow_calls = bool(args.weather) if args.follow_calls is None else args.follow_calls

        def make_source():
            return Simulator(race_minutes=args.race_minutes, speed=args.speed,
                             team=drivers if len(drivers) >= 2 else None,
                             weather=args.weather or None, follow_calls=follow_calls, player_spins=spins)
    elif args.source == "lmu":
        from race_engineer.lmu_source import LmuSource

        def make_source():
            return LmuSource(cache_dir=args.tracks, **({"web_api_port": None} if args.no_web_api else {}))
    elif args.source == "iracing":
        from race_engineer.iracing_source import IracingSource

        def make_source():
            return IracingSource(cache_dir=args.tracks)
    else:
        from race_engineer.auto_source import make_auto

        def make_source():
            return make_auto(tracks=args.tracks, web_api=not args.no_web_api)

    print(f"Race engineer {__version__} ({SOURCES[args.source]})")
    app = App(make_source, log_dir=args.logs, tyre_sets=args.tyre_sets or None,
              use_claude=not args.no_claude, restart_after_finish=args.source == "sim", voice=voice, team=rules,
              gap_calls=args.gap_calls == "on", sector_calls=args.sector_calls == "on",
              key_settings=key_choice(args), plan_calls=args.plan_calls == "on",
              traffic_calls=traffic_choice(args),
              radio_calls={k: getattr(args, f"{k}_calls") == "on"
                           for k in ("lap", "tyre", "temp", "out", "pace", "close", "limits")},
              tracks_dir=args.tracks, ducking_setting=ducking_choice(args, ap), **voice_choice(args, ap))
    serve(app, "0.0.0.0" if args.lan else "127.0.0.1", args.port)


def traffic_choice(args) -> bool:
    """The traffic calls: --traffic-calls, else as last switched on the main page, else on."""
    if args.traffic_calls is not None:
        return args.traffic_calls == "on"
    saved = traffic.saved_traffic(settings_path())
    return True if saved is None else saved


def ducking_choice(args, ap) -> dict:
    """The game quieter during calls: --duck-game and --duck-percent, else as saved in settings.json
    (the start window's "duck_game" and "duck_percent"), else on, 30%."""
    from race_engineer.voice import load_settings
    chosen = ducking.saved(load_settings(settings_path()))
    if args.duck_game:
        chosen["on"] = args.duck_game == "on"
    if args.duck_percent is not None:
        try:
            chosen["percent"] = ducking.check_percent(args.duck_percent)
        except ValueError as exc:
            ap.error(f"--duck-percent {exc}")
    return chosen


def settings_path() -> Path:
    """settings.json, next to the logs folder: the voice chosen on the main page is kept there."""
    return HOME / "settings.json"


def key_choice(args) -> dict:
    """The plan keys: as saved in settings.json (the start window), --keys on/off winning."""
    from race_engineer.voice import load_settings
    chosen = keys.load(load_settings(settings_path()))
    if args.keys:
        chosen["on"] = args.keys == "on"
    return chosen


def voice_choice(args, ap) -> dict:
    """The voice to start with: an option given on the command line wins, then the choice last made
    on the main page (settings.json), then the defaults (Piper p254 at 0.85 when it is installed)."""
    saved = saved_voice(settings_path())
    command, why = find_piper(HOME, PACKAGED)
    engine = args.voice_engine or saved.get("engine", "auto")
    if engine == "piper" and command is None:
        if args.voice_engine:
            ap.error(f"--voice-engine piper: {why}")
        engine = "auto"                           # chosen on the page, since removed: Windows, and say so
    speaker = args.voice_speaker or saved.get("speaker", DEFAULT_SPEAKER)
    if not SPEAKER_ID.match(speaker):
        ap.error(f"--voice-speaker {speaker}: a VCTK speaker id is p and three figures, such as p254")
    known = speaker_ids(command)
    if known and speaker not in known:
        if args.voice_speaker:
            ap.error(f"--voice-speaker {speaker}: the voice has no such speaker")
        speaker = DEFAULT_SPEAKER
    speed = args.voice_speed if args.voice_speed is not None else saved.get("speed", DEFAULT_SPEED)
    if not SPEED_MIN <= speed <= SPEED_MAX:
        ap.error(f"--voice-speed must be from {SPEED_MIN} to {SPEED_MAX}")
    return {"voice_engine": engine, "voice_speaker": speaker, "voice_speed": speed, "piper_command": command,
            "piper_reason": why, "settings_path": settings_path()}


def _pause(message: str) -> None:
    try:
        input(message)
    except (EOFError, KeyboardInterrupt):        # started from a script with no keyboard: just close
        pass


def run_packaged() -> None:
    """Double-clicked: keep the window open on an error, or the tester never sees what went wrong."""
    if SETUP_FLAG in sys.argv[1:]:
        main()                                    # "Set up Claude link.bat" pauses itself at the end
        return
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
