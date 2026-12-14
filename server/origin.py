#!/usr/bin/env python3
"""Local origin. Media bytes are paced by the recorded throughput trace."""

from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
MEDIA = ROOT / "public" / "media"
RUNS = ROOT / "runs"
HOST = "127.0.0.1"
PORT = 8765

RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
CHUNK_NAME = re.compile(r"chunk-(.+)-(\d+)\.m4s$")
INIT_NAME = re.compile(r"init-(.+)\.m4s$")

TRACE = json.loads((WEB / "trace.json").read_text())
SHAPERS: dict[str, "Shaper"] = {}
SHAPERS_LOCK = threading.Lock()


def trace_kbps(session_s: float) -> float:
    for row in TRACE["segments"]:
        if session_s < row["until"]:
            return float(row["kbps"])
    return float(TRACE["segments"][-1]["kbps"])


class Shaper:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.t0: float | None = None
        self.next_free = 0.0

    def session_time(self) -> float:
        if self.t0 is None:
            return 0.0
        return time.perf_counter() - self.t0

    def pace(self, handler: BaseHTTPRequestHandler, payload: bytes) -> int:
        view = memoryview(payload)
        offset = 0
        step = 8 * 1024
        while offset < len(view):
            piece = view[offset : offset + step]
            size = len(piece)
            with self.lock:
                now = time.perf_counter()
                if self.t0 is None:
                    self.t0 = now
                    self.next_free = now
                kbps = trace_kbps(now - self.t0)
                bps = max(kbps * 1000.0, 80_000.0)
                start = max(now, self.next_free)
                self.next_free = start + (size * 8) / bps
            wait = start - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            try:
                handler.wfile.write(piece)
            except OSError:
                return offset
            offset += size
        return len(payload)


def shaper_for(run_id: str) -> Shaper:
    with SHAPERS_LOCK:
        shaper = SHAPERS.get(run_id)
        if shaper is None:
            shaper = Shaper()
            SHAPERS[run_id] = shaper
        return shaper


def append_byte_log(run_id: str, record: dict) -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    path = RUNS / f"{run_id}-bytes.jsonl"
    with path.open("a") as handle:
        handle.write(json.dumps(record) + "\n")


def byte_log(run_id: str) -> list[dict]:
    path = RUNS / f"{run_id}-bytes.jsonl"
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def content_type(path: Path) -> str:
    return {
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".json": "application/json",
        ".mpd": "application/dash+xml",
        ".m4s": "video/iso.segment",
        ".mp4": "video/mp4",
        ".txt": "text/plain; charset=utf-8",
    }.get(path.suffix, "application/octet-stream")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def handle_error(self, request, client_address) -> None:
        import sys
        import traceback
        if isinstance(sys.exception(), ConnectionResetError):
            return
        print(f"handler error {getattr(self, 'path', '')}", flush=True)
        traceback.print_exc()

    def _send(self, code: int, body: bytes, mime: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/runs":
            print(f"404 POST {parsed.path}", flush=True)
            self._send(404, b"not found", "text/plain")
            return
        try:
            payload = self._read_json()
        except json.JSONDecodeError:
            self._send(400, b"bad json", "text/plain")
            return
        run_id = str(payload.get("runId", ""))
        if not RUN_ID.match(run_id):
            self._send(400, b"bad run id", "text/plain")
            return
        RUNS.mkdir(parents=True, exist_ok=True)
        (RUNS / f"{run_id}-player.json").write_text(json.dumps(payload, indent=2))
        self._send(204, b"", "text/plain")

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/api/health":
            self._send(200, b'{"ok":true}', "application/json")
            return

        bytes_match = re.fullmatch(r"/api/runs/([A-Za-z0-9_-]+)/bytes", path)
        if bytes_match:
            run_id = bytes_match.group(1)
            rows = byte_log(run_id)
            body = json.dumps({"bytes": sum(row["bytes"] for row in rows), "requests": rows}).encode()
            self._send(200, body, "application/json")
            return

        if path in ("/", "/index.html"):
            self._send(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
            return

        if path == "/runs/summary.json":
            summary = RUNS / "summary.json"
            if not summary.exists():
                self._send(404, b"{}", "application/json")
                return
            self._send(200, summary.read_bytes(), "application/json")
            return

        media = re.fullmatch(r"/s/([A-Za-z0-9_-]+)/media/(.+)", path)
        if media:
            run_id, name = media.group(1), media.group(2)
            file_path = (MEDIA / name).resolve()
            if not str(file_path).startswith(str(MEDIA.resolve())) or not file_path.is_file():
                print(f"404 media {name}", flush=True)
                self._send(404, b"missing media", "text/plain")
                return
            payload = file_path.read_bytes()
            paced = file_path.suffix == ".m4s"
            self.send_response(200)
            self.send_header("Content-Type", content_type(file_path))
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            written = shaper_for(run_id).pace(self, payload) if paced else len(payload)
            if not paced:
                try:
                    self.wfile.write(payload)
                except OSError:
                    written = 0
            kind = "media"
            rep = None
            number = None
            chunk = CHUNK_NAME.search(name)
            init = INIT_NAME.search(name)
            if chunk:
                rep, number = chunk.group(1), int(chunk.group(2))
            elif init:
                kind, rep = "init", init.group(1)
            elif name.endswith(".mpd"):
                kind = "mpd"
            if paced or kind == "mpd":
                append_byte_log(
                    run_id,
                    {
                        "t": round(shaper_for(run_id).session_time(), 3),
                        "file": name,
                        "bytes": written,
                        "kind": kind,
                        "rep": rep,
                        "number": number,
                    },
                )
            return

        static = (WEB / path.lstrip("/")).resolve()
        if str(static).startswith(str(WEB.resolve())) and static.is_file():
            self._send(200, static.read_bytes(), content_type(static))
            return

        print(f"404 {path}", flush=True)
        self._send(404, b"not found", "text/plain")


def main() -> None:
    if not (WEB / "trace.json").exists() or not (MEDIA / "stream.mpd").exists():
        raise SystemExit("Run python3 scripts/prepare.py before starting the origin.")
    RUNS.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"origin http://{HOST}:{PORT}/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
