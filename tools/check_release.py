"""Check a published release the way the updater will see it: fetch latest.json and every asset, and
check each against the others.

    python tools\\check_release.py                       the live release on GitHub ("Latest")
    python tools\\check_release.py --version 0.7.0       ... and it must be 0.7.0
    python tools\\check_release.py --url http://127.0.0.1:8799/latest.json   a fake release (tools\\fake_release.py)

It reads latest.json with the updater's own rules (updater.parse_manifest: the schema, the version, the
zip names, 3 to 6 driver notes for a real release), fetches it through the updater's own addresses and
redirect rules (HTTPS to github.com and *.githubusercontent.com only; --url only for this PC), then
downloads the app zip, the voice zip, the full zip and SHA256SUMS.txt and checks:
    each zip's size and SHA-256 against latest.json and against SHA256SUMS.txt;
    every file inside the app and voice zips against the files.txt in the app zip (size and SHA-256),
    with nothing missing and nothing extra, and the voice zip holding voice\\ only;
    voice\\voice-id.txt in the voice zip matching latest.json's voice id.
Exit code 0 when everything matches, 1 with each problem listed. Run it after publishing, never while
a game is running. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import sys
import zipfile
from pathlib import Path
from urllib.parse import quote, urljoin

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import updater  # noqa: E402

CAP = 600 * 1024 * 1024


def asset_url(source: updater.Source, version: str, name: str) -> str:
    """Where a release file is: built from the fixed repo and the version (or beside a fake latest.json)."""
    if source.test:
        return urljoin(source.manifest_url, quote(name))
    return f"{updater.REPO}/releases/download/v{version}/{quote(name)}"


def fetch(opener, url: str, test: bool, cap: int = CAP) -> bytes:
    with updater._open(opener, url, test, timeout=60, agent="check_release") as resp:
        data = resp.read(cap + 1)
    if len(data) > cap:
        raise updater.UpdateError(f"{url} is too big")
    return data


def zip_files(data: bytes) -> dict[str, bytes]:
    """{path: bytes} of a release zip, its one "RaceEngineer/" folder taken off; folders left out."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        strip = bool(infos) and all(i.filename.startswith(updater.ZIP_PREFIX) for i in infos)
        for i in infos:
            name = i.filename[len(updater.ZIP_PREFIX):] if strip else i.filename
            if not name or name.endswith("/"):
                continue
            out[name] = z.read(i)
    return out


def check(source: updater.Source, want: str | None = None, opener=None, say=print) -> list[str]:
    """Every problem found (empty: the release is right)."""
    problems: list[str] = []
    opener = opener or updater.make_opener(source.test)
    try:
        raw = updater.fetch_manifest(source, opener, "check_release")
        m = updater.parse_manifest(raw, test=source.test)
    except (updater.UpdateError, OSError, http.client.HTTPException, ValueError) as exc:
        return [f"latest.json: {exc}"]
    say(f"latest.json: {m.version} of {m.date}, {len(m.notes)} driver notes, blocked {list(m.blocked) or 'none'}, "
        f"manual_only {m.manual_only}")
    if want and m.version != want:
        problems.append(f"latest.json says {m.version}, not {want}")
    if updater.valid_version(m.version) and not 3 <= len(m.notes) <= 6:
        problems.append(f"latest.json has {len(m.notes)} driver notes, not 3 to 6")
    sums: dict[str, str] = {}
    try:
        text = fetch(opener, asset_url(source, m.version, "SHA256SUMS.txt"), source.test, 1024 * 1024).decode("utf-8")
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 2:
                sums[parts[1].lstrip("*")] = parts[0].lower()
    except (updater.UpdateError, OSError, http.client.HTTPException, UnicodeDecodeError) as exc:
        problems.append(f"SHA256SUMS.txt: {exc}")
    got: dict[str, bytes] = {}
    wanted = [(m.app.name, m.app.size, m.app.sha256)]
    if m.voice is not None:
        wanted.append((m.voice.name, m.voice.size, m.voice.sha256))
    wanted.append((f"RaceEngineer-{m.version}.zip", None, None))
    for name, size, sha in wanted:
        try:
            data = fetch(opener, asset_url(source, m.version, name), source.test)
        except (updater.UpdateError, OSError, http.client.HTTPException) as exc:
            problems.append(f"{name}: {exc}")
            continue
        got[name] = data
        digest = hashlib.sha256(data).hexdigest()
        say(f"{name}: {len(data) / 1048576:.1f} MB, SHA-256 {digest[:12]}...")
        if size is not None and len(data) != size:
            problems.append(f"{name}: {len(data)} bytes, latest.json says {size}")
        if sha is not None and digest != sha:
            problems.append(f"{name}: SHA-256 does not match latest.json")
        if sums and sums.get(name) != digest:
            problems.append(f"{name}: SHA-256 does not match SHA256SUMS.txt")
    if sums and sums.get(updater.MANIFEST_NAME) not in (None, hashlib.sha256(raw).hexdigest()):
        problems.append("latest.json: SHA-256 does not match SHA256SUMS.txt")
    if m.app.name in got:
        try:
            app = zip_files(got[m.app.name])
            text = app.pop(updater.FILES).decode("utf-8-sig")
            entries = {e.path: e for e in updater.parse_files(text)}
            if updater.files_version(text) != m.version:
                problems.append(f"files.txt is for {updater.files_version(text)}, not {m.version}")
            files = dict(app)
            if m.voice is not None and m.voice.name in got:
                voice = zip_files(got[m.voice.name])
                for rel in voice:
                    if rel.split("/", 1)[0].lower() != updater.VOICE:
                        problems.append(f"{m.voice.name} holds {rel}, outside voice\\")
                vid = voice.get(updater.VOICE_ID, b"").decode("utf-8", "replace").strip()
                if vid != m.voice.id:
                    problems.append("voice\\voice-id.txt does not match latest.json's voice id")
                files.update(voice)
            for rel, data in files.items():
                e = entries.get(rel)
                if e is None:
                    problems.append(f"{rel} is in a zip but not on files.txt")
                elif len(data) != e.size or hashlib.sha256(data).hexdigest() != e.sha256:
                    problems.append(f"{rel} does not match files.txt")
            for rel in entries:
                if rel not in files and not (m.voice is None and rel.lower().startswith("voice/")):
                    problems.append(f"{rel} is on files.txt but in no zip")
            say(f"files.txt: {len(entries)} files checked")
        except (KeyError, zipfile.BadZipFile, updater.UpdateError, UnicodeDecodeError) as exc:
            problems.append(f"{m.app.name}: {exc or 'no files.txt'}")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", default=None, help="the version latest.json must name")
    ap.add_argument("--url", default=None, help="a fake release on this PC (127.0.0.1, ::1 or localhost only)")
    args = ap.parse_args(argv)
    if args.url:
        source = updater.update_source({updater.URL_ENV: args.url})
        if not source.test:
            print(source.note)
            return 2
    else:
        source = updater.Source()
    print(f"Checking {source.manifest_url}")
    problems = check(source, args.version)
    for p in problems:
        print(f"Problem: {p}")
    print("Release checked: all good." if not problems else f"{len(problems)} problem(s).")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
