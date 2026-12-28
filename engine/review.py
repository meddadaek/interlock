"""Step 2b -- decisions about every "contraindicated" sentence.

A wrong "contraindicated" is the worst error this system can make: it blocks a
drug for no reason. Severity rules read words, not meaning, so a sentence can
name two drugs and forbid a third. Each such sentence is therefore read once
and the decision stored in reviews.json:

    confirmed    the label forbids this pair                    -> may block
    conditional  forbidden only for some patients               -> held as major
    rejected     the sentence is not about this pair together   -> dropped

A decision is tied to the exact quote by hash. If the FDA label changes, the
hash no longer matches and the claim is held, never blocked, until re-read.

These decisions were made by reading the label text during development. They
have NOT been checked by a pharmacist or physician.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

REVIEWS = Path(__file__).parent / "reviews.json"


def key(a: str, b: str, quote: str) -> str:
    pair = "+".join(sorted((a, b)))
    return hashlib.sha256(f"{pair}|{quote}".encode("utf-8")).hexdigest()[:16]


def load() -> dict[str, dict]:
    if not REVIEWS.exists():
        return {}
    return {r["key"]: r for r in json.loads(REVIEWS.read_text(encoding="utf-8"))}


def apply(claims: list[dict], reviews: dict[str, dict]) -> list[dict]:
    """Attach decisions. Rejected claims go, so a weaker true claim can surface."""
    out = []
    for c in claims:
        c = dict(c, reviewed=False)
        if c["severity"] == "contraindicated":
            r = reviews.get(key(c["subject"], c["partner"], c["quote"]))
            if r and r["decision"] == "rejected":
                continue
            if r and r["decision"] == "conditional":
                c.update(severity="major", reviewed=True, condition=r["note"])
            elif r:
                c["reviewed"] = True
            elif c.get("via_class"):
                # The sentence forbids something, but we only know that it also
                # mentions this drug's class. Hold it without that severity.
                c["severity"] = "ungraded"
        out.append(c)
    return out
