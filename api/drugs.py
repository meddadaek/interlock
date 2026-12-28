"""GET /v1/drugs when hosted."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _shared import KB, JsonHandler


class handler(JsonHandler):
    def do_GET(self):
        self.answer(200, {"drugs": sorted(KB["drugs"])}, "public, max-age=3600")
