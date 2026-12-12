"""Local GPU finder service: keeps d1-2B loaded on the GB10's GPU and answers on 127.0.0.1 only.

Why: Perplexity's sandbox does not expose the GPU, so a run started from the chat would load d1 on the CPU
(minutes instead of seconds). Start this once from a Terminal (or as a user service); every run, from the chat,
the UI or a Terminal, then sends its sampled frames here and gets the boxes back. Nothing leaves the machine.

    clearance-blur finder [--port 8777]          # leave it running
    bash scripts/finder_service.sh install       # or: start it at login as a systemd user service
"""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import threading
import time
import http.client
import socket
import socketserver
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("CLEARANCE_BLUR_FINDER_PORT", 8777))
# Same service on a socket file inside the tool folder, in case a sandbox blocks 127.0.0.1 but sees the folder.
SOCK = Path(__file__).resolve().parents[1] / ".hf" / "finder.sock"


class _UnixConn(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path_ = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.path_))


def _call(via, method: str, path: str, body: bytes | None = None, timeout: float = 600) -> dict:
    conn = _UnixConn(via, timeout) if isinstance(via, Path) else http.client.HTTPConnection(HOST, via, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers={"Content-Type": "application/json"} if body else {})
        return json.loads(conn.getresponse().read())
    finally:
        conn.close()


def _jpeg(im) -> str:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=92)
    return base64.b64encode(buf.getvalue()).decode()


def alive(port: int | None = None, timeout: float = 0.5, sock: Path | None = None) -> dict | None:
    """Health of the running service (tries 127.0.0.1, then the socket file), with 'via' set; None if not running."""
    for via in (port or PORT, sock or SOCK):
        if isinstance(via, Path) and not via.exists():
            continue
        try:
            info = _call(via, "GET", "/health", timeout=timeout)
            if info.get("ok"):
                return {**info, "via": str(via) if isinstance(via, Path) else via}
        except Exception:  # noqa: BLE001
            pass
    return None


class Remote:
    """Client used by the CLI when the finder service is running."""

    name = "d1"

    def __init__(self, info: dict):
        v = info["via"]
        self.via = int(v) if str(v).isdigit() else Path(v)
        self.detail = info["detail"] + " via local finder service (" + (f"127.0.0.1:{v}" if isinstance(self.via, int) else "socket") + ")"
        self.source = info.get("source", "")
        self.load_s = 0.0
        self.input_tokens = 0
        self.saturated = 0
        self.tiled = 0

    def ask(self, images, questions) -> list[dict]:
        out = []
        for i in range(0, len(images), 16):
            body = json.dumps({"questions": questions, "images": [_jpeg(im) for im in images[i:i + 16]]}).encode()
            res = _call(self.via, "POST", "/ask", body)
            if "error" in res:
                raise RuntimeError(f"finder service: {res['error']}")
            out += res["answers"]
            self.input_tokens += res.get("input_tokens", 0)
            self.saturated += res.get("saturated", 0)
            self.tiled += res.get("tiled", 0)
        return out


def serve(port: int | None = None, finder=None, ready=None, sock: Path | None = None) -> None:
    from PIL import Image

    port = port or PORT
    if finder is None:
        from .detect import D1

        finder = D1()
    lock = threading.Lock()  # one GPU job at a time
    info = {"ok": True, "detail": finder.detail, "source": getattr(finder, "source", ""),
            "load_s": getattr(finder, "load_s", 0.0),
            "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    print(json.dumps({"finder": "ready", "port": port, **info}), flush=True)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _local(self) -> bool:
            if (self.headers.get("Host") or "").split(":")[0] not in ("127.0.0.1", "localhost"):
                self._json({"error": "local only"}, 403)
                return False
            return True

        def do_GET(self):  # noqa: N802
            if self._local() and self.path == "/health":
                self._json(info)

        def do_POST(self):  # noqa: N802
            if not self._local() or self.path != "/ask":
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                images = [Image.open(io.BytesIO(base64.b64decode(s))).convert("RGB") for s in body["images"]]
                with lock:
                    before = {k: getattr(finder, k, 0) for k in ("input_tokens", "saturated", "tiled")}
                    answers = finder.ask(images, body["questions"])
                    self._json({"answers": answers,
                                **{k: getattr(finder, k, 0) - v for k, v in before.items()}})
            except Exception as e:  # noqa: BLE001
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    class UnixHTTP(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    class HU(H):  # unix peers have no (host, port) address
        def address_string(self):
            return "local"

    sock = sock or SOCK
    sock.parent.mkdir(parents=True, exist_ok=True)
    sock.unlink(missing_ok=True)
    usrv = UnixHTTP(str(sock), HU)
    os.chmod(sock, 0o600)  # this user only
    threading.Thread(target=usrv.serve_forever, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, port), H)
    if ready is not None:
        ready(srv)
    try:
        srv.serve_forever()
    finally:
        usrv.shutdown()
        sock.unlink(missing_ok=True)


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="clearance-blur finder")
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args(argv)
    if alive(a.port):
        print(json.dumps({"finder": "already running", "port": a.port, **alive(a.port)}))
        return 0
    serve(a.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
