"""The updater (race_engineer/updater.py): versions, latest.json, the address rules, downloads with
resume, the safe unpack, the swap with its journal, the trial start and rollback, and the start-up
hand-off.

Fakes only. Releases are served from this PC (127.0.0.1, on a port from RACE_ENGINEER_TEST_PORTS);
nothing is fetched from the internet. The "race engineer" a swap starts is a small Python stand-in
(fake_app.py), never RaceEngineer.exe, and it runs with no window. Every folder is a temporary one:
the project's own logs\\, tracks\\ and settings.json are never touched."""
import hashlib
import http.server
import io
import json
import os
import random
import socket
import sys
import tempfile
import threading
import time
import unittest
import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import updater as up  # noqa: E402


def test_ports() -> list[int]:
    first, _, last = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    return list(range(int(first), int(last or first) + 1))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


FAKE_APP = '''import os, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, {root!r})
from race_engineer import updater
VERSION = {version!r}
behaviour = (HERE / "behaviour.txt").read_text().strip()
args = sys.argv[1:]
if "--self-test" in args:
    sys.exit(1 if behaviour == "selftest-fail" else 0)
if os.environ.get(updater.TRIAL_ENV) == "1":
    if behaviour == "crash":
        sys.exit(1)
    if behaviour == "busy":
        sys.exit(updater.EXIT_PORT_BUSY)
    if behaviour == "hang":
        time.sleep(60)
        sys.exit(0)
    updater.mark_started(HERE, VERSION)
    with open(HERE / "args-seen.txt", "w") as f:
        f.write(" ".join(args))
sys.exit(0)
'''

BIG = random.Random(7).randbytes(700_000)          # bigger than a few 256 KB chunks, does not compress


def program(version: str, behaviour: str = "ok", voice_id: str = "a1" * 8) -> dict[str, bytes]:
    """A stand-in for one version's program files. The voice files differ between builds even with the
    same voice id, as PyInstaller's do."""
    return {
        "fake_app.py": FAKE_APP.format(root=str(ROOT), version=version).encode(),
        "behaviour.txt": behaviour.encode(),
        "RaceEngineer.exe": f"bootloader {version}".encode(),
        "_internal/python313.dll": f"python for {version} ".encode() * 40,
        "_internal/big.pyd": BIG + version.encode(),
        "_internal/race_engineer/web/index.html": f"<p>{version}</p>".encode(),
        "READ ME.txt": f"Read me, {version}".encode(),
        "Demo race (no game needed).bat": b"RaceEngineer.exe --source sim\r\n",
        "version.txt": f"Race engineer {version}".encode(),
        "voice/voice-id.txt": voice_id.encode(),
        "voice/RaceEngineerVoice.exe": f"voice {voice_id} built for {version} ".encode() * 30,
        "voice/en_GB-vctk-medium/model.onnx": f"model {voice_id} ".encode() * 200,
        "tracks/shipped-track.json": ('{"shipped": "%s"}' % version).encode(),
        "tracks/new-track.json": ('{"new in": "%s"}' % version).encode(),
    }


def entries_of(files: dict[str, bytes]) -> list:
    return [up.Entry(rel, len(data), sha(data)) for rel, data in sorted(files.items())]


def write_tree(folder: Path, files: dict[str, bytes]) -> None:
    for rel, data in files.items():
        p = folder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def install(home: Path, version: str, **kw) -> dict[str, bytes]:
    """A downloaded race engineer, as unzipped by hand (its shipped map included)."""
    files = program(version, **kw)
    files.pop("tracks/new-track.json")
    write_tree(home, files)
    entries = entries_of(program(version, **kw))
    (home / up.FILES).write_text(up.files_text(version, entries), encoding="utf-8")
    return files


DATA = {
    "settings.json": b'{"voice": {"speaker": "p254"}, "keep": 1}',
    "logs/2026-12-01 race.jsonl": b'{"lap": 1}\n{"lap": 2}\n',
    "tracks/shipped-track.json": b'{"recorded": "by the driver over the shipped one"}',
    "tracks/recorded-track.json": b'{"recorded": true}',
    "my notes.txt": b"tyres felt good",
    "logs/old/2026-11-01.jsonl": b"older\n",
}


