"""The Piper voice helper: a process of its own, so the race engineer never loads the speech engine.

    .venv-voice\\Scripts\\python.exe -I race_engineer\\voice_helper.py --voice-dir voices\\en_GB-vctk-medium
    voice\\RaceEngineerVoice.exe --voice-dir voice\\en_GB-vctk-medium          (the packaged app)

It loads the voice once (sherpa-onnx 1.13.8 running the Piper VITS model on the CPU, 2 threads,
with espeak-ng for the phonemes), keeps it loaded, and says lines through Windows' default sound
device (winsound, from a temporary WAV file). It keeps its own queue with the same rules as the
Windows voice (voice.Announcer): urgent, traffic and info lines; an urgent line cuts off an info
line, never another urgent one nor a traffic call; a traffic line cuts off an info line and goes
ahead of the waiting ones; a line with a stale limit not started within it is dropped; an info
line more than 8 s old when its turn comes is dropped, an urgent one more than 30 s old; a line
no longer true where the car is now ("until", voice.over()) is dropped.

stdin, one JSON object a line:
    {"id": 7, "say": "Box this lap.", "speaker": "p254", "speed": 0.85, "urgent": true}
        optional: "priority": 0-2 (2 urgent, 1 traffic, 0 info; else from "urgent"),
        "stale_s": seconds (drop it if not started by then), "tag": "traffic" (a newer line with
        the same tag drops this one while it waits), "until": {"lap": 12, "at": 12.93, "track":
        true} (drop it once the car is past that lap, that place or in the pit lane)
    {"moment": {"lap": 12, "frac": 0.81, "in_pit": false}}
                                where the car is now: a waiting line no longer true is dropped
    {"clear": "session over"}   a new session: every line still waiting is dropped (the one being
                                said finishes)
    {"cache": ["Hypercar, 3 seconds.", ...], "speaker": "p254", "speed": 0.85}
                                make these lines now and keep them (nothing is played), so they
                                start at once when said; made one at a time, and none is begun
                                while a line is waiting, being made or being said
    {"drop_info": true}         an urgent call is being said by the other voice: stop the info line
    {"quit": true}              (or close stdin)
--version: prints {"helper": "RaceEngineerVoice", "engine": "sherpa-onnx 1.13.8"} and exits 0
(the speech engine is loaded, the voice is not); exit code 2 if the engine does not load.
stdout, one JSON object a line:
    {"ready": true, "voice": ..., "load_s": ..., ...}       once the voice is loaded
    {"id": 7, "status": "queued" | "playing" | "done" | "interrupted" | "dropped" | "error", ...}
        ("playing" says "cached": true when the line was made beforehand)
    {"cached": 12}                                         lines made and kept so far
    {"error": "...", "fatal": true}                        the voice cannot be loaded (it then exits)

RACE_ENGINEER_VOICE_DRYRUN=<folder>: nothing is played. Each line is written there as a WAV file
(0001-urgent-7.wav ...), with lines.txt listing them, and "plays" for as long as the WAV lasts
(times RACE_ENGINEER_VOICE_DRYRUN_TIMESCALE, default 1, so tests can make it quicker).
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

if __package__ in (None, ""):                     # run as a script: find the race_engineer package
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer.voice import (DRYRUN_ENV, SPEAKER_ID, VOICE_NAME, Announcer, Line,  # noqa: E402
                                 clean_moment, clean_until)

THREADS = 2                                       # kept light: the game needs the CPU
CACHE_MAX = 160                                   # lines kept made (the traffic calls need about 20, the
                                                  # stopped or slow car calls 28: hazards.phrases)
CACHE_TEXT_MAX = 200
CACHE_WAIT_S = 0.05                               # how often it looks whether the voice is quiet again


class Synth:
    """The Piper voice, loaded once."""

    def __init__(self, voice_dir: Path, threads: int = THREADS):
        import sherpa_onnx                        # only ever in this process
        self._so = sherpa_onnx
        self.engine = f"sherpa-onnx {getattr(sherpa_onnx, '__version__', 'unknown')}"
        config = json.loads((voice_dir / f"{VOICE_NAME}.onnx.json").read_text(encoding="utf-8"))
        self.speakers: dict = config.get("speaker_id_map", {})
        inf = config.get("inference", {})
        t0 = time.perf_counter()
        self.tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(voice_dir / f"{VOICE_NAME}.onnx"), tokens=str(voice_dir / "tokens.txt"),
                    data_dir=str(voice_dir / "espeak-ng-data"),
                    noise_scale=float(inf.get("noise_scale", 0.333)),       # the model card's defaults
                    noise_scale_w=float(inf.get("noise_w", 0.5)),
                    length_scale=float(inf.get("length_scale", 1.0))),
                num_threads=threads, provider="cpu"),
            max_num_sentences=1))
        self.load_s = time.perf_counter() - t0
        self.sample_rate = self.tts.sample_rate

    def to_wav(self, text: str, speaker: str, speed: float, path: str) -> float:
        """Make the line into a WAV file; returns its length in seconds. speed 0.85 is Piper's
        length_scale 1/0.85."""
        if speaker not in self.speakers:
            raise ValueError(f"no speaker {speaker} in this voice")
        audio = self.tts.generate(text, sid=int(self.speakers[speaker]), speed=float(speed))
        if not audio.samples:
            raise ValueError("no audio made")
        self._so.write_wave(path, audio.samples, audio.sample_rate)
        return len(audio.samples) / audio.sample_rate


def wav_seconds(path: str) -> float:
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


class SoundPlayer:
    """Says lines through the default sound device with winsound (standard library), from a
    temporary WAV file. Knows when a line has finished from the WAV's length."""

    def __init__(self, synth, *, clock=time.monotonic, sound=None, workdir: str | None = None):
        self.synth, self.clock = synth, clock
        if sound is None:
            import winsound as sound              # Windows only, standard library
        self.sound = sound
        self.workdir = workdir or tempfile.mkdtemp(prefix="race-engineer-voice-")
        self._until = 0.0
        self._files: list[str] = []
        self._n = 0
        # Lines made beforehand (cache()): (text, speaker, speed) -> (path, seconds). The speech engine
        # makes one line at a time, so the lock keeps a line being cached and one being said apart.
        self._cache: dict = {}
        self._synth_lock = threading.Lock()

    def cache(self, text: str, speaker: str, speed: float) -> bool:
        """Make a line now and keep it. False if it is kept already or there is no room."""
        key = (text, speaker, round(float(speed), 3))
        if key in self._cache or len(self._cache) >= CACHE_MAX:
            return False
        path = os.path.join(self.workdir, f"cache-{len(self._cache) + 1}.wav")
        with self._synth_lock:
            seconds = self.synth.to_wav(text, speaker, speed, path)
        self._cache[key] = (path, seconds)
        return True

    @property
    def cached(self) -> int:
        return len(self._cache)

    def prepare(self, line: Line) -> dict:
        kept = self._cache.get((line.text, line.speaker, round(float(line.speed), 3)))
        if kept is not None:                      # made beforehand: starts at once, and is kept
            return {"path": kept[0], "seconds": kept[1], "line": line, "keep": True,
                    "info": {"synth_s": 0.0, "audio_s": round(kept[1], 2), "cached": True}}
        self._n += 1
        path = os.path.join(self.workdir, f"line-{self._n}.wav")
        t0 = time.perf_counter()
        with self._synth_lock:
            seconds = self.synth.to_wav(line.text, line.speaker, line.speed, path)
        return {"path": path, "seconds": seconds, "line": line,
                "info": {"synth_s": round(time.perf_counter() - t0, 3), "audio_s": round(seconds, 2)}}

    def start(self, handle: dict) -> None:
        s = self.sound
        s.PlaySound(handle["path"], s.SND_FILENAME | s.SND_ASYNC | s.SND_NODEFAULT)
        self._until = self.clock() + handle["seconds"] + 0.05
        if not handle.get("keep"):                # a kept line is never removed
            self._files.append(handle["path"])
        while len(self._files) > 2:               # the one playing is never removed
            try:
                os.remove(self._files.pop(0))
            except OSError:
                pass

    def busy(self) -> bool:
        return self.clock() < self._until

    def stop(self) -> None:
        self.sound.PlaySound(None, 0)             # stops what winsound is playing
        self._until = 0.0

    def close(self) -> None:
        try:
            self.stop()
        except Exception:                         # noqa: BLE001
            pass
        shutil.rmtree(self.workdir, ignore_errors=True)


