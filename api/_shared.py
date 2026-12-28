"""Shared by the two hosted functions. The verdict comes from engine/check.py."""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engine"))
import check  # noqa: E402

KB = check.load()
MAX_BODY = 64 * 1024


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass                    # a proposal can describe a patient; log nothing

    def answer(self, status: int, body: dict, cache: str = "no-store") -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)
