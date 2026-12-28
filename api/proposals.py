"""POST /v1/proposals when hosted. Locally, engine/server.py does the same."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _shared import KB, MAX_BODY, JsonHandler, check


class handler(JsonHandler):
    def do_GET(self):
        self.answer(405, {"error": "use POST"})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
        except ValueError:
            size = 0
        if size > MAX_BODY:
            return self.answer(413, {"error": "too large"})
        try:
            self.answer(200, check.check(json.loads(self.rfile.read(size)), KB))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.answer(400, {"error": "the body is not valid JSON"})
        except check.BadRequest as e:
            self.answer(400, {"error": str(e)})