class DryRunSound:
    """Stands in for winsound in dry-run: each line "played" is copied into the folder, nothing is heard."""
    SND_FILENAME, SND_ASYNC, SND_NODEFAULT = 0x20000, 0x1, 0x2

    def __init__(self, folder: str):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.n = 0
        self.current: dict | None = None

    def PlaySound(self, path, flags):             # noqa: N802 - winsound's name
        if path is None:
            return
        self.n += 1
        line = self.current["line"] if self.current else None
        kind = "info" if line is None else {2: "urgent", 1: "traffic"}.get(line.rank, "info")
        name = f"{self.n:04d}-{kind}-{line.id if line else 0}.wav"
        shutil.copyfile(path, os.path.join(self.folder, name))
        with open(os.path.join(self.folder, "lines.txt"), "a", encoding="utf-8") as f:
            f.write(f"{name}\t{line.text if line else ''}\n")


class DryRunPlayer(SoundPlayer):
    def __init__(self, synth, folder: str, *, timescale: float = 1.0, clock=time.monotonic):
        super().__init__(synth, clock=clock, sound=DryRunSound(folder))
        self.timescale = timescale

    def start(self, handle: dict) -> None:
        self.sound.current = handle
        super().start(dict(handle, seconds=handle["seconds"] * self.timescale))


