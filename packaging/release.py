"""The release files build.ps1 makes once dist\\RaceEngineer is built: the updater's files.txt, the voice
id, the three zips, latest.json and SHA256SUMS.txt (docs/AUTO-UPDATE-PLAN.md, docs/PACKAGING.md).

    python packaging\\release.py voice-id --helper race_engineer\\voice_helper.py --voice race_engineer\\voice.py
        --model voices\\en_GB-vctk-medium --sherpa 1.13.8 --python "3.13.1 ..." --pyinstaller 6.11.1
        --out dist\\RaceEngineer\\voice\\voice-id.txt
    python packaging\\release.py publish --app dist\\RaceEngineer --dist dist --version 0.7.0
        --changelog CHANGELOG.md [--blocked 0.7.1,0.7.2] [--manual-only] [--update-test-root DIR]

publish writes, in this order:
    <app>\\files.txt                     SHA-256, size and path of every program file (updater.files_text)
    <dist>\\RaceEngineer-X.Y.Z.zip        everything, for new testers (as before)
    <dist>\\RaceEngineer-X.Y.Z-app.zip    everything except voice\\ (the updater's download)
    <dist>\\RaceEngineer-voice-<id8>.zip  voice\\ only, fetched only when the voice id changed
    <dist>\\latest.json                   what the updater reads (checked with updater.parse_manifest)
    <dist>\\SHA256SUMS.txt                for people who check by hand
With --update-test-root, latest.json, the app and voice zips and SHA256SUMS.txt are copied into that
folder too, ready for tools\\fake_release.py to serve.

Shipped track maps (tracks\\<name>.json) ARE listed in files.txt, so an update can add a map that is
new in the release. The updater only ever adds one where no file of that name is; it never moves,
replaces or removes anything in tracks\\, so a map the driver recorded always wins. settings.json,
logs\\, update\\ and files.txt itself are never listed. Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import updater  # noqa: E402

VOICE_RECIPE = "1"              # raise when the voice build steps in build.ps1 change (a new voice id)
NOTES_MIN, NOTES_MAX = 3, 6


# -- the voice id ---------------------------------------------------------------------------------------

def _sha(path: Path) -> str:
    return updater.hash_file(path)[1]


def voice_id(helper: Path, voice: Path, model: Path, sherpa: str, python: str, pyinstaller: str) -> str:
    """A hash of what the voice program is built FROM (PyInstaller's output differs byte by byte between
    builds of the same thing): voice_helper.py and voice.py (packed into it), every file of the voice
    model, the sherpa-onnx, Python and PyInstaller versions, and VOICE_RECIPE. Same inputs, same id:
    the updater keeps the installed voice and fetches only the app zip."""
    lines = [f"recipe {VOICE_RECIPE}", f"sherpa-onnx {sherpa.strip()}", f"python {python.strip()}",
             f"pyinstaller {pyinstaller.strip()}",
             f"helper {_sha(Path(helper))}", f"voice.py {_sha(Path(voice))}"]
    model = Path(model)
    files = sorted((p for p in model.rglob("*") if p.is_file()), key=lambda p: p.relative_to(model).as_posix().lower())
    if not files:
        raise SystemExit(f"No voice model files in {model}")
    lines += [f"model {p.relative_to(model).as_posix()} {_sha(p)}" for p in files]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


# -- files.txt -------------------------------------------------------------------------------------------

def program_files(app: Path) -> list[updater.Entry]:
    """Every program file in the built folder, as files.txt lists it (sorted, paths with /)."""
    app = Path(app)
    entries = []
    for p in sorted(app.rglob("*"), key=lambda p: p.relative_to(app).as_posix().lower()):
        if not p.is_file():
            continue
        rel = p.relative_to(app).as_posix()
        if rel.lower() == updater.FILES:
            continue
        if updater.safe_rel(rel) != rel:
            raise SystemExit(f"{rel}: not a path the updater can use")
        if updater.protected(rel):
            raise SystemExit(f"{rel}: data (settings, logs, update) must not be in the build")
        size, sha = updater.hash_file(p)
        entries.append(updater.Entry(rel, size, sha))
    return entries


def write_files_txt(app: Path, version: str) -> list[updater.Entry]:
    entries = program_files(app)
    text = updater.files_text(version, entries)
    updater.parse_files(text)                    # what the updater will read: it must accept it
    (Path(app) / updater.FILES).write_text(text, encoding="utf-8", newline="\n")
    return entries


# -- driver notes from the CHANGELOG ---------------------------------------------------------------------------

def base_version(version: str) -> str:
    return version.split("-", 1)[0]


def driver_notes(changelog: str, version: str) -> list[str]:
    """The 3 to 6 short lines for drivers at the top of the version's CHANGELOG section: the "- " lines
    (a line may wrap onto lines starting with two spaces) before its first "### " heading."""
    m = re.search(rf"^## \[{re.escape(version)}\] - [0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}[ \t]*\r?$", changelog, re.M)
    if not m:
        return []
    rest = changelog[m.end():]
    end = re.search(r"^(### |## )", rest, re.M)
    block = rest[:end.start()] if end else rest
    notes: list[str] = []
    for line in block.splitlines():
        if line.startswith("- "):
            notes.append(line[2:].strip())
        elif line.startswith("  ") and notes and line.strip():
            notes[-1] += " " + line.strip()
    return notes


def check_notes(notes: list[str], version: str) -> None:
    if not NOTES_MIN <= len(notes) <= NOTES_MAX:
        raise SystemExit(f"CHANGELOG [{version}] needs {NOTES_MIN} to {NOTES_MAX} short driver lines before "
                         f"its first ### heading (found {len(notes)})")
    for n in notes:
        if not 0 < len(n) <= 300 or not n.isprintable():
            raise SystemExit(f"CHANGELOG [{version}] driver line too long or not plain: {n[:60]}")
        if re.search(r"`|\b[\w-]+\.(py|json|html|txt|ps1|bat|md)\b", n):
            raise SystemExit(f"CHANGELOG [{version}] driver lines name no files: {n[:60]}")


def notes_for(changelog: str, version: str) -> list[str]:
    """A release's notes; a -testN or -rcN build uses its release's notes if they are written yet."""
    notes = driver_notes(changelog, version)
    if not notes and version != base_version(version):
        notes = driver_notes(changelog, base_version(version)) or [f"Test build {version}."]
    if updater.valid_version(version):           # a real release: 3 to 6 plain lines, or no build
        check_notes(notes, version)
    return notes


# -- zips ------------------------------------------------------------------------------------------------------

def make_zip(path: Path, app: Path, keep) -> None:
    """A zip of the files under app for which keep(rel) is true, each under "RaceEngineer/" as the
    full zip always was, with the folders too (an empty tracks\\ stays)."""
    app = Path(app)
    tmp = Path(str(path) + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(app.rglob("*"), key=lambda p: p.relative_to(app).as_posix().lower()):
            rel = p.relative_to(app).as_posix()
            if not keep(rel):
                continue
            if p.is_dir():
                z.writestr(zipfile.ZipInfo(updater.ZIP_PREFIX + rel + "/"), b"")
            else:
                z.write(p, updater.ZIP_PREFIX + rel)
    os.replace(tmp, path)


def _voice(rel: str) -> bool:
    return rel.split("/", 1)[0].lower() == updater.VOICE


def asset(path: Path, **extra) -> dict:
    size, sha = updater.hash_file(path)
    return {"name": path.name, "size": size, "sha256": sha, **extra}


# -- publish ---------------------------------------------------------------------------------------------------

def publish(app: Path, dist: Path, version: str, changelog: str, *, blocked=(), manual_only: bool = False,
            date: str | None = None, test_root: Path | None = None) -> dict:
    """files.txt, the zips, latest.json and SHA256SUMS.txt. Returns latest.json as a dict."""
    app, dist = Path(app), Path(dist)
    test = not updater.valid_version(version)
    if not updater.valid_version(version, test=True):
        raise SystemExit(f"Not a version: {version} (X.Y.Z, or X.Y.Z-testN / X.Y.Z-rcN for test builds)")
    for b in blocked:
        if not updater.valid_version(b, test=True):
            raise SystemExit(f"Not a version to block: {b}")
    if not (app / updater.EXE).is_file():
        raise SystemExit(f"No {updater.EXE} in {app}")
    notes = notes_for(changelog, version)
    vid = None
    vid_file = app / updater.VOICE_ID
    if (app / updater.VOICE).is_dir():
        vid = vid_file.read_text(encoding="utf-8").strip() if vid_file.is_file() else ""
        if not re.fullmatch(r"[0-9a-f]{64}", vid):
            raise SystemExit(f"{vid_file} is missing or wrong: build.ps1 writes it before files.txt")
    write_files_txt(app, version)
    dist.mkdir(parents=True, exist_ok=True)
    full = dist / f"RaceEngineer-{version}.zip"
    app_zip = dist / f"RaceEngineer-{version}-app.zip"
    make_zip(full, app, lambda rel: True)
    make_zip(app_zip, app, lambda rel: not _voice(rel))
    voice_zip = None
    if vid:
        voice_zip = dist / f"RaceEngineer-voice-{vid[:8]}.zip"
        make_zip(voice_zip, app, _voice)
    manifest = {
        "schema": 1, "version": version, "date": date or _dt.date.today().isoformat(), "notes": notes,
        "notes_url": f"{updater.REPO}/releases/tag/v{version}",
        "blocked": sorted(set(blocked), key=updater.parse_version), "manual_only": bool(manual_only),
        "app": asset(app_zip), "voice": asset(voice_zip, id=vid) if voice_zip else None,
    }
    raw = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    updater.parse_manifest(raw, test=test)        # the updater must accept it
    latest = dist / updater.MANIFEST_NAME
    latest.write_bytes(raw)
    sums = [p for p in (full, app_zip, voice_zip, latest) if p is not None]
    lines = [f"{updater.hash_file(p)[1]}  {p.name}" for p in sums]
    (dist / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    if test_root:
        test_root = Path(test_root)
        test_root.mkdir(parents=True, exist_ok=True)
        for p in (latest, full, app_zip, voice_zip, dist / "SHA256SUMS.txt"):   # all a GitHub release has
            if p is not None:
                shutil.copy2(p, test_root / p.name)
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("voice-id", help="write voice\\voice-id.txt")
    for name in ("--helper", "--voice", "--model", "--sherpa", "--python", "--pyinstaller", "--out"):
        v.add_argument(name, required=True)
    p = sub.add_parser("publish", help="files.txt, the zips, latest.json, SHA256SUMS.txt")
    p.add_argument("--app", required=True)
    p.add_argument("--dist", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--changelog", required=True)
    p.add_argument("--blocked", default="", help="versions no one is offered, comma-separated")
    p.add_argument("--manual-only", action="store_true", help="the updater only tells; never fetches it")
    p.add_argument("--date", default=None)
    p.add_argument("--update-test-root", default="")
    args = ap.parse_args(argv)
    if args.cmd == "voice-id":
        vid = voice_id(Path(args.helper), Path(args.voice), Path(args.model), args.sherpa, args.python,
                       args.pyinstaller)
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(vid + "\n", encoding="ascii", newline="\n")
        print(f"Voice id {vid[:8]}")
        return 0
    blocked = [b.strip() for b in args.blocked.split(",") if b.strip()]
    changelog = Path(args.changelog).read_text(encoding="utf-8")
    m = publish(Path(args.app), Path(args.dist), args.version, changelog, blocked=blocked,
                manual_only=args.manual_only, date=args.date, test_root=Path(args.update_test_root) if args.update_test_root else None)
    print(f"latest.json: {m['version']}, {len(m['notes'])} driver notes, app zip {m['app']['size'] / 1048576:.1f} MB"
          + (f", voice zip {m['voice']['size'] / 1048576:.1f} MB (voice id {m['voice']['id'][:8]})" if m["voice"] else ", no voice"))
    if args.update_test_root:
        print(f"Fake release ready to serve: {args.update_test_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