def release(version: str, *, prefix: bool = True, **kw) -> tuple[dict, dict[str, bytes], dict[str, bytes]]:
    """(latest.json as a dict, {asset name: bytes}, the program files) for one version."""
    files = program(version, **kw)
    text = up.files_text(version, entries_of(files)).encode()
    pre = up.ZIP_PREFIX if prefix else ""
    app, voice = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(app, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(pre + "files.txt", text)
        for rel, data in files.items():
            if not rel.startswith("voice/"):
                z.writestr(pre + rel, data)
    with zipfile.ZipFile(voice, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, data in files.items():
            if rel.startswith("voice/"):
                z.writestr(rel, data)
    vid = files["voice/voice-id.txt"].decode()
    app_name, voice_name = f"RaceEngineer-{version}-app.zip", f"RaceEngineer-voice-{vid[:8]}.zip"
    assets = {app_name: app.getvalue(), voice_name: voice.getvalue()}
    manifest = {"schema": 1, "version": version, "date": "2027-01-10",
                "notes": ["Pit calls come sooner.", "The pit screen is easier to read."],
                "blocked": [], "manual_only": False,
                "app": {"name": app_name, "size": len(assets[app_name]), "sha256": sha(assets[app_name])},
                "voice": {"name": voice_name, "size": len(assets[voice_name]), "sha256": sha(assets[voice_name]),
                          "id": vid}}
    return manifest, assets, files


def files_of(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


class FakeLaunch(up.Launch):
    """Starts fake_app.py with this Python, with no window, instead of RaceEngineer.exe."""
    exe = "fake_app.py"
    console = False
    kill_tree = False

    def __init__(self):
        self.started = []

    def command(self, folder, args):
        return [sys.executable, str(Path(folder) / self.exe), *args]

    def start(self, folder, args, *, env=None, console=None):
        self.started.append((Path(folder), list(args)))
        proc = super().start(folder, args, env=env, console=False)
        STARTED.append(proc)
        return proc


STARTED: list = []                                  # every stand-in started, waited for after each test


def reap() -> None:
    while STARTED:
        proc = STARTED.pop()
        try:
            proc.wait(15)
        except Exception:
            proc.kill()
            proc.wait(5)


class RecordLaunch(FakeLaunch):
    """Records what would be started and starts nothing."""

    def start(self, folder, args, *, env=None, console=None):
        self.started.append((Path(folder), list(args)))

        class Done:
            pid = 0

            def poll(self):
                return 0
        return Done()


class _Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass                                        # a client that stops reading part way is expected

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class FakeRelease:
    """A release served from 127.0.0.1: Range requests (or not), a drop part way, redirects."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.requests: list[tuple[str, str | None]] = []
        self.ignore_range = False
        self.drop_after: int | None = None
        self.redirects: dict[str, str] = {}
        release = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                name = self.path.lstrip("/")
                release.requests.append((name, self.headers.get("Range")))
                if name in release.redirects:
                    self.send_response(302)
                    self.send_header("Location", release.redirects[name])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                data = release.files.get(name)
                if data is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                rng = self.headers.get("Range")
                start = 0
                if rng and not release.ignore_range:
                    start = int(rng.split("=")[1].split("-")[0])
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                else:
                    self.send_response(200)
                body = data[start:]
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if release.drop_after is not None:
                    self.wfile.write(body[:release.drop_after])
                    self.wfile.flush()
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                self.wfile.write(body)

        for port in test_ports()[2:] + test_ports()[:2]:
            try:
                self.httpd = _Server(("127.0.0.1", port), Handler)
                break
            except OSError:
                continue
        else:
            raise unittest.SkipTest("no free test port")
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self, name: str = "latest.json") -> str:
        return f"http://127.0.0.1:{self.port}/{name}"

    def publish(self, manifest: dict, assets: dict[str, bytes]) -> None:
        self.files = {"latest.json": json.dumps(manifest).encode(), **assets}

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class TempHome(unittest.TestCase):
    """A temporary race engineer folder with 0.7.0 installed and the driver's data beside it."""
    version = "0.7.0"

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name) / "RaceEngineer"
        self.home.mkdir()
        self.old_files = install(self.home, self.version)
        write_tree(self.home, DATA)
        self.addCleanup(up.release_held)
        self.addCleanup(reap)                         # runs before the folder is removed

    def assert_data_intact(self):
        for rel, data in DATA.items():
            self.assertEqual((self.home / rel).read_bytes(), data, rel)

    def assert_whole(self, version: str) -> None:
        """Exactly one whole version: every file on its files.txt there, at its size and SHA-256."""
        got = up.read_files(self.home)
        self.assertIsNotNone(got)
        entries, v = got
        self.assertEqual(v, version)
        for e in entries:
            if e.path.startswith("tracks/"):
                continue
            self.assertEqual(up.hash_file(self.home / e.path), (e.size, e.sha256), e.path)
        self.assertIn(f"VERSION = {version!r}", (self.home / "fake_app.py").read_text())

    def ready(self, version: str = "0.7.1", reuse: bool = True, **kw) -> dict:
        """update\\new and pending.json, as the Updater leaves them."""
        manifest, assets, _files = release(version, **kw)
        dl = self.home / "update" / "download"
        dl.mkdir(parents=True, exist_ok=True)
        zips = []
        for name in [manifest["app"]["name"]] + ([] if reuse else [manifest["voice"]["name"]]):
            (dl / name).write_bytes(assets[name])
            zips.append(dl / name)
        old_entries = up.read_files(self.home)[0]
        up.unpack(self.home, zips, old_entries=old_entries, reuse_voice=reuse, version=version)
        up._write_json(self.home / "update" / "pending.json",
                       {"version": version, "from": self.version, "voice_reused": reuse, "notes": manifest["notes"]})
        return manifest

    def swap(self, **kw) -> up.Swap:
        opts = {"launch": FakeLaunch(), "gate": lambda: False, "trial_wait": 30, "lock_delay": 0.01, "poll": 0.05,
                "say": lambda *_: None}
        opts.update(kw)
        return up.Swap(self.home, **opts)

    def state(self) -> dict:
        return up._read_json(self.home / "update" / "state.json") or {}


# -- versions ----------------------------------------------------------------------------------------------

class Versions(unittest.TestCase):
    def test_order(self):
        order = ["0.6.0", "0.7.0-test1", "0.7.0-test2", "0.7.0-test10", "0.7.0-rc1", "0.7.0", "0.7.1", "0.10.0",
                 "1.0.0"]
        for a, b in zip(order, order[1:]):
            self.assertTrue(up.is_newer(b, a), (b, a))
            self.assertFalse(up.is_newer(a, b), (a, b))
        self.assertFalse(up.is_newer("0.7.0", "0.7.0"))

    def test_real_releases_strict(self):
        for good in ("0.7.0", "1.12.3", "10.0.0"):
            self.assertTrue(up.valid_version(good))
        for bad in ("0.7.0-test1", "0.7.0-rc1", "v0.7.0", "0.7", "0.7.0\n", "0.7.0 ", " 0.7.0", "0.7.0.1",
                    "\u0660.7.0", "0.7.x", "", None, 7, "12345.0.0", "0.7.0/../x"):
            self.assertFalse(up.valid_version(bad), repr(bad))

    def test_test_versions_only_when_asked(self):
        self.assertTrue(up.valid_version("0.7.0-test2", test=True))
        self.assertTrue(up.valid_version("0.7.0-rc1", test=True))
        self.assertFalse(up.valid_version("0.7.0-beta1", test=True))
        self.assertFalse(up.is_newer("nonsense", "0.6.0"))

    def test_fail_start_only_in_test_builds(self):
        env = {up.FAIL_START_ENV: "1"}
        self.assertTrue(up.test_fail_start("0.7.0-test1", env))
        self.assertFalse(up.test_fail_start("0.7.0", env))
        self.assertFalse(up.test_fail_start("0.7.0-test1", {}))


# -- latest.json ---------------------------------------------------------------------------------------------

class ManifestRules(unittest.TestCase):
    def setUp(self):
        self.good, _assets, _files = release("0.7.1")

    def parse(self, data, test=False):
        return up.parse_manifest(json.dumps(data).encode(), test=test)

    def test_good(self):
        m = self.parse(self.good)
        self.assertEqual(m.version, "0.7.1")
        self.assertEqual(m.app.name, "RaceEngineer-0.7.1-app.zip")
        self.assertEqual(m.voice.id, "a1" * 8)
        self.assertFalse(m.manual_only)
        self.assertEqual(m.blocked, ())

    def test_rejects(self):
        def changed(**kw):
            d = json.loads(json.dumps(self.good))
            for k, v in kw.items():
                if v is KeyError:
                    d.pop(k)
                else:
                    d[k] = v
            return d

        bad = [
            changed(schema=2), changed(schema=KeyError), changed(version=KeyError), changed(version="0.7"),
            changed(version="v0.7.1"), changed(version="0.7.1-test1"), changed(date="10/01/2027"),
            changed(notes="one line"), changed(notes=[1]), changed(notes=["x" * 301]), changed(notes=KeyError),
            changed(blocked="0.7.0"), changed(blocked=["latest"]), changed(manual_only="yes"),
            changed(app=KeyError), changed(app={**self.good["app"], "sha256": "0" * 63}),
            changed(app={**self.good["app"], "sha256": "G" * 64}),
            changed(app={**self.good["app"], "size": True}), changed(app={**self.good["app"], "size": -1}),
            changed(app={**self.good["app"], "name": "evil.exe"}),
            changed(app={**self.good["app"], "name": "RaceEngineer-0.7.2-app.zip"}),
            changed(app={**self.good["app"], "name": "../RaceEngineer-0.7.1-app.zip"}),
            changed(voice={**self.good["voice"], "id": "xyz"}),
            changed(voice={**self.good["voice"], "name": "RaceEngineer-voice-ffffffff.zip"}),
            changed(voice={**self.good["voice"], "sha256": "short"}),
        ]
        for data in bad:
            with self.assertRaises(up.ManifestError, msg=json.dumps(data)[:200]):
                self.parse(data)

    def test_rejects_bad_json_and_size(self):
        for raw in (b"{", b"[]", b"\xff\xfe", b"null", b""):
            with self.assertRaises(up.ManifestError):
                up.parse_manifest(raw)
        big = dict(self.good, padding="x" * up.MANIFEST_CAP)
        with self.assertRaises(up.ManifestError):
            up.parse_manifest(json.dumps(big).encode())

    def test_test_versions_from_the_loopback_override_only(self):
        manifest, _a, _f = release("0.7.1-test2")
        self.assertEqual(self.parse(manifest, test=True).version, "0.7.1-test2")
        with self.assertRaises(up.ManifestError):
            self.parse(manifest)

    def test_extra_keys_ignored_and_voice_may_be_null(self):
        m = self.parse(dict(self.good, voice=None, notes_url="https://evil.example/", future=1))
        self.assertIsNone(m.voice)


# -- addresses and redirects ------------------------------------------------------------------------------------

class Addresses(unittest.TestCase):
    def test_allowlist(self):
        ok = ["https://github.com/yiddifliddo/race-pitwall/releases/latest/download/latest.json",
              "https://objects.githubusercontent.com/github-production-release-asset/1?x=y",
              "https://release-assets.githubusercontent.com/abc", "https://github.com:443/x"]
        for url in ok:
            self.assertTrue(up.url_allowed(url), url)
        bad = ["http://github.com/x", "http://objects.githubusercontent.com/x", "https://evil.com/x",
               "https://github.com.evil.com/x", "https://evilgithub.com/x", "https://githubusercontent.com/x",
               "https://evil.com/github.com", "https://user@github.com/x", "https://github.com:8443/x",
               "ftp://github.com/x", "file:///C:/x", "https://github.com\\@evil.com/", "https://git hub.com/",
               "https://127.0.0.1/x", "", None]
        for url in bad:
            self.assertFalse(up.url_allowed(url), url)

    def test_loopback_mode_allows_this_pc_only(self):
        for url in ("http://127.0.0.1:8771/latest.json", "https://localhost/x", "http://[::1]:8771/x"):
            self.assertTrue(up.url_allowed(url, test=True), url)
        for url in ("https://github.com/x", "http://127.0.0.1.evil.com/x", "http://user@127.0.0.1/x",
                    "http://localhost.evil.com/", "http://10.0.0.1/x", "http://192.168.1.50/x"):
            self.assertFalse(up.url_allowed(url, test=True), url)

    def test_override_only_on_loopback(self):
        src = up.update_source({up.URL_ENV: "http://127.0.0.1:8771/latest.json"})
        self.assertTrue(src.test)
        self.assertEqual(src.asset_url("0.7.1-test2", "RaceEngineer-0.7.1-test2-app.zip"),
                         "http://127.0.0.1:8771/RaceEngineer-0.7.1-test2-app.zip")
        for other in ("https://evil.example/latest.json", "http://192.168.1.50:8799/latest.json",
                      "http://127.0.0.1@evil.example/latest.json", "file:///C:/latest.json"):
            src = up.update_source({up.URL_ENV: other})
            self.assertFalse(src.test, other)
            self.assertEqual(src.manifest_url, up.LATEST_URL)
            self.assertTrue(src.note)
        self.assertEqual(up.update_source({}).manifest_url, up.LATEST_URL)

    def test_urls_built_from_the_repo_and_version(self):
        src = up.Source()
        self.assertEqual(src.asset_url("0.7.1", "RaceEngineer-0.7.1-app.zip"),
                         "https://github.com/yiddifliddo/race-pitwall/releases/download/v0.7.1/RaceEngineer-0.7.1-app.zip")
        for version, name in (("0.7.1-test1", "RaceEngineer-0.7.1-app.zip"), ("0.7.1", "../x.zip"),
                              ("0.7.1", "RaceEngineer-0.7.1-app.zip?x=https://evil")):
            with self.assertRaises(up.UpdateError):
                src.asset_url(version, name)
        self.assertEqual(src.notes_url("0.7.1"), "https://github.com/yiddifliddo/race-pitwall/releases/tag/v0.7.1")

    def test_redirect_handler_checks_every_hop(self):
        handler = up._Redirects(False)
        req = urllib.request.Request("https://github.com/yiddifliddo/race-pitwall/releases/download/v0.7.1/a.zip",
                                     headers={"Range": "bytes=10-"})
        new = handler.redirect_request(req, io.BytesIO(), 302, "Found", {},
                                       "https://objects.githubusercontent.com/asset?sig=1")
        self.assertEqual(new.full_url, "https://objects.githubusercontent.com/asset?sig=1")
        self.assertEqual(new.get_header("Range"), "bytes=10-")
        for target in ("http://objects.githubusercontent.com/asset", "https://evil.example/asset",
                       "https://github.com.evil.example/a"):
            with self.assertRaises(up.UpdateError, msg=target):
                handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, target)

    def test_opener_has_no_file_or_ftp(self):
        with self.assertRaises(up.UpdateError):
            up._open(up.make_opener(), "file:///C:/Windows/win.ini", False, timeout=1)


class Redirects(unittest.TestCase):
    def setUp(self):
        self.server = FakeRelease()
        self.addCleanup(self.server.stop)
        self.server.files = {"a.zip": b"zip bytes"}

    def test_followed_on_this_pc_refused_elsewhere(self):
        self.server.redirects = {"hop": self.server.url("hop2"), "hop2": self.server.url("a.zip"),
                                 "away": "http://example.com/a.zip", "github": "https://github.com/a.zip",
                                 "loop": self.server.url("loop")}
        with up._open(up.make_opener(True), self.server.url("hop"), True, timeout=5) as resp:
            self.assertEqual(resp.read(), b"zip bytes")
        for name in ("away", "github"):
            with self.assertRaises(up.UpdateError):
                up._open(up.make_opener(True), self.server.url(name), True, timeout=5)
        self.assertEqual([n for n, _r in self.server.requests], ["hop", "hop2", "a.zip", "away", "github"])
        with self.assertRaises(OSError):              # a redirect loop ends (urllib's HTTPError)
            up._open(up.make_opener(True), self.server.url("loop"), True, timeout=5)
        self.assertLessEqual(self.server.requests.count(("loop", None)), up.MAX_REDIRECTS + 1)

    def test_opener_knows_only_http(self):
        with self.assertRaises(urllib.error.URLError):
            up.make_opener(True).open("file:///C:/Windows/win.ini", timeout=1)

    def test_manifest_cap(self):
        self.server.files["latest.json"] = b" " * (up.MANIFEST_CAP + 10)
        with self.assertRaises(up.ManifestError):
            up.fetch_manifest(up.update_source({up.URL_ENV: self.server.url()}))


# -- download ------------------------------------------------------------------------------------------------------

class Downloads(unittest.TestCase):
    def setUp(self):
        self.server = FakeRelease()
        self.addCleanup(self.server.stop)
        self.data = random.Random(3).randbytes(900_000)
        self.server.files = {"RaceEngineer-0.7.1-app.zip": self.data}
        self.asset = up.Asset("RaceEngineer-0.7.1-app.zip", len(self.data), sha(self.data))
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)

    def get(self, asset=None, **kw):
        return up.download(asset or self.asset, self.server.url(self.asset.name), self.folder, test=True, rate=None,
                           **kw)

    def test_whole_file(self):
        seen = []
        path = self.get(progress=lambda done, total: seen.append(done))
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual(seen[-1], len(self.data))
        self.assertFalse((self.folder / (self.asset.name + ".part")).exists())

    def test_resume_206_after_a_drop(self):
        self.server.drop_after = 300_000
        with self.assertRaises(up.UpdateError):
            self.get()
        part = self.folder / (self.asset.name + ".part")
        kept = part.stat().st_size
        self.assertGreater(kept, 0)
        self.assertEqual(part.read_bytes(), self.data[:kept])
        self.server.drop_after = None
        self.assertEqual(self.get().read_bytes(), self.data)
        self.assertEqual(self.server.requests[-1][1], f"bytes={kept}-")

    def test_server_sends_200_instead_of_206(self):
        part = self.folder / (self.asset.name + ".part")
        part.write_bytes(b"x" * 1000)                 # not even the right bytes: it all comes again
        self.server.ignore_range = True
        self.assertEqual(self.get().read_bytes(), self.data)
        self.assertEqual(self.server.requests[-1][1], "bytes=1000-")

    def test_pauses_when_a_game_starts_and_carries_on(self):
        calls = []

        def gate():
            calls.append(1)
            return len(calls) >= 3                    # open for the request and the first chunk only
        with self.assertRaises(up.Paused):
            self.get(gate=gate)
        part = self.folder / (self.asset.name + ".part")
        self.assertEqual(part.stat().st_size, up.CHUNK)
        self.assertEqual(self.get(gate=lambda: False).read_bytes(), self.data)
        self.assertEqual(self.server.requests[-1][1], f"bytes={up.CHUNK}-")

    def test_never_starts_with_a_game_running(self):
        with self.assertRaises(up.Paused):
            self.get(gate=lambda: True)
        self.assertEqual(self.server.requests, [])

    def test_wrong_hash_deletes(self):
        bad = up.Asset(self.asset.name, self.asset.size, "0" * 64)
        with self.assertRaises(up.UpdateError) as ctx:
            self.get(bad)
        self.assertEqual(str(ctx.exception), up.DAMAGED)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_more_bytes_than_promised_deletes(self):
        small = up.Asset(self.asset.name, 1000, sha(self.data[:1000]))
        with self.assertRaises(up.UpdateError):
            self.get(small)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_throttle_waits(self):
        waits = []
        now = [0.0]

        def sleep(seconds):
            waits.append(seconds)
            now[0] += seconds
        up.download(self.asset, self.server.url(self.asset.name), self.folder, test=True, rate=100_000,
                    clock=lambda: now[0], sleep=sleep)
        self.assertAlmostEqual(sum(waits), len(self.data) / 100_000, places=3)

    def test_background_mode_is_harmless(self):
        with up.background_mode(True) as on:
            self.assertEqual(self.get().read_bytes(), self.data)
        self.assertIsInstance(on, bool)


