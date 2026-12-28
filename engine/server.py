"""Local gateway: POST /v1/proposals, plus the pages in web/.

    python engine/server.py          # http://localhost:5310

Binds to this computer only. There is no authentication, so do not expose it.
Proposals are checked in memory and never stored.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import check

WEB = Path(__file__).resolve().parent.parent / "web"
MAX_BODY = 64 * 1024
KB = check.load()


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WEB), **k)

    def log_message(self, *a):
        pass                    # a proposal can describe a patient; log nothing

    def answer(self, status: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        if path == "/v1/drugs":
            return self.answer(200, {"drugs": sorted(KB["drugs"])})
        if any(p.startswith(".") for p in path.split("/")):
            return self.send_error(404)
        super().do_GET()

    def list_directory(self, path):
        self.send_error(404)

    def do_POST(self):
        if self.path != "/v1/proposals":
            return self.answer(404, {"error": "not found"})
        try:
            size = int(self.headers.get("Content-Length", 0))
        except ValueError:
            size = 0
        if size > MAX_BODY:
            self.rfile.read(min(size, 1024 * 1024))
            self.close_connection = True
            return self.answer(413, {"error": "too large"})
        try:
            self.answer(200, check.check(json.loads(self.rfile.read(size)), KB))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.answer(400, {"error": "the body is not valid JSON"})
        except check.BadRequest as e:
            self.answer(400, {"error": str(e)})


def make_server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5310
    print(f"Interlock on http://localhost:{port}")
    make_server(port).serve_forever()
