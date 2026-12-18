"""A fake GitHub release on this PC, for trying the updater without publishing anything.

    python tools\\fake_release.py dist\\update-test                 serve the folder on http://127.0.0.1:8799
    python tools\\fake_release.py dist\\update-test --drop-at 3000000 --drop-once
                                                                  cut each zip off part way (once)
    python tools\\fake_release.py dist\\update-test --bad-hash      every zip arrives with one byte changed
    python tools\\fake_release.py dist\\update-test --slow 200      at about 200 KB a second
    python tools\\fake_release.py dist\\update-test --off           answers nothing (as if offline)

Then start the race engineer to be updated with the override pointing here:

    set RACE_ENGINEER_UPDATE_URL=http://127.0.0.1:8799/latest.json
    RaceEngineer.exe

The updater takes the override only for 127.0.0.1, ::1 or localhost, and then fetches the zips from
beside that latest.json. Make the folder with build.ps1 -Version 0.7.0-test2 -UpdateTestRoot
dist\\update-test. Only plain file names in the folder are served, with HTTP Range requests (so a
download carries on where it stopped). It listens on 127.0.0.1 only. Ctrl+C stops it.
Standard library only.
"""
from __future__ import annotations

import argparse
import http.server
import re
import sys
import threading
import time
from pathlib import Path

PORT = 8799
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-]{0,120}")


class Settings:
    """What the server does wrong, on purpose. Changed while it runs by the tests."""

    def __init__(self, drop_at: int | None = None, drop_once: bool = False, bad_hash: bool = False,
                 slow_kbps: float | None = None, off: bool = False, quiet: bool = False):
        self.drop_at, self.drop_once, self.bad_hash = drop_at, drop_once, bad_hash
        self.slow_kbps, self.off, self.quiet = slow_kbps, off, quiet
        self.dropped: set[str] = set()
        self.requests: list[tuple[str, str | None]] = []     # (path, Range header)


def make_handler(folder: Path, settings: Settings):
    folder = Path(folder).resolve()

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            if not settings.quiet:
                print("  " + fmt % args, file=sys.stderr)

        def do_GET(self):
            name = self.path.split("?", 1)[0].lstrip("/")
            settings.requests.append((name, self.headers.get("Range")))
            if settings.off:
                self.close_connection = True          # as if nothing answered
                return
            path = folder / name
            if not _NAME.fullmatch(name) or not path.is_file() or path.resolve().parent != folder:
                body = b"not found"
                self.send_response(404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            data = path.read_bytes()
            if settings.bad_hash and name.endswith(".zip") and data:
                data = bytes([data[0] ^ 0xFF]) + data[1:]
            start, end, status = 0, len(data) - 1, 200
            rng = re.fullmatch(r"bytes=([0-9]+)-([0-9]*)", (self.headers.get("Range") or "").strip())
            if rng and data:
                start = int(rng[1])
                end = min(int(rng[2]), len(data) - 1) if rng[2] else len(data) - 1
                if start >= len(data):
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(data)}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
            part = data[start:end + 1]
            self.send_response(status)
            self.send_header("Content-Type", "application/json" if name.endswith(".json") else "application/octet-stream")
            self.send_header("Content-Length", str(len(part)))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            drop = None
            if settings.drop_at is not None and name.endswith(".zip") and \
                    not (settings.drop_once and name in settings.dropped):
                drop = max(0, settings.drop_at - start)
            sent = 0
            began = time.monotonic()
            step = 64 * 1024
            try:
                while sent < len(part):
                    n = min(step, len(part) - sent)
                    if drop is not None and sent + n > drop:
                        self.wfile.write(part[sent:drop])
                        settings.dropped.add(name)
                        self.close_connection = True
                        return                        # cut off part way
                    self.wfile.write(part[sent:sent + n])
                    sent += n
                    if settings.slow_kbps:
                        wait = sent / (settings.slow_kbps * 1024) - (time.monotonic() - began)
                        if wait > 0:
                            time.sleep(wait)
            except (ConnectionError, OSError):
                pass

    return Handler


class FakeRelease:
    """The server, for scripts and tests: FakeRelease(folder, port).start() ... .stop()."""

    def __init__(self, folder, port: int = PORT, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), make_handler(Path(folder), self.settings))
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/latest.json"
        self._thread: threading.Thread | None = None

    def start(self) -> "FakeRelease":
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="the folder build.ps1 -UpdateTestRoot made (latest.json and the zips)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--drop-at", type=int, default=None, metavar="BYTES", help="cut each zip off after this many bytes")
    ap.add_argument("--drop-once", action="store_true", help="cut each zip off only the first time")
    ap.add_argument("--bad-hash", action="store_true", help="change one byte of every zip")
    ap.add_argument("--slow", type=float, default=None, metavar="KB_PER_S", help="send at about this speed")
    ap.add_argument("--off", action="store_true", help="answer nothing")
    args = ap.parse_args(argv)
    folder = Path(args.folder)
    if not (folder / "latest.json").is_file():
        print(f"No latest.json in {folder}: make it with build.ps1 -UpdateTestRoot {folder}")
        return 2
    server = FakeRelease(folder, args.port, Settings(args.drop_at, args.drop_once, args.bad_hash, args.slow, args.off))
    print(f"Fake release: {server.url}  (Ctrl+C stops it)")
    print(f"Start the race engineer with RACE_ENGINEER_UPDATE_URL={server.url}")
    try:
        server.httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