class FolderChecks(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name) / "RaceEngineer"
        self.home.mkdir()

    def test_fine(self):
        self.assertIsNone(up.folder_problem(self.home, 1000, 50, env={}))

    def test_program_files_and_onedrive(self):
        parent = str(self.home.parent)
        self.assertEqual(up.folder_problem(self.home, 1, 50, env={"ProgramFiles": parent}), up.PROGRAM_FILES)
        self.assertEqual(up.folder_problem(self.home, 1, 50, env={"OneDrive": parent}), up.ONEDRIVE)

    def test_path_too_long_and_no_space(self):
        self.assertEqual(up.folder_problem(self.home, 1, 300, env={}), up.TOO_LONG)
        need = 10 ** 18
        self.assertIn("free disk space", up.folder_problem(self.home, need, 50, env={}))

    def test_not_writable(self):
        with mock.patch.object(Path, "write_bytes", side_effect=PermissionError("no")):
            self.assertEqual(up.folder_problem(self.home, 1, 50, env={}), up.NOT_WRITABLE)


# -- files.txt and unpacking ------------------------------------------------------------------------------------------

class FilesList(unittest.TestCase):
    def test_round_trip(self):
        files = program("0.7.1")
        text = up.files_text("0.7.1", entries_of(files))
        self.assertEqual(up.files_version(text), "0.7.1")
        self.assertEqual(len(up.parse_files(text)), len(files))
        self.assertEqual(up.parse_files("\ufeff" + text.replace("\n", "\r\n"))[0].path, sorted(files)[0])

    def test_rejects(self):
        h = "a" * 64
        for line in (f"{h} 10 ../evil.txt", f"{h} 10 /abs.txt", f"{h} 10 C:/x.txt", f"{h} 10 a/../../b",
                     f"{h} 10 settings.json", f"{h} 10 logs/x.jsonl", f"{h} 10 update/state.json",
                     f"{h} 10 tracks/sub/x.json", f"{h} 10 files.txt", f"{h} ten x.txt", f"{'z' * 64} 10 x.txt",
                     f"{h} 10 CON.txt", f"{h} 10 x.txt.", f"{h} 10 a//b", f"{h} 10 a\x00b", f"{h} 10"):
            with self.assertRaises(up.UpdateError, msg=line):
                up.parse_files(line + "\n")
        with self.assertRaises(up.UpdateError):
            up.parse_files(f"{h} 1 A.txt\n{h} 1 a.txt\n")

    def test_safe_rel(self):
        self.assertEqual(up.safe_rel("_internal\\python313.dll"), "_internal/python313.dll")
        self.assertEqual(up.safe_rel("READ ME.txt"), "READ ME.txt")
        for bad in ("..", "a/./b", "\\\\server\\share", "c:x", "a/ b", "a:stream", "nul", "com1.txt"):
            self.assertIsNone(up.safe_rel(bad), bad)
        # Every device name, as older Windows reads it: superscript digits, the console names, and a
        # space before the dot.
        for bad in ("con .txt", "COM\xb9", "COM\xb9.dll", "lpt\xb2", "LPT\xb3.txt", "CONIN$", "conout$.log",
                    "CLOCK$", "_internal/AUX .dll"):
            self.assertIsNone(up.safe_rel(bad), bad)
        for good in ("console.txt", "COM10.txt", "comet.dll", "CONIN.txt"):
            self.assertEqual(up.safe_rel(good), good)


class Unpacking(TempHome):
    def zip_with(self, members: dict[str, bytes], files_list: str | None = None) -> Path:
        path = self.home.parent / "evil.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("files.txt", files_list if files_list is not None
                       else up.files_text("0.7.1", entries_of(members)))
            for name, data in members.items():
                z.writestr(name, data)
        return path

    def unpack(self, path, **kw):
        return up.unpack(self.home, [path], old_entries=up.read_files(self.home)[0], reuse_voice=False,
                         version="0.7.1", **kw)

    def assert_nothing_outside(self):
        self.assertFalse((self.home.parent / "evil.txt").exists())
        self.assertFalse((self.home / "update" / "new").exists())
        self.assertFalse((self.home / "update" / "new.tmp").exists())
        self.assert_data_intact()

    def test_good(self):
        self.ready(reuse=False)
        new = self.home / "update" / "new"
        self.assertEqual(up.read_files(new)[1], "0.7.1")
        self.assertEqual(files_of(new)["fake_app.py"], program("0.7.1")["fake_app.py"])

    def test_zip_slip_refused(self):
        for name in ("../evil.txt", "/evil.txt", "C:/evil.txt", "a/../../evil.txt", "..\\evil.txt",
                     "update/state.json", "settings.json", "logs/x.jsonl"):
            path = self.home.parent / "evil.zip"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("files.txt", up.files_text("0.7.1", [up.Entry("ok.txt", 2, sha(b"ok"))]))
                z.writestr("ok.txt", b"ok")
                zi = zipfile.ZipInfo("x")
                zi.filename = name                    # as written, not cleaned up by zipfile
                z.writestr(zi, b"evil")
            with self.assertRaises(up.UpdateError, msg=name):
                self.unpack(path)
            self.assert_nothing_outside()

    def test_file_not_on_the_list(self):
        members = {"a.txt": b"a"}
        path = self.zip_with({**members, "extra.dll": b"x"}, up.files_text("0.7.1", entries_of(members)))
        with self.assertRaises(up.UpdateError):
            self.unpack(path)
        self.assert_nothing_outside()

    def test_wrong_hash_size_or_missing(self):
        good = {"a.txt": b"aaaa"}
        lists = [up.files_text("0.7.1", [up.Entry("a.txt", 4, sha(b"bbbb"))]),
                 up.files_text("0.7.1", [up.Entry("a.txt", 5, sha(b"aaaa"))]),
                 up.files_text("0.7.1", entries_of({**good, "b.txt": b"b"})),
                 up.files_text("0.7.2", entries_of(good)),
                 "not a list"]
        for files_list in lists:
            with self.assertRaises(up.UpdateError, msg=files_list):
                self.unpack(self.zip_with(good, files_list))
            self.assert_nothing_outside()

    def test_size_bomb(self):
        members = {"big.bin": b"\0" * 200_000}
        path = self.home.parent / "bomb.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("files.txt", up.files_text("0.7.1", entries_of(members)))
            z.writestr("big.bin", members["big.bin"])
        self.assertLess(path.stat().st_size, 5000)
        with self.assertRaises(up.UpdateError):
            self.unpack(path, cap=100_000)
        self.assert_nothing_outside()

    def test_lying_header_size(self):
        members = {"a.bin": b"a" * 5000}
        path = self.zip_with(members, up.files_text("0.7.1", [up.Entry("a.bin", 100, sha(b"a" * 100))]))
        with self.assertRaises(up.UpdateError):
            self.unpack(path)
        self.assert_nothing_outside()

    def test_voice_reuse(self):
        manifest = self.ready(reuse=True)
        new = self.home / "update" / "new"
        self.assertFalse((new / "voice").exists())
        entries, version = up.read_files(new)
        self.assertEqual(version, "0.7.1")
        voice = {e.path: e for e in entries if e.path.startswith("voice/")}
        self.assertEqual(voice["voice/RaceEngineerVoice.exe"].sha256,
                         sha(self.old_files["voice/RaceEngineerVoice.exe"]))
        m = up.parse_manifest(json.dumps(manifest).encode())
        self.assertTrue(up.voice_reusable(self.home, m, up.read_files(self.home)[0]))
        other, _a, _f = release("0.7.1", voice_id="b2" * 8)
        self.assertFalse(up.voice_reusable(self.home, up.parse_manifest(json.dumps(other).encode()),
                                           up.read_files(self.home)[0]))

    def test_voice_zip_holds_only_the_voice(self):
        manifest, assets, _f = release("0.7.1")
        vz = self.home.parent / "v.zip"
        with zipfile.ZipFile(vz, "w") as z:
            with zipfile.ZipFile(io.BytesIO(assets[manifest["voice"]["name"]])) as src:
                for i in src.infolist():
                    z.writestr(i, src.read(i))
            z.writestr("fake_app.py", b"evil")
        az = self.home.parent / "a.zip"
        az.write_bytes(assets[manifest["app"]["name"]])
        with self.assertRaises(up.UpdateError):
            up.unpack(self.home, [az, vz], old_entries=up.read_files(self.home)[0], reuse_voice=False,
                      version="0.7.1")
        self.assert_nothing_outside()


# -- the swap ---------------------------------------------------------------------------------------------------------