class Output:
    """JSON lines on stdout, one writer at a time."""

    def __init__(self, stream):
        self.stream, self.lock = stream, threading.Lock()

    def __call__(self, obj: dict) -> None:
        with self.lock:
            self.stream.write(json.dumps(obj) + "\n")
            self.stream.flush()


def serve(stdin, emit, player, *, clock=time.monotonic) -> int:
    """Read requests until stdin closes or {"quit": true}."""
    def event(line, status, info):
        emit({"id": line.id, "status": status, **info})

    announcer = Announcer(player, clock=clock, on_event=event)
    # Lines to make beforehand, one at a time on a thread of their own, so reading stdin never waits.
    todo: queue.Queue = queue.Queue()

    def make_kept() -> None:
        while True:
            job = todo.get()
            if job is None:
                return
            text, speaker, speed = job
            while not announcer.idle():           # a line to say goes first: it needs the speech engine
                time.sleep(CACHE_WAIT_S)
            try:
                if player.cache(text, speaker, speed):
                    emit({"cached": player.cached})
            except Exception as exc:              # noqa: BLE001 - a line that cannot be made is made when said
                emit({"cache_error": f"{type(exc).__name__}: {exc}"})

    if hasattr(player, "cache"):
        threading.Thread(target=make_kept, daemon=True, name="cache").start()
    try:
        for raw in stdin:
            raw = raw.strip()
            if not raw:
                continue
            try:
                req = json.loads(raw)
            except ValueError:
                emit({"error": "not JSON"})
                continue
            if not isinstance(req, dict):
                emit({"error": "not a JSON object"})
                continue
            if req.get("quit"):
                break
            if req.get("drop_info"):
                announcer.cut_info("an urgent call went to the other voice")
                continue
            if "moment" in req:                   # where the car is: a line no longer true is dropped
                announcer.set_moment(clean_moment(req["moment"]))
                continue
            if "clear" in req:                    # a new session: every line still waiting is dropped
                why = req["clear"] if isinstance(req["clear"], str) and 0 < len(req["clear"]) <= 40 else "session over"
                announcer.clear(why)
                continue
            voice_ok = (isinstance(req.get("speaker"), str) and SPEAKER_ID.match(req["speaker"])
                        and isinstance(req.get("speed"), (int, float)) and not isinstance(req["speed"], bool)
                        and 0.3 <= req["speed"] <= 3.0)
            if "cache" in req:
                texts = req["cache"]
                if not (voice_ok and isinstance(texts, list)
                        and all(isinstance(t, str) and t.strip() and len(t) <= CACHE_TEXT_MAX for t in texts)):
                    emit({"cache_error": "bad request"})
                    continue
                if hasattr(player, "cache"):
                    for text in texts[:CACHE_MAX]:
                        todo.put((text.strip(), req["speaker"], float(req["speed"])))
                continue
            ok = isinstance(req.get("id"), int) and isinstance(req.get("say"), str) and req["say"].strip() and voice_ok
            if not ok:
                emit({"id": req.get("id"), "status": "error", "error": "bad request"})
                continue
            emit({"id": req["id"], "status": "queued"})
            prio, stale, tag = req.get("priority"), req.get("stale_s"), req.get("tag")
            announcer.add(Line(
                req["say"].strip(), bool(req.get("urgent")), clock(), req["id"], req["speaker"], float(req["speed"]),
                priority=prio if prio in (0, 1, 2) and not isinstance(prio, bool) else None,
                stale_s=float(stale) if isinstance(stale, (int, float)) and not isinstance(stale, bool)
                and 0.1 <= stale <= 60.0 else None,
                tag=tag if isinstance(tag, str) and 0 < len(tag) <= 32 else None,
                until=clean_until(req.get("until"))))
    finally:
        todo.put(None)
        # Let a line already being said finish (a box call said just before the app closed), briefly.
        end = time.monotonic() + 15.0
        while not announcer.idle() and time.monotonic() < end:
            time.sleep(0.05)
        announcer.close()
    return 0


