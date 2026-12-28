"""Step 1 -- label ingestion.

For each generic drug in drug_list.txt:
  * resolve the name to an RxCUI via RxNav (NLM), and
  * pull its FDA label from openFDA, keeping only the sections the
    check engine reads: drug_interactions, contraindications, warnings,
    warnings_and_cautions, boxed_warning.

Both APIs are free and keyless, which is deliberate -- see docs/ARCHITECTURE.md.
Results are cached per drug under data/labels/, so re-running is cheap and an
interrupted run resumes where it stopped.

    python engine/ingest.py            # ingest everything not yet cached
    python engine/ingest.py --refresh  # ignore the cache
    python engine/ingest.py --limit 20 # first 20 only, for a smoke test
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = Path(__file__).parent / "drug_list.txt"
OUT = ROOT / "data" / "labels"

RXNAV = "https://rxnav.nlm.nih.gov/REST"
OPENFDA = "https://api.fda.gov/drug/label.json"

SECTIONS = [
    "boxed_warning",
    "contraindications",
    "drug_interactions",
    "warnings_and_cautions",
    "warnings",
]

# openFDA's keyless tier allows 240 requests/minute. Stay well under it --
# this is a public good funded by nobody, and the run is not time-critical.
PAUSE = 0.35
MAX_RETRIES = 3
BACKOFF = 4.0   # seconds, multiplied by attempt number

USER_AGENT = "interlock-ingest/0.1 (+https://github.com/meddadaek/interlock)"


def get_json(url: str, timeout: int = 30, attempt: int = 1) -> dict | None:
    """Three outcomes to tell apart, and getting this wrong costs a whole run.

      404  -> genuinely no match. openFDA signals "no results" this way, so
              treating it as an error dies on the first obscure drug.
      429/5xx -> transient. The server is rate-limiting or having a bad
              moment; back off and retry. An unhandled 500 killed a 228-drug
              run at drug 219, which is exactly why this branch exists.
      other -> a real failure. Return None so the caller records "no label"
              and the run continues rather than losing everything.
    """
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        if (e.code == 429 or e.code >= 500) and attempt <= MAX_RETRIES:
            time.sleep(BACKOFF * attempt)          # linear backoff
            return get_json(url, timeout, attempt + 1)
        return None

    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        if attempt <= MAX_RETRIES:
            time.sleep(BACKOFF * attempt)
            return get_json(url, timeout, attempt + 1)
        return None


def load_drugs(limit: int | None) -> list[str]:
    names = []
    for line in LIST.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line and line not in names:
            names.append(line)
    return names[:limit] if limit else names


def resolve_rxcui(name: str) -> str | None:
    """Exact match first; fall back to RxNav's approximate matcher."""
    q = urllib.parse.quote(name)

    data = get_json(f"{RXNAV}/rxcui.json?name={q}&search=1")
    ids = (data or {}).get("idGroup", {}).get("rxnormId") or []
    if ids:
        return ids[0]

    data = get_json(f"{RXNAV}/approximateTerm.json?term={q}&maxEntries=1")
    cands = (data or {}).get("approximateGroup", {}).get("candidate") or []
    return cands[0].get("rxcui") if cands else None


def pick_label(name: str, results: list[dict]) -> dict | None:
    """Prefer a label for this drug alone.

    A search for "lisinopril" also returns lisinopril + hydrochlorothiazide.
    Taking the first hit filed one drug's contraindications under the other.
    """
    if not results:
        return None
    if " and " in name:
        return results[0]
    for r in results:
        if len(r.get("openfda", {}).get("substance_name") or []) == 1:
            return r
    return results[0]


def fetch_label(name: str) -> dict | None:
    """Exact single-drug name first, then any label that mentions the drug.

    Within each search, prefer a label whose interactions section exists.
    """
    q = urllib.parse.quote(f'openfda.generic_name:"{name}"')
    exact = urllib.parse.quote(f'openfda.generic_name.exact:"{name.upper()}"')

    fallback = None
    for search in (f"{exact}+AND+_exists_:drug_interactions",
                   f"{q}+AND+_exists_:drug_interactions", exact, q):
        data = get_json(f"{OPENFDA}?search={search}&limit=25")
        label = pick_label(name, (data or {}).get("results") or [])
        if label:
            single = len(label.get("openfda", {}).get("substance_name") or []) == 1
            if single or " and " in name:
                return label
            fallback = fallback or label
        time.sleep(PAUSE)
    return fallback


def clean(text: str) -> str:
    """Labels arrive with SPL numbering and runaway whitespace baked in."""
    text = text.replace("’", "'").replace("±", "+/-")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def extract(name: str, rxcui: str | None, label: dict) -> dict:
    openfda = label.get("openfda", {})
    spl = (openfda.get("spl_set_id") or [None])[0]

    sections = {}
    for key in SECTIONS:
        val = label.get(key)
        if val:
            body = clean(" ".join(val) if isinstance(val, list) else str(val))
            if body:
                sections[key] = body

    return {
        "query_name": name,
        "rxcui": rxcui,
        "spl_set_id": spl,
        "brand_names": (openfda.get("brand_name") or [])[:5],
        "generic_names": (openfda.get("generic_name") or [])[:5],
        "url": (f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={spl}"
                if spl else None),
        "sections": sections,
        "section_chars": {k: len(v) for k, v in sections.items()},
    }


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="ignore cached files")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    drugs = load_drugs(args.limit)
    print(f"{len(drugs)} drugs to ingest -> {OUT}\n")

    stats = {"cached": 0, "ok": 0, "no_label": 0, "no_rxcui": 0,
             "no_interactions": 0, "errors": 0}

    for i, name in enumerate(drugs, 1):
        path = OUT / f"{slug(name)}.json"

        if path.exists() and not args.refresh:
            stats["cached"] += 1
            continue

        try:
            rxcui = resolve_rxcui(name)
            time.sleep(PAUSE)
            label = fetch_label(name)
        except Exception as e:                       # noqa: BLE001
            # Belt and braces. get_json already swallows the expected
            # failures; this guarantees an unexpected one costs one drug,
            # not the 200 that would have followed it.
            stats["errors"] += 1
            print(f"[{i:3}/{len(drugs)}] {name:42} ERROR {type(e).__name__}: {e}")
            continue

        if not label:
            stats["no_label"] += 1
            print(f"[{i:3}/{len(drugs)}] {name:42} NO LABEL")
            time.sleep(PAUSE)
            continue

        rec = extract(name, rxcui, label)
        path.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")

        if not rxcui:
            stats["no_rxcui"] += 1
        if "drug_interactions" not in rec["sections"]:
            stats["no_interactions"] += 1

        stats["ok"] += 1
        got = ",".join(k[:4] for k in rec["sections"])
        print(f"[{i:3}/{len(drugs)}] {name:42} rxcui={rxcui or '-':>8}  {got}")
        time.sleep(PAUSE)

    print("\n" + "-" * 60)
    for k, v in stats.items():
        print(f"  {k:16} {v}")
    print(f"  {'files on disk':16} {len(list(OUT.glob('*.json')))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
