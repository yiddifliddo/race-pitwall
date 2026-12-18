"""Set up the Piper voice for running from source (the packaged app has it built in).

    python tools/setup_voice.py            from the project folder, once (about 100 MB to download)

What it does, all inside the project folder:
  1. Makes a separate Python environment, .venv-voice, with sherpa-onnx 1.13.8 (the speech
     engine, Apache-2.0, with espeak-ng inside, GPL-3.0) and onnx (for step 3 only). The race
     engineer itself stays standard-library only: it runs the voice as a separate helper process.
  2. Downloads the voice en_GB-vctk-medium (VCTK, CC BY 4.0) from the official Piper voices on
     Hugging Face, and espeak-ng's data from the sherpa-onnx releases on GitHub, and checks them
     against known SHA-256 sums.
  3. Converts the voice for sherpa-onnx (tools/voice_convert.py) into voices/en_GB-vctk-medium/,
     with its MODEL_CARD, config, tokens and the English part of espeak-ng's data.
  4. Checks it: the helper says one line in dry-run (written to a WAV file, never played).

Both .venv-voice and voices/ are in .gitignore: the 73 MB voice is never committed. Run it again
to repair a broken set-up; --force starts again from nothing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv-voice"
VOICES = ROOT / "voices"
NAME = "en_GB-vctk-medium"
VOICE_DIR = VOICES / NAME
DOWNLOADS = VOICES / "_download"
HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/vctk/medium/"
ESPEAK = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/espeak-ng-data.tar.bz2"
# Exact versions, so the conversion is the same every time: sherpa-onnx (2.x dropped the espeak
# front end Piper needs), onnx (the conversion only) and the packages onnx brings with it, as checked
# in December 2026 (the converted voice was byte-identical across clean set-ups with these).
PACKAGES = ["sherpa-onnx==1.13.8", "onnx==1.23.2",
            "numpy==2.5.5", "protobuf==7.37.0", "ml_dtypes==0.7.0", "typing_extensions==4.16.0"]
# The files as checked when the voice was chosen (December 2026). If Hugging Face changes them,
# the set-up stops rather than install a voice nobody has listened to or checked the licence of.
FILES = {
    f"{NAME}.onnx": (HF + f"{NAME}.onnx", "fc3d92d266b1a6c03af2a38215e0eee430ca7fb360f641d7c3dcb17c7670c0f3"),
    f"{NAME}.onnx.json": (HF + f"{NAME}.onnx.json", "8cc5a7678bf893c35cb6fde5d0812fb7e2b63e1eef54db250afd525277471f2d"),
    "MODEL_CARD": (HF + "MODEL_CARD", "ab7216e9aba1f493781c47fabab1078eeae2ea2b1ec29e41653249b007b959c0"),
    "espeak-ng-data.tar.bz2": (ESPEAK, "4135ccf82e1f40613491c0874d4945ae9e9c7840933d8e25a6f9e003d9ebf533"),
}
# espeak-ng's data, English only (all the voice needs; the whole set is 18 MB, this under 1 MB).
ESPEAK_KEEP = ("phondata", "phondata-manifest", "phonindex", "phontab", "intonations", "en_dict", "lang", "voices")


def venv_python() -> Path:
    return VENV / "Scripts" / "python.exe" if os.name == "nt" else VENV / "bin" / "python"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(name: str, ignore_sums: bool) -> Path:
    url, want = FILES[name]
    path = DOWNLOADS / name
    if path.is_file() and sha256(path) == want:
        print(f"  {name}: already downloaded")
        return path
    print(f"  {name}: downloading from {url}")
    tmp = path.with_suffix(path.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "race-engineer-setup"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as f:
        shutil.copyfileobj(resp, f, 1 << 20)
    got = sha256(tmp)
    if got != want and not ignore_sums:
        tmp.unlink()
        raise SystemExit(f"{name} is not the file that was checked (SHA-256 {got}, expected {want}).\n"
                         "The voice on Hugging Face may have been updated. Stopping; nothing was installed.")
    os.replace(tmp, path)
    return path


def make_venv() -> None:
    py = venv_python()
    if not py.is_file():
        print(f"Making {VENV.name} (a separate Python environment for the voice)...")
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    print("Installing " + ", ".join(PACKAGES) + " into it...")
    subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", *PACKAGES], check=True)


def install_espeak(archive: Path, dest: Path) -> None:
    with tempfile.TemporaryDirectory(dir=DOWNLOADS) as tmp:
        with tarfile.open(archive, "r:bz2") as t:
            t.extractall(tmp, filter="data")
        src = Path(tmp) / "espeak-ng-data"
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        for item in ESPEAK_KEEP:
            s = src / item
            if s.is_dir():
                shutil.copytree(s, dest / item)
            else:
                shutil.copy2(s, dest / item)


def convert(files: dict[str, Path]) -> None:
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    out = subprocess.run([str(venv_python()), "-I", str(ROOT / "tools" / "voice_convert.py"),
                          str(files[f"{NAME}.onnx"]), str(files[f"{NAME}.onnx.json"]),
                          str(VOICE_DIR / f"{NAME}.onnx"), str(VOICE_DIR / "tokens.txt")],
                         check=True, capture_output=True, text=True)
    info = json.loads(out.stdout.strip().splitlines()[-1])
    print(f"  converted: {info['meta']['n_speakers']} speakers, {len(info['clusters'])} vowel clusters merged")
    shutil.copy2(files[f"{NAME}.onnx.json"], VOICE_DIR / f"{NAME}.onnx.json")
    shutil.copy2(files["MODEL_CARD"], VOICE_DIR / "MODEL_CARD")
    install_espeak(files["espeak-ng-data.tar.bz2"], VOICE_DIR / "espeak-ng-data")
    lines = ["Where these files come from (made by tools/setup_voice.py):", ""]
    for name, (url, _) in FILES.items():
        lines.append(f"{name}\n  {url}\n  SHA-256 {sha256(files[name])}")
    lines += ["", f"{NAME}.onnx here is the original with sherpa-onnx's metadata added and the vowel-cluster",
              "merge put in front (tools/voice_convert.py); tokens.txt is made from the config's phoneme_id_map;",
              "espeak-ng-data is the English part of espeak-ng's data (GPL-3.0)."]
    (VOICE_DIR / "SOURCE.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def check() -> float:
    """The helper says one line in dry-run (to a WAV file); returns how long that line took."""
    with tempfile.TemporaryDirectory() as out:
        env = dict(os.environ, RACE_ENGINEER_VOICE_DRYRUN=out, RACE_ENGINEER_VOICE_DRYRUN_TIMESCALE="0.01")
        cmd = [str(venv_python()), "-I", str(ROOT / "race_engineer" / "voice_helper.py"), "--voice-dir", str(VOICE_DIR)]
        req = {"id": 1, "say": "Box this lap. Fuel, sixty-four litres. New tyres.", "speaker": "p254",
               "speed": 0.85, "urgent": True}
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, input=json.dumps(req) + "\n", capture_output=True, text=True, env=env, timeout=120)
        msgs = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        ready = next((m for m in msgs if m.get("ready")), None)
        playing = next((m for m in msgs if m.get("status") == "playing"), None)
        wavs = list(Path(out).glob("*.wav"))
        if not ready or not playing or not wavs:
            raise SystemExit("The voice check failed:\n" + proc.stdout + proc.stderr)
        print(f"  check: voice loaded in {ready['load_s']} s; a {playing['audio_s']} s box call made in "
              f"{playing['synth_s']} s ({time.perf_counter() - t0:.1f} s in all); nothing was played")
        return playing["synth_s"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="remove .venv-voice and voices/ first")
    ap.add_argument("--keep-downloads", action="store_true", help="keep voices/_download (about 80 MB)")
    ap.add_argument("--ignore-checksums", action="store_true",
                    help="install even if the downloaded files differ from the checked ones (not advised)")
    args = ap.parse_args()
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10 or later is needed.")
    if args.force:
        for d in (VENV, VOICES):
            if d.exists():
                shutil.rmtree(d)
    make_venv()
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    print("Downloading the voice and espeak-ng's data...")
    files = {name: download(name, args.ignore_checksums) for name in FILES}
    print(f"Converting the voice for sherpa-onnx into {VOICE_DIR.relative_to(ROOT)}...")
    convert(files)
    print("Checking it (dry-run, no sound)...")
    check()
    if not args.keep_downloads:
        shutil.rmtree(DOWNLOADS, ignore_errors=True)
    print("Done. The race engineer now uses the Piper voice (p254, speed 0.85) unless told otherwise:")
    print("  python run.py --voice on      or pick another voice in the start window.")


if __name__ == "__main__":
    main()