def version_line() -> dict:
    """--version: the speech engine loads (its DLLs too) and says its version; no voice is loaded and
    nothing is said. The updater's self-test of a new version runs it, so antivirus scans the voice
    program then, not at race time."""
    import sherpa_onnx
    return {"helper": "RaceEngineerVoice", "engine": f"sherpa-onnx {getattr(sherpa_onnx, '__version__', 'unknown')}"}


def main(argv: list[str] | None = None) -> int:
    if "--version" in (sys.argv[1:] if argv is None else argv):
        try:
            print(json.dumps(version_line()))
        except Exception as exc:                  # noqa: BLE001 - the self-test reads the exit code
            print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
            return 2
        return 0
    ap = argparse.ArgumentParser(description="The race engineer's Piper voice helper.")
    ap.add_argument("--voice-dir", required=True, type=Path)
    ap.add_argument("--threads", type=int, default=THREADS)
    args = ap.parse_args(argv)
    sys.stdin.reconfigure(encoding="utf-8-sig")   # a byte-order mark first (PowerShell sends one) is skipped
    sys.stdout.reconfigure(encoding="utf-8")
    emit = Output(sys.stdout)
    try:
        synth = Synth(args.voice_dir, args.threads)
    except Exception as exc:                      # noqa: BLE001 - reported to the app, which says so
        emit({"error": f"cannot load the voice from {args.voice_dir}: {type(exc).__name__}: {exc}", "fatal": True})
        return 2
    dry = os.environ.get(DRYRUN_ENV)
    if dry:
        scale = float(os.environ.get(DRYRUN_ENV + "_TIMESCALE", "1") or 1)
        player = DryRunPlayer(synth, dry, timescale=scale)
    else:
        player = SoundPlayer(synth)
    emit({"ready": True, "voice": VOICE_NAME, "engine": synth.engine, "load_s": round(synth.load_s, 2),
          "sample_rate": synth.sample_rate,
          "speakers": len(synth.speakers), "threads": args.threads, "dry_run": bool(dry)})
    try:
        return serve(sys.stdin, emit, player)
    finally:
        player.close()


if __name__ == "__main__":
    sys.exit(main())