class Swapping(TempHome):
    def test_update_keeps_every_bit_of_data(self):
        self.ready()
        result = self.swap().apply("update", ["--source", "sim"])
        self.assertEqual(result["outcome"], "installed", result)
        self.assert_whole("0.7.1")
        self.assert_data_intact()
        self.assertEqual((self.home / "tracks/new-track.json").read_bytes(), program("0.7.1")["tracks/new-track.json"])
        self.assertEqual((self.home / "args-seen.txt").read_text(), "--source sim")
        prev = self.home / "update" / "previous"
        self.assertEqual((prev / "settings.json").read_bytes(), DATA["settings.json"])
        self.assertEqual((prev / "fake_app.py").read_bytes(), self.old_files["fake_app.py"])
        self.assertFalse((prev / "voice").exists())   # reused: it never moved
        for name in ("journal.json", "pending.json"):
            self.assertFalse((self.home / "update" / name).exists())
        state = self.state()
        self.assertEqual(state["installed"]["version"], "0.7.1")
        self.assertEqual(state["updated"]["notes"], ["Pit calls come sooner.", "The pit screen is easier to read."])
        self.assertEqual(state["previous"], "0.7.0")

    def test_voice_reused_stays_put(self):
        self.ready(reuse=True)
        before = {p: p.stat().st_mtime_ns for p in (self.home / "voice").rglob("*") if p.is_file()}
        self.assertEqual(self.swap().apply("update", [])["outcome"], "installed")
        after = {p: p.stat().st_mtime_ns for p in (self.home / "voice").rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_new_voice_comes_in(self):
        self.ready(reuse=False, voice_id="b2" * 8)
        self.assertEqual(self.swap().apply("update", [])["outcome"], "installed")
        self.assert_whole("0.7.1")
        self.assertEqual((self.home / "voice/voice-id.txt").read_text(), "b2" * 8)
        self.assertEqual((self.home / "update/previous/voice/voice-id.txt").read_text(), "a1" * 8)

    def test_rollback_when_it_does_not_start(self):
        self.ready(behaviour="crash")
        result = self.swap().apply("update", [])
        self.assertEqual(result["outcome"], "rolled_back")
        self.assertIn("exit code 1", result["reason"])
        self.assert_whole("0.7.0")
        for rel, data in self.old_files.items():
            if not rel.startswith("tracks/"):
                self.assertEqual((self.home / rel).read_bytes(), data, rel)
        self.assert_data_intact()
        state = self.state()
        self.assertIn("0.7.1", state["failed"])
        self.assertEqual(state["rolled_back"]["version"], "0.7.1")
        self.assertFalse((self.home / "update/pending.json").exists())
        self.assertFalse((self.home / "update/journal.json").exists())
        self.assertIsNone(up.ready_update(self.home, "0.7.0"))
        self.assertIn("It will not try 0.7.1 again", result["message"])

    def test_trial_timeout(self):
        self.ready(behaviour="hang")
        started = time.monotonic()
        result = self.swap(trial_wait=2).apply("update", [])
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(result["outcome"], "rolled_back")
        self.assertIn("did not start within 2 seconds", result["reason"])
        self.assert_whole("0.7.0")
        self.assert_data_intact()

    def test_busy_port_is_not_a_failure(self):
        self.ready(behaviour="busy")
        result = self.swap().apply("update", [])
        self.assertEqual(result["outcome"], "busy")
        self.assert_whole("0.7.0")
        self.assert_data_intact()
        self.assertNotIn("0.7.1", self.state().get("failed", {}))
        self.assertIsNotNone(up.ready_update(self.home, "0.7.0"))

    def test_busy_port_never_uses_up_the_tries(self):
        self.ready(behaviour="busy")
        for _ in range(up.MAX_TRIES + 1):
            self.assertEqual(self.swap().apply("update", [])["outcome"], "busy")
        self.assertNotIn("0.7.1", self.state().get("failed", {}))
        self.assertIsNotNone(up.ready_update(self.home, "0.7.0"))

    def test_swaps_cut_short_again_and_again_give_up(self):
        self.ready()

        def crash(phase, _j):
            if phase == "copy_in":
                raise RuntimeError("power cut")
        for _ in range(up.MAX_TRIES):
            with self.assertRaises(RuntimeError):
                self.swap(hook=crash).apply("update", [])
            self.assertEqual(self.swap().recover([])["outcome"], "undone")
        result = self.swap().apply("update", [])
        self.assertEqual(result["outcome"], "refused")
        self.assertIn("0.7.1", self.state()["failed"])
        self.assert_whole("0.7.0")
        self.assert_data_intact()
        self.assertIsNone(up.ready_update(self.home, "0.7.0"))

    def test_locked_file_undoes_cleanly(self):
        self.ready()
        real = os.replace

        def mover(src, dst):
            if src.replace("\\", "/").endswith("_internal/python313.dll"):
                raise PermissionError(32, "in use")
            real(src, dst)
        result = self.swap(mover=mover).apply("update", [])
        self.assertEqual(result["outcome"], "locked")
        self.assertEqual(result["message"], up.LOCKED)
        self.assert_whole("0.7.0")
        self.assert_data_intact()
        self.assertFalse((self.home / "update/journal.json").exists())
        self.assertIsNotNone(up.ready_update(self.home, "0.7.0"))

    @unittest.skipUnless(sys.platform == "win32", "Windows file locks")
    def test_really_locked_file(self):
        self.ready()
        with open(self.home / "_internal/big.pyd", "rb"):
            result = self.swap(lock_tries=3).apply("update", [])
        self.assertEqual(result["outcome"], "locked")
        self.assert_whole("0.7.0")
        self.assert_data_intact()

    def test_refuses_a_file_in_the_way(self):
        self.ready()
        (self.home / "Mine.txt").write_bytes(b"the driver's own")
        new = self.home / "update/new"
        (new / "Mine.txt").write_bytes(b"new program file")
        entries = up.read_files(new)[0] + [up.Entry("Mine.txt", 16, sha(b"new program file"))]
        (new / "files.txt").write_text(up.files_text("0.7.1", entries))
        result = self.swap().apply("update", [])
        self.assertEqual(result["outcome"], "refused")
        self.assertEqual((self.home / "Mine.txt").read_bytes(), b"the driver's own")

    def test_go_back(self):
        self.ready()
        self.assertEqual(self.swap().apply("update", [])["outcome"], "installed")
        updater = up.Updater(self.home, "0.7.1", frozen=True, launch=FakeLaunch(), gate=lambda: False, env={})
        self.assertEqual(updater.previous(), "0.7.0")
        result = self.swap().apply("go-back", [])
        self.assertEqual(result["outcome"], "installed", result)
        self.assert_whole("0.7.0")
        self.assert_data_intact()
        self.assertIn("0.7.1", self.state()["skipped"])
        self.assertIsNone(up.Updater(self.home, "0.7.0", frozen=True, launch=FakeLaunch(), env={}).previous())


class CrashRecovery(TempHome):
    """A crash (or a power cut) after each journal step, then recover(): always one whole version."""

    def run_to_crash(self, at: int, **kw):
        count = [0]

        class Crash(Exception):
            pass

        def hook(phase, _j):
            count[0] += 1
            if count[0] == at:
                raise Crash(phase)
        with self.assertRaises(Crash):
            self.swap(hook=hook, **kw).apply("update", [])
        return count[0]

    def steps(self) -> list[str]:
        seen = []
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        home = Path(d.name) / "RaceEngineer"
        home.mkdir()
        install(home, "0.7.0")
        saved, self.home = self.home, home
        self.ready()
        self.swap(hook=lambda phase, _j: seen.append(phase)).apply("update", [])
        self.home = saved
        return seen

    def test_every_step(self):
        steps = self.steps()
        self.assertEqual(steps[0], "prepare")
        self.assertIn("move_out", steps)
        self.assertIn("copy_in", steps)
        self.assertEqual(steps[-2:], ["maps", "trial"])
        for at in range(1, len(steps) + 1):
            with self.subTest(step=at, phase=steps[at - 1]):
                if (self.home / "update").exists():
                    shutil.rmtree(self.home / "update")
                install(self.home, "0.7.0")
                write_tree(self.home, DATA)
                self.ready()
                self.run_to_crash(at)
                self.assertTrue((self.home / "update/journal.json").exists())
                result = self.swap().recover([])
                expect = "0.7.1" if steps[at - 1] == "trial" else "0.7.0"
                self.assertEqual(result["outcome"], "installed" if expect == "0.7.1" else "undone", result)
                self.assert_whole(expect)
                self.assert_data_intact()
                self.assertFalse((self.home / "update/journal.json").exists())

    def test_crash_part_way_through_a_folder(self):
        self.ready()
        real, calls = os.replace, [0]

        class Crash(Exception):
            pass

        def mover(src, dst):
            calls[0] += 1
            if calls[0] == 4:
                raise Crash()
            real(src, dst)
        with self.assertRaises(Crash):
            self.swap(mover=mover).apply("update", [])
        self.assertEqual(self.swap().recover([])["outcome"], "undone")
        self.assert_whole("0.7.0")
        self.assert_data_intact()

    def test_crash_during_a_rollback(self):
        self.ready(behaviour="crash")
        count = [0]

        def hook(phase, _j):
            if phase == "rollback":
                count[0] += 1
                raise RuntimeError("power cut")
        with self.assertRaises(RuntimeError):
            self.swap(hook=hook).apply("update", [])
        result = self.swap().recover([])
        self.assertEqual(result["outcome"], "rolled_back")
        self.assert_whole("0.7.0")
        self.assert_data_intact()
        self.assertIn("0.7.1", self.state()["failed"])

    def test_trial_killed_twice_rolls_back(self):
        self.ready()

        def kill_at_trial(phase, _j):
            if phase == "trial":
                raise KeyboardInterrupt("console closed")
        with self.assertRaises(KeyboardInterrupt):
            self.swap(hook=kill_at_trial).apply("update", [])
        with self.assertRaises(KeyboardInterrupt):
            self.swap(hook=kill_at_trial).recover([])
        self.assertEqual(up._read_json(self.home / "update/journal.json")["attempts"], 2)
        result = self.swap().recover([])
        self.assertEqual(result["outcome"], "rolled_back")
        self.assertIn("twice", result["reason"])
        self.assert_whole("0.7.0")
        self.assert_data_intact()

    def test_trial_killed_once_is_tried_again(self):
        self.ready()

        def kill_at_trial(phase, _j):
            if phase == "trial":
                raise KeyboardInterrupt("console closed")
        with self.assertRaises(KeyboardInterrupt):
            self.swap(hook=kill_at_trial).apply("update", [])
        result = self.swap().recover([])
        self.assertEqual(result["outcome"], "installed")
        self.assert_whole("0.7.1")

    def test_started_marker_finishes_after_a_crash(self):
        self.ready()

        def after_marker(phase, j):
            if phase == "trial":
                up._write_json(self.home / "update/started.json",
                               {"version": "0.7.1", "pid": 1, "at": time.time() + 1})
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.swap(hook=after_marker).apply("update", [])
        self.assertEqual(self.swap(launch=RecordLaunch()).recover([])["outcome"], "installed")
        self.assert_whole("0.7.1")


# -- start-up and the apply program ------------------------------------------------------------------------------------

class Starting(TempHome):
    def start(self, argv=(), **kw):
        opts = {"frozen": True, "env": {}, "gate": lambda: False, "launch": RecordLaunch()}
        opts.update(kw)
        plan = up.at_start(list(argv), self.home, "0.7.0", **opts)
        up.release_held()
        return plan, opts["launch"]

    def test_hands_a_ready_update_over(self):
        self.ready()
        plan, launch = self.start(["--source", "sim"])
        self.assertEqual(plan.action, "exit")
        self.assertIn("Installing 0.7.1", plan.lines[0])
        folder, args = launch.started[0]
        self.assertEqual(folder, self.home / "update/new")
        self.assertEqual(args[:3], [up.APPLY_FLAG, "--home", str(self.home)])
        self.assertEqual(args[-3:], ["--", "--source", "sim"])

    def test_not_while_a_game_runs(self):
        self.ready()
        plan, launch = self.start(gate=lambda: True)
        self.assertEqual(plan.action, "run")
        self.assertEqual(launch.started, [])
        self.assertIn("goes in next time", plan.lines[0])

    def test_not_when_off(self):
        self.ready()
        self.assertEqual(self.start([up.NO_CHECK_FLAG])[0].action, "run")
        self.assertEqual(self.start(env={up.NO_CHECK_ENV: "1"})[0].action, "run")
        up.save_update_settings(self.home / "settings.json", mode="off")
        plan, launch = self.start()
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertIsNotNone(up.ready_update(self.home, "0.7.0"))

    def test_not_while_another_copy_runs(self):
        self.ready()
        other = up.FolderLock(self.home)
        self.assertTrue(other.acquire())
        self.addCleanup(other.release)
        plan, launch = self.start()
        if sys.platform == "win32":
            self.assertEqual((plan.action, launch.started), ("run", []))

    def test_trial_start_does_nothing_more(self):
        self.ready()
        plan, launch = self.start(env={up.TRIAL_ENV: "1"})
        self.assertEqual((plan.action, launch.started), ("run", []))

    def test_never_a_git_checkout_or_source(self):
        self.ready()
        (self.home / ".git").mkdir()
        before = files_of(self.home)
        for frozen in (True, False):
            plan, launch = self.start(frozen=frozen)
            self.assertEqual((plan.action, launch.started), ("run", []))
        (self.home / ".git").rmdir()
        plan, launch = self.start(frozen=False)
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertEqual(files_of(self.home), {k: v for k, v in before.items()})
        self.assertEqual(up.install_kind(self.home, False), "source")
        (self.home / "files.txt").unlink()
        self.assertEqual(up.install_kind(self.home, True), "source")

    def test_journal_hands_over_to_put_it_right(self):
        self.ready()
        up._write_json(self.home / "update/journal.json", {"kind": "update", "phase": "move_out",
                                                           "out": [], "in": []})
        plan, launch = self.start(["--port", "8771"])
        self.assertEqual(plan.action, "exit")
        folder, args = launch.started[0]
        self.assertEqual(folder, self.home / "update/new")
        self.assertIn("--recover", args)
        self.assertEqual(args[-2:], ["--port", "8771"])

    def test_cleans_up_after_a_good_start(self):
        self.ready()
        self.assertEqual(self.swap().apply("update", [])["outcome"], "installed")
        (self.home / "update/download/RaceEngineer-0.7.1-app.zip").touch()
        plan, launch = self.start()
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertFalse((self.home / "update/new").exists())
        self.assertFalse((self.home / "update/download").exists())
        self.assertTrue((self.home / "update/previous/fake_app.py").exists())
        self.assertNotIn("cleanup", self.state())

    def test_the_updaters_own_copy_never_runs_as_the_app(self):
        self.ready()
        plan = up.at_start([], self.home / "update/new", "0.7.1", frozen=True, env={}, gate=lambda: False,
                           launch=RecordLaunch())
        self.assertEqual((plan.action, plan.code), ("exit", 1))
        self.assertEqual(up.install_kind(self.home / "update/new", True), "copy")

    def test_apply_main(self):
        self.ready()
        exe = self.home / "update/new/RaceEngineer.exe"
        opts = {"lock_delay": 0.01, "poll": 0.05, "gate": lambda: False}
        lines = []
        code = up.apply_main([up.APPLY_FLAG, "--home", str(self.home), "--", "--source", "sim"], exe=exe,
                             launch=FakeLaunch(), say=lines.append, swap_options=opts)
        self.assertEqual(code, 0, lines)
        self.assert_whole("0.7.1")
        self.assert_data_intact()

    def test_apply_main_with_a_game_running_changes_nothing(self):
        self.ready()
        launch = RecordLaunch()
        code = up.apply_main([up.APPLY_FLAG, "--home", str(self.home), "--", "--source", "sim"],
                             exe=self.home / "update/new/RaceEngineer.exe", launch=launch, say=lambda *_: None,
                             swap_options={"gate": lambda: True})
        self.assertEqual(code, 1)
        self.assert_whole("0.7.0")
        self.assertEqual(launch.started, [(self.home, ["--source", "sim"])])   # the old one starts again
        self.assertIsNotNone(up.ready_update(self.home, "0.7.0"))

    def test_apply_main_refuses_other_folders(self):
        self.ready()
        say = []
        code = up.apply_main([up.APPLY_FLAG, "--home", str(self.home)], exe=self.home / "RaceEngineer.exe",
                             launch=RecordLaunch(), say=say.append)
        self.assertEqual(code, 2)
        (self.home / ".git").mkdir()
        code = up.apply_main([up.APPLY_FLAG, "--home", str(self.home)],
                             exe=self.home / "update/new/RaceEngineer.exe", launch=RecordLaunch(), say=say.append)
        self.assertEqual(code, 2)
        self.assert_whole("0.7.0")

    def test_mark_started_only_on_a_trial(self):
        self.assertFalse(up.mark_started(self.home, "0.7.1", env={}))
        self.assertFalse((self.home / "update/started.json").exists())
        self.assertTrue(up.mark_started(self.home, "0.7.1", env={up.TRIAL_ENV: "1"}))
        self.assertEqual(up._read_json(self.home / "update/started.json")["version"], "0.7.1")

    def test_parse_apply_args(self):
        got = up.parse_apply_args([up.APPLY_FLAG, "--go-back", "--home", "H", "--wait-pid", "12", "--", "--home",
                                   "x"])
        self.assertEqual(got, {"kind": "go-back", "home": "H", "pid": 12, "args": ["--home", "x"]})


class Locks(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "a Windows named mutex")
    def test_one_holder_per_folder(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, c = up.FolderLock(d), up.FolderLock(d), up.FolderLock(Path(d) / "other")
            self.assertTrue(a.acquire())
            self.assertFalse(b.acquire())
            self.assertTrue(c.acquire())
            b.release()
            self.assertFalse(b.wait_free(0.6, sleep=lambda s: None))
            a.release()
            self.assertTrue(b.wait_free(1))
            b.release()
            c.release()


class Gate(unittest.TestCase):
    def test_each_part(self):
        from race_engineer import auto_source
        with mock.patch.object(auto_source, "lmu_running", return_value=False), \
                mock.patch.object(auto_source, "lmu_window_alive", return_value=False), \
                mock.patch.object(auto_source, "iracing_running", return_value=False), \
                mock.patch.object(up, "running_programs", return_value={"explorer.exe"}):
            self.assertFalse(up.game_running())
            self.assertTrue(up.game_running(lambda: True))
            self.assertFalse(up.game_running(lambda: 1 / 0))
            with mock.patch.object(up, "running_programs", return_value={"le mans ultimate.exe"}):
                self.assertTrue(up.game_running())
            with mock.patch.object(auto_source, "iracing_running", return_value=True):
                self.assertTrue(up.game_running())
            with mock.patch.object(auto_source, "lmu_running", return_value=True):
                # LMU's map left open by another program, the game closed: not a game
                self.assertFalse(up.game_running())
                with mock.patch.object(up, "running_programs", return_value=set()):
                    self.assertTrue(up.game_running())   # no process list: the map counts
            with mock.patch.object(auto_source, "lmu_window_alive", return_value=True):
                self.assertTrue(up.game_running())       # LMU's map names an open game window

    def test_process_list(self):
        names = up.running_programs()
        if sys.platform == "win32":
            self.assertIn(Path(sys.executable).name.lower(), names)


# -- the Updater: modes, checks, back-off ---------------------------------------------------------------------------------

class UpdaterHome(TempHome):
    """A temporary packaged folder and a fake release on this PC (the loopback override)."""

    def setUp(self):
        super().setUp()
        self.server = FakeRelease()
        self.addCleanup(self.server.stop)
        self.manifest, self.assets, _files = release("0.7.1")
        self.server.publish(self.manifest, self.assets)
        self.now = [1_000_000.0]
        self.said = []
        self.env = {up.URL_ENV: self.server.url()}

    def updater(self, **kw):
        opts = {"frozen": True, "launch": FakeLaunch(), "gate": lambda: False,
                "env": self.env, "clock": lambda: self.now[0], "say": self.said.append,
                "background": False, "rate": None}
        opts.update(kw)
        return up.Updater(self.home, "0.7.0", **opts)

    def pending(self):
        """The ready update, as the race engineer started with the same override sees it."""
        return up.ready_update(self.home, "0.7.0", self.env)

    def names(self):
        return [n for n, _r in self.server.requests]


class Updating(UpdaterHome):
    def test_auto_fetches_only_the_app_when_the_voice_is_the_same(self):
        u = self.updater()
        self.assertEqual(u.mode(), "auto")
        self.assertTrue(u.show_card())
        u.tick()
        self.assertEqual(self.names(), ["latest.json", self.manifest["app"]["name"]])
        pending = self.pending()
        self.assertEqual(pending["version"], "0.7.1")
        self.assertTrue(pending["voice_reused"])
        status = u.status()
        self.assertEqual(status["state"], "ready")
        self.assertEqual(status["line"], "0.7.1 is ready: used next time you start.")
        self.assertTrue(status["can"]["install"])
        self.assertEqual(status["notes"][0]["version"], "0.7.1")
        self.assertIn("Race engineer 0.7.1 is ready", self.said[0])
        self.assert_whole("0.7.0")
        self.assert_data_intact()

    def test_auto_fetches_a_new_voice(self):
        self.manifest, self.assets, _f = release("0.7.1", voice_id="b2" * 8)
        self.server.publish(self.manifest, self.assets)
        self.updater().tick()
        self.assertEqual(self.names(), ["latest.json", self.manifest["app"]["name"], self.manifest["voice"]["name"]])
        self.assertFalse(self.pending()["voice_reused"])

    def test_tell_only_tells(self):
        up.save_update_settings(self.home / "settings.json", mode="tell")
        u = self.updater()
        u.tick()
        u.tick()
        self.assertEqual(self.names(), ["latest.json"])
        self.assertEqual(u.status()["state"], "available")
        self.assertEqual(self.said, [up.OUT_TELL.format(v="0.7.1")])
        self.assertTrue(u.status()["can"]["download"])
        ok, _msg = u.download()
        self.assertTrue(ok)
        u.tick()
        self.assertIsNotNone(self.pending())

    def test_off_does_nothing(self):
        up.save_update_settings(self.home / "settings.json", mode="off")
        u = self.updater()
        u.tick()
        self.assertEqual(self.server.requests, [])
        self.assertEqual(u.status()["state"], "off")
        u2 = self.updater(argv=[up.NO_CHECK_FLAG])
        up.save_update_settings(self.home / "settings.json", mode="auto")
        u2.tick()
        self.assertEqual(self.server.requests, [])
        self.assertFalse(u2.show_card())

    def test_nothing_while_a_game_runs(self):
        u = self.updater(gate=lambda: True)
        u.tick()
        self.assertEqual(self.server.requests, [])
        self.assertFalse(u.check_now()[0])

    def test_manual_only_is_never_fetched(self):
        self.server.publish(dict(self.manifest, manual_only=True), self.assets)
        u = self.updater()
        u.tick()
        self.assertEqual(self.names(), ["latest.json"])
        self.assertEqual(u.status()["state"], "manual")
        self.assertFalse(u.download()[0])
        self.assertIn("cannot be fetched", self.said[0])

    def test_blocked_skipped_and_failed_are_not_offered(self):
        self.server.publish(dict(self.manifest, blocked=["0.7.1"]), self.assets)
        u = self.updater()
        u.tick()
        self.assertEqual(u.status()["state"], "up_to_date")
        self.assertEqual(self.names(), ["latest.json"])
        for key, value in (("skipped", ["0.7.1"]), ("failed", {"0.7.1": "it stopped at start"})):
            up._write_json(self.home / "update/state.json", {key: value})
            self.server.publish(self.manifest, self.assets)
            u.check(force=True)
            u.tick()
            self.assertEqual(u.status()["state"], "up_to_date", key)
            self.assertNotIn(self.manifest["app"]["name"], self.names())

    def test_a_ready_update_blocked_later_is_dropped(self):
        u = self.updater()
        u.tick()
        self.assertIsNotNone(self.pending())
        self.server.publish(dict(self.manifest, blocked=["0.7.1"]), self.assets)
        u.check(force=True)
        self.assertIsNone(self.pending())
        self.assertFalse((self.home / "update/new").exists())

    def test_twenty_four_hours_and_back_off(self):
        u = self.updater()
        self.assertEqual(u.check(), "available")
        self.assertEqual(u.check(), "available")
        self.assertEqual(self.names(), ["latest.json"])
        self.now[0] += up.CHECK_EVERY - 60
        u.check()
        self.assertEqual(len(self.server.requests), 1)
        self.now[0] += 120
        u.check()
        self.assertEqual(len(self.server.requests), 2)
        self.server.stop()                            # offline from now on
        start = self.now[0] + up.CHECK_EVERY
        self.now[0] = start
        waits = []
        for _ in range(4):
            self.assertEqual(u.check(), "error")
            state = self.state()
            waits.append(state["next_check"] - self.now[0])
            self.assertEqual(u.check(), "available")  # not due: no retry loop
            self.now[0] = state["next_check"]
        self.assertEqual(waits, [3600, 6 * 3600, 24 * 3600, 24 * 3600])
        self.assertEqual(u.status()["latest"], "0.7.1")

    def test_offline_status(self):
        self.server.stop()
        u = self.updater()
        u.tick()
        self.assertEqual(u.status()["line"], "Could not check (no internet?)")

    def test_self_test_failure_keeps_the_old_version(self):
        self.manifest, self.assets, _f = release("0.7.1", behaviour="selftest-fail")
        self.server.publish(self.manifest, self.assets)
        u = self.updater()
        u.tick()
        self.assertIsNone(self.pending())
        self.assertFalse((self.home / "update/new").exists())
        self.assertEqual(u.status()["line"], up.AV_BLOCKED.format(old="0.7.0"))
        before = len(self.server.requests)
        u.tick()                                       # held for a day, not tried again at once
        self.assertEqual(len(self.server.requests), before)

    def test_damaged_download(self):
        self.manifest["app"]["sha256"] = "0" * 64
        self.server.publish(self.manifest, self.assets)
        u = self.updater()
        u.tick()
        self.assertEqual(u.status()["line"], up.DAMAGED)
        self.assertEqual(list((self.home / "update/download").iterdir()), [])

    def test_from_source_tells_only(self):
        u = self.updater(frozen=False)
        self.assertEqual((u.kind, u.mode()), ("source", "tell"))
        self.assertFalse(u.show_card())
        u.tick()
        self.assertEqual(self.names(), ["latest.json"])
        self.assertEqual(self.said, [up.OUT_SOURCE.format(v="0.7.1")])
        self.assertFalse(u.fetch(by_driver=True))
        self.assertFalse(u.download()[0])
        self.assertFalse(u.install_now()[0])
        self.assertTrue(u.skip()[0])
        self.assertEqual(u.status()["state"], "up_to_date")   # kept, in memory
        self.assertFalse((self.home / "update").exists())     # nothing is written into a source folder

    def test_git_checkout_tells_only(self):
        (self.home / ".git").mkdir()
        u = self.updater()
        self.assertEqual(u.kind, "source")
        u.tick()
        self.assertEqual(self.names(), ["latest.json"])
        self.assertFalse((self.home / "update").exists())     # no state.json in a git checkout either

    def test_choices_only_add_settings(self):
        u = self.updater()
        self.assertTrue(u.card("tell")[0])
        data = json.loads((self.home / "settings.json").read_text())
        self.assertEqual(data["voice"], {"speaker": "p254"})
        self.assertEqual(data["keep"], 1)
        self.assertEqual(data["update"], {"mode": "tell", "card_done": True})
        self.assertFalse(u.show_card())
        self.assertFalse(u.set_mode("sometimes")[0])
        self.assertTrue(u.set_mode("off")[0])
        self.assertEqual(u.mode(), "off")

    def test_skip_and_dismiss(self):
        u = self.updater()
        u.tick()
        self.assertTrue(u.skip()[0])
        self.assertIsNone(self.pending())
        self.assertEqual(u.status()["state"], "up_to_date")
        up._write_json(self.home / "update/state.json", {**self.state(), "updated": {"version": "0.7.1"}})
        self.assertTrue(u.dismiss("updated")[0])
        self.assertNotIn("updated", self.state())

    def test_install_now_hands_over(self):
        u = self.updater(launch=RecordLaunch(), argv=["--port", "8772"])
        u.launch = FakeLaunch()
        u.tick()
        u.launch = RecordLaunch()
        u.gate = lambda: True
        self.assertFalse(u.install_now()[0])
        u.gate = lambda: False
        exited = threading.Event()
        u.exit_app = exited.set
        ok, message = u.install_now()
        self.assertTrue(ok)
        self.assertIn("Installing 0.7.1", message)
        folder, args = u.launch.started[0]
        self.assertEqual(folder, self.home / "update/new")
        self.assertEqual(args[-2:], ["--port", "8772"])
        self.assertTrue(exited.wait(5))

    def test_rolled_back_card_has_an_issue_link(self):
        up._write_json(self.home / "update/state.json",
                       {"rolled_back": {"version": "0.7.1", "from": "0.7.0", "reason": "it stopped at start"}})
        card = self.updater().status()["rolled_back"]
        self.assertTrue(card["issue_url"].startswith("https://github.com/yiddifliddo/race-pitwall/issues/new?"))


# -- review fixes: each test fails on the code before the fix ----------------------------------------------------------

class EnvLaunch(FakeLaunch):
    """FakeLaunch that also records the environment each program got."""

    def __init__(self):
        super().__init__()
        self.envs = []

    def start(self, folder, args, *, env=None, console=None):
        self.envs.append((Path(folder), list(args), up.child_env() if env is None else dict(env)))
        return super().start(folder, args, env=env, console=console)


class RecordEnvLaunch(RecordLaunch):
    def __init__(self):
        super().__init__()
        self.envs = []

    def start(self, folder, args, *, env=None, console=None):
        self.envs.append((Path(folder), list(args), up.child_env() if env is None else dict(env)))
        return super().start(folder, args, env=env, console=console)


class Crash(Exception):
    pass


class UndoTwice(TempHome):
    """An undo cut short (or finished, with the journal not yet removed) is safe to run again: the old
    version's files are never removed once they are back."""

    def fresh(self, **kw):
        if (self.home / "update").exists():
            shutil.rmtree(self.home / "update")
        install(self.home, "0.7.0")
        write_tree(self.home, DATA)
        self.ready(**kw)

    def assert_old_and_updatable(self):
        self.assert_whole("0.7.0")
        self.assert_data_intact()
        self.assertEqual(up.install_kind(self.home, True), "packaged")
        self.assertFalse((self.home / "update/journal.json").exists())

    def test_crash_at_each_move_back_of_a_rollback(self):
        crashes = 0
        for at in range(1, 40):
            self.fresh(behaviour="crash")
            real, state = os.replace, {"on": False, "n": 0}

            def hook(phase, _j):
                if phase == "rollback":
                    state["on"] = True

            def mover(src, dst, at=at):
                if state["on"]:
                    state["n"] += 1
                    if state["n"] == at:
                        raise Crash("power cut")
                real(src, dst)
            try:
                result = self.swap(hook=hook, mover=mover).apply("update", [])
            except Crash:
                crashes += 1
                result = self.swap().recover([])
            with self.subTest(move_back=at):
                self.assertEqual(result["outcome"], "rolled_back", result)
                self.assert_old_and_updatable()
            if state["n"] < at:
                break                                   # every move back has had its crash
        self.assertGreater(crashes, 5)

    def test_power_cut_straight_after_a_whole_undo(self):
        class CutAfterUndo(up.Swap):
            def _undo(self, j):
                super()._undo(j)
                raise Crash("power cut before the journal went")

        def opts():
            return {"launch": FakeLaunch(), "gate": lambda: False, "trial_wait": 30, "lock_delay": 0.01,
                    "poll": 0.05, "say": lambda *_: None}
        # a rollback
        self.fresh(behaviour="crash")
        with self.assertRaises(Crash):
            CutAfterUndo(self.home, **opts()).apply("update", [])
        self.assertTrue((self.home / "update/journal.json").exists())
        self.assertEqual(self.swap().recover([])["outcome"], "rolled_back")
        self.assert_old_and_updatable()
        # a swap cut short, undone by recover, cut again, then recover once more
        self.fresh()

        def cut(phase, _j):
            if phase == "maps":
                raise Crash("power cut")
        with self.assertRaises(Crash):
            self.swap(hook=cut).apply("update", [])
        with self.assertRaises(Crash):
            CutAfterUndo(self.home, **opts()).recover([])
        self.assertEqual(self.swap().recover([])["outcome"], "undone")
        self.assert_old_and_updatable()

    def test_disk_full_then_a_locked_file_through_apply_main(self):
        self.ready()
        real_copy, real_move = shutil.copyfile, os.replace
        copies, locks = [0], [0]

        def copyfile(src, dst, *a, **k):
            copies[0] += 1
            if copies[0] == 4:
                raise OSError(28, "No space left on device")
            return real_copy(src, dst, *a, **k)

        def mover(src, dst):
            # moving python313.dll back from update\previous: in use for the first undo only
            if "previous" in src and src.replace("\\", "/").endswith("_internal/python313.dll") and locks[0] < 2:
                locks[0] += 1
                raise PermissionError(32, "in use")
            real_move(src, dst)
        launch = EnvLaunch()
        with mock.patch.object(up.shutil, "copyfile", copyfile):
            code = up.apply_main([up.APPLY_FLAG, "--home", str(self.home), "--", "--source", "sim"],
                                 exe=self.home / "update/new/RaceEngineer.exe", launch=launch, say=lambda *_: None,
                                 swap_options={"lock_delay": 0.01, "lock_tries": 2, "poll": 0.05,
                                               "gate": lambda: False, "mover": mover})
        self.assertEqual(code, 1)
        self.assertEqual(locks[0], 2)
        self.assert_old_and_updatable()


class GoBackKept(TempHome):
    """Go back's copy (update\\previous) survives an update that does not stay in."""

    def installed_071(self):
        self.ready()
        self.assertEqual(self.swap().apply("update", [])["outcome"], "installed")
        self.version = "0.7.1"
        self.ready("0.7.2")

    def go_back_to(self):
        return up.Updater(self.home, "0.7.1", frozen=True, launch=FakeLaunch(), gate=lambda: False, env={}).previous()

    def test_kept_after_a_locked_update(self):
        self.installed_071()
        real = os.replace

        def mover(src, dst):
            if src.replace("\\", "/").endswith("RaceEngineer/_internal/python313.dll"):
                raise PermissionError(32, "in use")
            real(src, dst)
        self.assertEqual(self.swap(mover=mover).apply("update", [])["outcome"], "locked")
        self.assertEqual(self.go_back_to(), "0.7.0")
        self.assertEqual((self.home / "update/previous/fake_app.py").read_bytes(), self.old_files["fake_app.py"])
        self.assertFalse((self.home / "update" / up.KEEP).exists())

    def test_kept_after_a_rollback_and_a_crash_in_prepare(self):
        self.installed_071()
        shutil.rmtree(self.home / "update/new")
        self.ready("0.7.2", behaviour="crash")
        self.assertEqual(self.swap().apply("update", [])["outcome"], "rolled_back")
        self.assertEqual(self.go_back_to(), "0.7.0")
        state = up._read_json(self.home / "update/state.json")
        state.get("failed", {}).pop("0.7.2", None)
        up._write_json(self.home / "update/state.json", state)
        shutil.rmtree(self.home / "update/new")
        self.ready("0.7.2")

        def cut(phase, _j):
            if phase == "move_out":
                raise Crash("power cut")
        with self.assertRaises(Crash):
            self.swap(hook=cut).apply("update", [])
        self.assertEqual(self.swap().recover([])["outcome"], "undone")
        self.assertEqual(self.go_back_to(), "0.7.0")

    def test_replaced_once_the_new_version_is_in(self):
        self.installed_071()
        self.assertEqual(self.swap().apply("update", [])["outcome"], "installed")
        prev = up.Updater(self.home, "0.7.2", frozen=True, launch=FakeLaunch(), gate=lambda: False, env={}).previous()
        self.assertEqual(prev, "0.7.1")
        self.assertFalse((self.home / "update" / up.KEEP).exists())


class NoLoop(TempHome):
    """After an update that does not go in, the old version the apply program starts again runs as
    normal (and says why) instead of handing over again at once."""

    def apply(self, **swap_options):
        launch = EnvLaunch()
        lines = []
        opts = {"lock_delay": 0.01, "lock_tries": 2, "poll": 0.05, "gate": lambda: False}
        opts.update(swap_options)
        code = up.apply_main([up.APPLY_FLAG, "--home", str(self.home), "--", "--source", "sim"],
                             exe=self.home / "update/new/RaceEngineer.exe", launch=launch, say=lines.append,
                             swap_options=opts)
        self.assertEqual(code, 1, lines)
        restarts = [e for f, a, e in launch.envs
                    if f == self.home and a == ["--source", "sim"] and up.TRIAL_ENV not in e]
        self.assertEqual(len(restarts), 1)
        return restarts[0], lines

    def restart(self, env):
        launch = RecordLaunch()
        plan = up.at_start(["--source", "sim"], self.home, "0.7.0", frozen=True, env=env, gate=lambda: False,
                           launch=launch)
        up.release_held()
        return plan, launch

    def check(self, env, lines, *, pending_kept: bool):
        plan, launch = self.restart(env)
        self.assertEqual((plan.action, launch.started), ("run", []))      # no second hand-over
        self.assertEqual(plan.lines[0], lines[-1])                        # and it says why
        self.assert_whole("0.7.0")
        self.assert_data_intact()
        # the next start of the driver's own does try again (or not, if update\new was thrown away)
        plan, launch = self.restart({})
        self.assertEqual(plan.action == "exit", pending_kept)

    def test_busy_port(self):
        self.ready(behaviour="busy")
        env, lines = self.apply()
        self.assertEqual(env[up.HELD_ENV], up.BUSY.format(v="0.7.1"))
        self.check(env, lines, pending_kept=True)

    def test_locked_file(self):
        self.ready()
        real = os.replace

        def mover(src, dst):
            if src.replace("\\", "/").endswith("RaceEngineer/_internal/python313.dll"):
                raise PermissionError(32, "in use")
            real(src, dst)
        env, lines = self.apply(mover=mover)
        self.check(env, lines, pending_kept=True)

    def test_disk_full(self):
        self.ready()
        real, n = shutil.copyfile, [0]

        def copyfile(src, dst, *a, **k):
            n[0] += 1
            if n[0] == 3:
                raise OSError(28, "No space left on device")
            return real(src, dst, *a, **k)
        with mock.patch.object(up.shutil, "copyfile", copyfile):
            env, lines = self.apply()
        self.check(env, lines, pending_kept=True)

    def test_file_in_the_way(self):
        self.ready()
        (self.home / "Mine.txt").write_bytes(b"the driver's own")
        new = self.home / "update/new"
        (new / "Mine.txt").write_bytes(b"new program file")
        entries = up.read_files(new)[0] + [up.Entry("Mine.txt", 16, sha(b"new program file"))]
        (new / "files.txt").write_text(up.files_text("0.7.1", entries))
        env, lines = self.apply()
        self.check(env, lines, pending_kept=True)
        self.assertEqual((self.home / "Mine.txt").read_bytes(), b"the driver's own")

    def test_damaged_copy_is_thrown_away(self):
        self.ready()
        (self.home / "update/new/_internal/big.pyd").write_bytes(b"\0" * 1000)
        env, lines = self.apply()
        self.assertIn("missing or changed", lines[-1])
        self.check(env, lines, pending_kept=False)
        self.assertFalse((self.home / "update/pending.json").exists())
        self.assertFalse((self.home / "update/new").exists())       # gone at the next start

    def test_test_fail_switch_is_for_the_trial_only(self):
        # The packaged test found it: with RACE_ENGINEER_TEST_FAIL_START=1 the old "-test" build the
        # rollback started again stopped too, so no race engineer was left running.
        self.ready(behaviour="crash")
        with mock.patch.dict(os.environ, {up.FAIL_START_ENV: "1"}):
            launch = EnvLaunch()
            code = up.apply_main([up.APPLY_FLAG, "--home", str(self.home), "--", "--source", "sim"],
                                 exe=self.home / "update/new/RaceEngineer.exe", launch=launch, say=[].append,
                                 swap_options={"poll": 0.05, "gate": lambda: False})
        self.assertEqual(code, 1)
        trials = [e for _f, _a, e in launch.envs if e.get(up.TRIAL_ENV) == "1"]
        restarts = [e for _f, _a, e in launch.envs if up.HELD_ENV in e]
        self.assertTrue(trials)
        self.assertTrue(all(e.get(up.FAIL_START_ENV) == "1" for e in trials))
        self.assertEqual(len(restarts), 1)
        self.assertNotIn(up.FAIL_START_ENV, restarts[0])
        self.assert_whole("0.7.0")

    def test_held_marker_is_for_one_start_only(self):
        self.ready()
        with mock.patch.dict(os.environ, {up.HELD_ENV: up.BUSY.format(v="0.7.1")}):
            plan = up.at_start([], self.home, "0.7.0", frozen=True, gate=lambda: False, launch=RecordLaunch())
            up.release_held()
            self.assertNotIn(up.HELD_ENV, os.environ)
        self.assertEqual(plan.action, "run")
        self.assertEqual(plan.lines, [up.BUSY.format(v="0.7.1")])


class StartedByTheWindow(UpdaterHome):
    """The race engineer the download's start window starts (RACE_ENGINEER_START_WINDOW=1): the window's
    own Updater, which holds the folder, fetches and installs, so this one checks only when asked and says
    what the state is. Two Updaters fetching into one update folder at once would spoil each other's files."""

    def test_it_never_fetches_or_installs(self):
        u = self.updater(env={**self.env, up.WINDOW_ENV: "1"})
        self.assertTrue(u.by_window)
        u.tick()
        self.assertEqual(self.server.requests, [])             # the window's own Updater checks
        self.assertTrue(u.check_now()[0])                       # Check now (on /setup, or passed on) still checks
        u.tick()
        self.assertEqual(self.names(), ["latest.json"])
        self.assertIsNone(self.pending())
        self.assertEqual(self.said, [])
        st = u.status()
        self.assertTrue(st["by_window"])
        self.assertEqual(st["state"], "available")
        self.assertEqual(st["line"], up.BY_WINDOW_OUT.format(v="0.7.1"))    # where to fetch it, with no button here
        self.assertFalse(any(st["can"][k] for k in ("download", "install", "go_back")))
        self.assertTrue(st["can"]["check"] and st["can"]["skip"])
        for action in (u.download, u.install_now, u.go_back):
            self.assertEqual(action(), (False, up.BY_WINDOW))
        self.assertFalse(u.fetch(by_driver=True))
        self.assertEqual(self.names(), ["latest.json"])
        # The window's own Updater (no marker) fetches as before ...
        w = self.updater()
        self.assertFalse(w.by_window)
        self.assertFalse(w.status()["by_window"])
        w.tick()
        self.assertEqual(self.pending()["version"], "0.7.1")
        # ... and the race engineer it started shows the update ready, with no Install of its own.
        st = u.status()
        self.assertEqual(st["state"], "ready")
        self.assertEqual(st["line"], "0.7.1 is ready: it goes in the next time the start window opens, or press "
                                     "Install and restart now in its Updates row.")
        self.assertFalse(st["can"]["install"])
        self.assertTrue(w.status()["can"]["install"])
        self.assertEqual(w.status()["line"], "0.7.1 is ready: used next time you start.")   # the window's own

    def test_from_source_or_with_no_marker_nothing_changes(self):
        self.assertFalse(self.updater(frozen=False, env={**self.env, up.WINDOW_ENV: "1"}).by_window)
        self.assertFalse(self.updater(env={**self.env, up.WINDOW_ENV: "0"}).by_window)


class OneRunMarkers(TempHome):
    """RACE_ENGINEER_TRIAL and RACE_ENGINEER_UPDATE_HELD never pass on to a later start (nor
    RACE_ENGINEER_START_WINDOW)."""

    def test_child_env(self):
        with mock.patch.dict(os.environ, {up.TRIAL_ENV: "1", up.HELD_ENV: "x", "RACE_ENGINEER_KEEP": "y"}):
            env = up.child_env()
            self.assertNotIn(up.TRIAL_ENV, env)
            self.assertNotIn(up.HELD_ENV, env)
            self.assertEqual(env["RACE_ENGINEER_KEEP"], "y")
        with mock.patch.dict(os.environ, {up.WINDOW_ENV: "1"}):        # only the start window sets it
            self.assertNotIn(up.WINDOW_ENV, up.child_env())
            self.assertEqual(up.child_env(**{up.TRIAL_ENV: "1"})[up.TRIAL_ENV], "1")

    def test_launch_start_leaves_the_trial_marker_out(self):
        out = self.home / "env-seen.txt"

        class Dump(up.Launch):
            console = False

            def command(self, folder, args):
                return [sys.executable, "-c",
                        "import os, sys; open(sys.argv[1], 'w').write(os.environ.get('RACE_ENGINEER_TRIAL', '-')"
                        " + os.environ.get('RACE_ENGINEER_UPDATE_HELD', '-'))", str(out)]
        with mock.patch.dict(os.environ, {up.TRIAL_ENV: "1", up.HELD_ENV: "x"}):
            proc = Dump().start(self.home, [])
        proc.wait(30)
        self.assertEqual(out.read_text(), "--")

    def test_mark_started_ends_the_trial_for_this_process(self):
        with mock.patch.dict(os.environ, {up.TRIAL_ENV: "1"}):
            self.assertTrue(up.mark_started(self.home, "0.7.1"))
            self.assertNotIn(up.TRIAL_ENV, os.environ)
        self.assertEqual(up._read_json(self.home / "update/started.json")["version"], "0.7.1")


class StartRules(TempHome):
    def start(self, argv=(), **kw):
        opts = {"frozen": True, "env": {}, "gate": lambda: False, "launch": RecordLaunch()}
        opts.update(kw)
        plan = up.at_start(list(argv), self.home, "0.7.0", **opts)
        up.release_held()
        return plan, opts["launch"]

    def test_a_ready_copy_whose_program_went_is_thrown_away(self):
        self.ready()
        (self.home / "update/new/fake_app.py").unlink()        # quarantined after the self-test
        plan, launch = self.start()
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertFalse((self.home / "update/pending.json").exists())
        self.assertFalse((self.home / "update/new").exists())

    def test_repair_waits_for_no_game_while_the_folder_is_whole(self):
        self.ready()
        up._write_json(self.home / "update/journal.json", {"kind": "update", "phase": "trial", "kept": [],
                                                           "out": [], "in": []})
        plan, launch = self.start(gate=lambda: True)
        self.assertEqual((plan.action, launch.started, plan.lines), ("run", [], [up.FIX_LATER]))
        plan, launch = self.start(gate=lambda: False)
        self.assertEqual(plan.action, "exit")
        self.assertIn("--recover", launch.started[0][1])

    def test_repair_goes_ahead_when_the_folder_is_not_whole(self):
        self.ready()
        up._write_json(self.home / "update/journal.json", {"kind": "update", "phase": "move_out", "kept": [],
                                                           "out": [], "in": []})
        (self.home / "fake_app.py").unlink()                    # moved out: no whole version here
        plan, launch = self.start(gate=lambda: True)
        self.assertEqual(plan.action, "exit")
        self.assertIn("--recover", launch.started[0][1])

    def test_staged_from_a_local_fake_release_is_not_used_without_it(self):
        self.ready()
        fake = "http://127.0.0.1:8771/latest.json"
        p = up._read_json(self.home / "update/pending.json")
        up._write_json(self.home / "update/pending.json", {**p, "source": fake})
        self.assertIsNotNone(up.ready_update(self.home, "0.7.0", {up.URL_ENV: fake}))
        self.assertIsNone(up.ready_update(self.home, "0.7.0", {}))
        plan, launch = self.start(env={})
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertFalse((self.home / "update/pending.json").exists())

    def test_a_test_version_only_with_the_override(self):
        self.ready("0.7.1-test1")
        fake = "http://127.0.0.1:8771/latest.json"
        self.assertIsNone(up.ready_update(self.home, "0.7.0", {}))
        p = up._read_json(self.home / "update/pending.json")
        up._write_json(self.home / "update/pending.json", {**p, "source": fake})
        self.assertEqual(up.ready_update(self.home, "0.7.0", {up.URL_ENV: fake})["version"], "0.7.1-test1")


class FetchRules(UpdaterHome):
    def app_requests(self):
        return self.names().count(self.manifest["app"]["name"])

    def test_a_damaged_download_backs_off(self):
        self.manifest["app"]["sha256"] = "0" * 64
        self.server.publish(self.manifest, self.assets)
        u = self.updater()
        u.tick()
        u.tick()
        u.tick()
        self.assertEqual(self.app_requests(), 1)               # not every minute
        self.assertEqual(u.status()["line"], up.DAMAGED)
        self.now[0] += 3600
        u.tick()
        self.assertEqual(self.app_requests(), 2)
        u.tick()
        self.assertEqual(self.app_requests(), 2)               # now 6 hours
        self.assertTrue(u.download()[0])                       # Download tries at once
        u.tick()
        self.assertEqual(self.app_requests(), 3)

    def test_a_missing_file_says_so_and_backs_off(self):
        self.server.publish(self.manifest, {k: v for k, v in self.assets.items() if not k.endswith("-app.zip")})
        u = self.updater()
        u.tick()
        u.tick()
        self.assertEqual(self.app_requests(), 1)
        self.assertEqual(u.status()["line"], up.NOT_FOUND)

    def test_a_cut_off_download_carries_on_after_a_few_minutes(self):
        self.server.drop_after = 1000
        u = self.updater()
        u.tick()
        self.assertEqual(u.status()["line"], up.STOPPED)
        u.tick()
        self.assertEqual(self.app_requests(), 1)
        self.server.drop_after = None
        self.now[0] += up.FETCH_SHORT
        u.tick()
        self.assertEqual(self.app_requests(), 2)
        self.assertIsNotNone(self.pending())
        self.assertNotIn("fetch_failed", self.state())

    def test_a_ready_copy_whose_program_went_is_fetched_again(self):
        u = self.updater()
        u.tick()
        self.assertIsNotNone(self.pending())
        (self.home / "update/new/fake_app.py").unlink()
        self.assertIsNone(u.status()["ready"])
        self.assertFalse(u.install_now()[0])
        u.tick()
        self.assertTrue((self.home / "update/new/fake_app.py").exists())
        self.assertEqual(u.status()["ready"], "0.7.1")

    def test_no_ready_line_if_a_game_starts_during_the_self_test(self):
        game = [False]

        class GameDuringSelfTest(FakeLaunch):
            def run(self, folder, args, **kw):
                game[0] = True
                return super().run(folder, args, **kw)
        u = self.updater(gate=lambda: game[0], launch=GameDuringSelfTest())
        u.tick()
        self.assertIsNotNone(self.pending())                   # the work is kept
        self.assertEqual(self.said, [])                         # but nothing is said while the game runs
        u.tick()
        self.assertEqual(self.said, [])
        game[0] = False
        u.tick()
        self.assertEqual(self.said, [up.READY_LINE.format(v="0.7.1")])

    def test_latest_from_a_local_fake_release_is_not_used_without_it(self):
        self.updater().tick()
        self.assertIsNotNone(self.pending())
        github = up.Updater(self.home, "0.7.0", frozen=True, launch=FakeLaunch(), gate=lambda: False, env={},
                            say=self.said.append)
        self.assertIsNone(github.latest())                      # read only: no check, no network
        status = github.status()
        self.assertEqual((status["latest"], status["ready"], status["state"]), (None, None, "idle"))


# -- second review: each test fails on the code before the fix (apart from the guards marked so) -------------------

class UpLaunch(RecordEnvLaunch):
    """A trial start that comes up and stays up: started.json at once, and poll() says it runs."""

    def __init__(self, home: Path, version: str):
        super().__init__()
        self.home, self.version = home, version

    def start(self, folder, args, *, env=None, console=None):
        super().start(folder, args, env=env, console=console)
        if env is not None and env.get(up.TRIAL_ENV) == "1":
            up._write_json(self.home / "update/started.json",
                           {"version": self.version, "pid": 1, "at": time.time() + 1})

        class Up:
            pid = 0

            def poll(self):
                return None
        return Up()


class SecondReview(TempHome):
    def start(self, argv=(), **kw):
        opts = {"frozen": True, "env": {}, "gate": lambda: False, "launch": RecordLaunch()}
        opts.update(kw)
        plan = up.at_start(list(argv), self.home, "0.7.0", **opts)
        up.release_held()
        return plan, opts["launch"]

    def apply_main(self, *flags, launch=None, lines=None, **kw):
        lines = [] if lines is None else lines
        launch = launch or RecordEnvLaunch()
        code = up.apply_main([up.APPLY_FLAG, *flags, "--home", str(self.home), "--", "--source", "sim"],
                             exe=self.home / "update/new/RaceEngineer.exe", launch=launch, say=lines.append,
                             swap_options={"gate": lambda: False, "poll": 0.05, "lock_delay": 0.01}, **kw)
        return code, launch, lines

    def cut_after_started(self):
        """The new version wrote started.json, then the apply program was closed before it finished."""
        def after_marker(phase, _j):
            if phase == "trial":
                up._write_json(self.home / "update/started.json",
                               {"version": "0.7.1", "pid": 1, "at": time.time() + 1})
                raise KeyboardInterrupt("console closed")
        with self.assertRaises(KeyboardInterrupt):
            self.swap(hook=after_marker).apply("update", [])

    def cut_at(self, name):
        def cut(phase, _j):
            if phase == name:
                raise Crash("power cut")
        with self.assertRaises(Crash):
            self.swap(hook=cut).apply("update", [])

    @property
    def journal(self) -> Path:
        return self.home / "update/journal.json"

    # 1: a swap finished by --recover opens the race engineer, as the start that handed over said
    def test_recover_finished_from_an_earlier_trial_starts_the_race_engineer(self):
        self.ready()
        self.cut_after_started()
        code, launch, lines = self.apply_main("--recover")
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines, [up.UPDATED.format(v="0.7.1")])
        self.assert_whole("0.7.1")
        self.assert_data_intact()
        self.assertEqual(launch.started, [(self.home, ["--source", "sim"])])
        env = launch.envs[0][2]
        self.assertNotIn(up.TRIAL_ENV, env)               # an ordinary start: the update is in
        self.assertNotIn(up.HELD_ENV, env)

    def test_the_updaters_copy_finishing_a_swap_starts_the_race_engineer(self):
        self.ready()
        self.cut_after_started()
        launch = RecordEnvLaunch()
        plan = up.at_start(["--source", "sim"], self.home / "update/new", "0.7.1", frozen=True, env={},
                           gate=lambda: False, launch=launch)
        up.release_held()
        self.assertEqual((plan.action, plan.code), ("exit", 0))
        self.assertEqual(launch.started, [(self.home, ["--source", "sim"])])
        self.assertNotIn(up.HELD_ENV, launch.envs[0][2])
        self.assert_whole("0.7.1")

    def test_no_second_start_while_the_trial_start_is_up(self):         # a guard
        self.ready()
        launch = UpLaunch(self.home, "0.7.1")
        code, launch, lines = self.apply_main(launch=launch)
        self.assertEqual(code, 0, lines)
        self.assertEqual(len(launch.started), 1)
        self.assertEqual(launch.envs[0][2].get(up.TRIAL_ENV), "1")
        self.assert_whole("0.7.1")

    # 2: no repair inside the race engineer that would move or remove its own (running) files
    def test_no_repair_here_that_would_remove_the_running_exe(self):
        self.ready()
        self.cut_at("maps")                                   # 0.7.1 is all in, its trial not started
        (self.home / "update/new/fake_app.py").unlink()       # and no copy to put it right from
        before = files_of(self.home)
        real = os.unlink

        def unlink(path, *a, **k):
            if Path(path) == self.home / "RaceEngineer.exe":
                raise PermissionError(5, "in use")            # it is the program that is running
            return real(path, *a, **k)
        with mock.patch.object(up.os, "unlink", unlink):
            plan, launch = self.start()
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertEqual(plan.lines, [up.REPAIR_BY_HAND])
        self.assertEqual(files_of(self.home), before)
        self.assertTrue(self.journal.exists())

    def test_a_repair_that_moves_nothing_is_still_done_here(self):    # a guard
        self.ready()
        self.cut_after_started()
        (self.home / "update/new/fake_app.py").unlink()
        plan, launch = self.start()
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertEqual(plan.lines, [up.UPDATED.format(v="0.7.1")])
        self.assert_whole("0.7.1")
        self.assertFalse(self.journal.exists())

    # 3: an unreadable journal, or a repair that is stuck, never leaves the driver with no race engineer
    def test_an_unreadable_journal_is_put_aside_at_start(self):
        self.ready()
        self.journal.write_bytes(b"\0" * 64)
        plan, launch = self.start()
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertEqual(plan.lines, [up.JOURNAL_SET_ASIDE])
        self.assertFalse(self.journal.exists())
        self.assertTrue((self.home / "update/journal.bad").exists())
        self.assert_whole("0.7.0")

    def test_recover_puts_an_unreadable_journal_aside_and_starts_the_race_engineer(self):
        self.ready()
        self.journal.write_text("{not json")
        code, launch, lines = self.apply_main("--recover")
        self.assertEqual(code, 1)
        self.assertEqual(lines, [up.JOURNAL_SET_ASIDE])
        self.assertTrue((self.home / "update/journal.bad").exists())
        self.assertEqual(launch.started, [(self.home, ["--source", "sim"])])
        env = launch.envs[0][2]
        self.assertEqual(env[up.HELD_ENV], up.JOURNAL_SET_ASIDE)
        plan, again = self.start(env=env)                    # that start runs, says why, no hand-over
        self.assertEqual((plan.action, again.started), ("run", []))
        self.assertEqual(plan.lines, [up.JOURNAL_SET_ASIDE])

    def test_a_stuck_repair_starts_the_race_engineer_held(self):
        self.ready()
        up._write_json(self.journal, {"kind": "update", "phase": "move_out", "kept": [], "out": [], "in": []})
        with mock.patch.object(up.Swap, "recover", side_effect=RuntimeError("disk gone")):
            code, launch, lines = self.apply_main("--recover")
        self.assertEqual(code, 1)
        self.assertEqual(launch.started, [(self.home, ["--source", "sim"])])
        held = launch.envs[0][2][up.HELD_ENV]
        self.assertIn("could not be put right", held)
        plan, again = self.start(env={up.HELD_ENV: held})    # no second hand-over to the repair
        self.assertEqual((plan.action, again.started), ("run", []))
        self.assertEqual(plan.lines, [held])
        self.assertTrue(self.journal.exists())

    def test_with_nothing_to_start_the_window_waits(self):
        self.ready()
        self.journal.write_bytes(b"\0")
        (self.home / "fake_app.py").unlink()                  # the program is missing too
        paused = []
        code, launch, lines = self.apply_main("--recover", pause=lambda: paused.append(1))
        self.assertEqual(code, 1)
        self.assertEqual(lines, [up.JOURNAL_BAD])
        self.assertEqual(launch.started, [])
        self.assertEqual(paused, [1])
        self.assertTrue(self.journal.exists())

    # 4: the clean-up after an update is disk work: never while a game runs
    def test_clean_up_waits_for_a_start_with_no_game(self):
        self.ready()
        self.assertEqual(self.swap().apply("update", [])["outcome"], "installed")
        plan, launch = self.start(gate=lambda: True)
        self.assertEqual((plan.action, launch.started), ("run", []))
        self.assertTrue((self.home / "update/new").exists())
        self.assertTrue(self.state().get("cleanup"))
        self.start(gate=lambda: False)
        self.assertFalse((self.home / "update/new").exists())
        self.assertNotIn("cleanup", self.state())

    # 6: a shipped map that will be copied in is checked again first
    def test_a_damaged_map_is_not_copied_in(self):
        self.ready()
        (self.home / "update/new/tracks/new-track.json").write_bytes(b'{"damaged": 1}')
        result = self.swap().apply("update", [])
        self.assertEqual(result["outcome"], "refused")
        self.assertIn("new-track.json", result["message"])
        self.assert_whole("0.7.0")
        self.assert_data_intact()
        self.assertFalse((self.home / "tracks/new-track.json").exists())
        self.assertFalse((self.home / "update/pending.json").exists())

    def test_a_map_that_is_not_copied_is_not_checked(self):          # a guard
        self.ready()
        (self.home / "update/new/tracks/shipped-track.json").write_bytes(b'{"other": 1}')
        self.assertEqual(self.swap().apply("update", [])["outcome"], "installed")
        self.assert_data_intact()                             # the driver's own map stays

    # the Updates panel
    def updater(self):
        return up.Updater(self.home, "0.7.0", frozen=True, launch=FakeLaunch(), gate=lambda: False, env={})

    def test_no_whats_new_for_a_version_that_failed(self):
        up._write_json(self.home / "update/state.json",
                       {"notes": {"0.7.1": ["Pit calls come sooner."], "0.7.2": ["Easier to read."]},
                        "failed": {"0.7.1": "it stopped at start"}})
        self.assertEqual([n["version"] for n in self.updater().status()["notes"]], ["0.7.2"])

    def test_no_updates_are_on_card_when_settings_say_tell_or_off(self):
        u = self.updater()
        self.assertTrue(u.show_card())
        for mode in ("off", "tell"):
            (self.home / "settings.json").write_text(json.dumps({"update": {"mode": mode}}))
            self.assertFalse(u.show_card(), mode)
            self.assertFalse(u.status()["card"], mode)
        (self.home / "settings.json").write_text(json.dumps({"update": {"mode": "auto"}}))
        self.assertTrue(u.show_card())

    # -- third review: each test fails on the code before the fix (apart from the guards marked so) ---------------

    def copy_start(self, gate):
        """update\\new\\RaceEngineer.exe started by hand, with a journal in the main folder."""
        launch = RecordEnvLaunch()
        plan = up.at_start(["--source", "sim"], self.home / "update/new", "0.7.1", frozen=True, env={},
                           gate=gate, launch=launch)
        up.release_held()
        return plan, launch

    # 1: the updater's own copy started by hand never puts a swap right while a game runs
    def test_the_updaters_copy_waits_while_a_game_runs(self):
        self.ready()
        self.cut_at("maps")                                   # 0.7.1 all in: the folder holds a whole version
        before = files_of(self.home)
        with mock.patch.object(up.Swap, "recover", side_effect=AssertionError("no repair with a game")):
            plan, launch = self.copy_start(gate=lambda: True)
        self.assertEqual((plan.action, plan.code, plan.lines), ("exit", 1, [up.FIX_LATER]))
        self.assertEqual(launch.started, [])
        self.assertEqual(files_of(self.home), before)
        self.assertTrue(self.journal.exists())
        plan, launch = self.copy_start(gate=lambda: False)    # with no game it is put right, as before
        self.assertEqual((plan.action, plan.code), ("exit", 0))
        self.assertFalse(self.journal.exists())
        self.assertEqual(launch.started, [(self.home, ["--source", "sim"])])

    def test_the_updaters_copy_still_repairs_with_the_program_missing(self):     # a guard
        self.ready()
        up._write_json(self.journal, {"kind": "update", "phase": "move_out", "kept": [], "out": [], "in": []})
        (self.home / "fake_app.py").unlink()                  # moved out: no whole version here
        with mock.patch.object(up.Swap, "recover", return_value={"outcome": "undone", "message": "put back"}) as rec:
            plan, _launch = self.copy_start(gate=lambda: True)
        self.assertEqual(rec.call_count, 1)
        self.assertNotIn(up.FIX_LATER, plan.lines)

    # 2: --recover that finds nothing left to put right starts the race engineer as normal, not held
    def test_recover_with_no_journal_is_an_ordinary_start(self):
        self.ready()
        code, launch, lines = self.apply_main("--recover")
        self.assertEqual((code, lines), (0, []))
        self.assertEqual(launch.started, [(self.home, ["--source", "sim"])])
        self.assertNotIn(up.HELD_ENV, launch.envs[0][2])
        self.assertNotIn(up.TRIAL_ENV, launch.envs[0][2])


if __name__ == "__main__":
    unittest.main()
