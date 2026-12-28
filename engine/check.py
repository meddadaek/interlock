"""Step 3 -- the check engine.

Takes one action proposed by an AI agent and answers allow, review or block.
No model is involved: the answer is a lookup in FDA label sentences plus the
rules below, so the same input always gives the same answer.

    block   the label forbids the pair and that sentence has been read (review.py),
            or the patient is allergic to the drug
    review  the label describes an interaction, or the engine does not know something
    allow   every drug is known, and the labels name no interaction or say it has
            no meaningful effect

Not knowing is never a pass: an unknown drug or allergy is held for a person.

    python engine/check.py clarithromycin --taking simvastatin,metformin
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

KNOWLEDGE = Path(__file__).resolve().parent.parent / "data" / "knowledge.json"
RANK = {"contraindicated": 4, "major": 3, "moderate": 2, "ungraded": 1, "minor": 0}
SECTIONS = {"drug_interactions": "Drug Interactions", "contraindications": "Contraindications",
            "boxed_warning": "Boxed Warning"}
NOT_CHECKED = ["dose", "kidney and liver function", "age", "pregnancy", "conditions",
               "allergies across drug classes other than penicillins"]
PENICILLINS = {"amoxicillin", "amoxicillin and clavulanate potassium", "penicillin v potassium"}
PENICILLIN_WORDS = {"penicillin", "penicillins"}
MAX_ITEMS = 60


class BadRequest(ValueError):
    """The proposal does not match contracts/README.md."""


def load(path: Path = KNOWLEDGE) -> dict:
    kb = json.loads(path.read_text(encoding="utf-8"))
    return kb


def _names(kb: dict) -> dict[str, str]:
    names = {}
    for drug, rec in kb["drugs"].items():
        for alias in rec["aliases"]:
            names.setdefault(alias, drug)
    names.update({d: d for d in kb["drugs"]})
    return names


def _name(item, field: str) -> str:
    value = item.get(field) if isinstance(item, dict) else None
    if not isinstance(value, str) or not value.strip() or len(value) > 120:
        raise BadRequest(f"'{field}' must be a short text")
    return " ".join(value.lower().split())


def _list(ctx: dict, field: str) -> list:
    value = ctx.get(field) or []
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise BadRequest(f"'{field}' must be a list of at most {MAX_ITEMS}")
    return value


def _finding(c: dict) -> dict:
    f = {
        "id": "fnd_" + hashlib.sha256(c["quote"].encode()).hexdigest()[:8],
        "type": c["type"], "severity": c["severity"],
        "subjects": [c["subject"], c["partner"]],
        "mechanism": c["mechanism"], "reviewed": c["reviewed"],
        "evidence": [{
            "source": f"FDA label: {c['subject'].upper()}, {SECTIONS[c['section']]}",
            "spl_set_id": c["spl_set_id"], "quote": c["quote"], "url": c["url"]}],
    }
    if c.get("via_class"):
        f["matched_by_class"] = f"{c['partner']} is covered by \"{c['via_class']}\" in the label"
    if c.get("condition"):
        f["condition"] = c["condition"]
    return f


def check(proposal: dict, kb: dict) -> dict:
    if not isinstance(proposal, dict):
        raise BadRequest("the proposal must be an object")
    action = proposal.get("proposed_action")
    ctx = proposal.get("patient_context") or {}
    if not isinstance(action, dict) or not isinstance(ctx, dict):
        raise BadRequest("'proposed_action' is required")

    names = _names(kb)
    asked = _name(action.get("drug"), "name")
    drug = names.get(asked)
    meds = [_name(m, "name") for m in _list(ctx, "current_medications")]
    allergies = [_name(a, "substance") for a in _list(ctx, "allergies")]

    holds, findings, block = [], [], False

    def hold(code: str, text: str) -> None:
        holds.append({"code": code, "text": text})

    if action.get("type") != "prescribe":
        hold("unsupported_action", "Only new prescriptions are checked.")
    if not drug:
        hold("unknown_drug", f"'{asked}' is not in the evidence base.")
    elif drug in kb["no_claims_from"]:
        hold("no_label", f"No single-drug FDA label was found for {drug}.")

    for med in meds:
        known = names.get(med)
        if not known:
            hold("unknown_drug", f"'{med}' is not in the evidence base.")
        elif known == drug:
            hold("duplicate", f"The patient already takes {drug}.")

    current = {names[m] for m in meds if m in names}
    for c in kb["claims"]:
        pair = {c["subject"], c["partner"]}
        if drug in pair and (pair - {drug}) & current:
            findings.append(c)

    for a in allergies:
        family = a in PENICILLIN_WORDS or names.get(a) in PENICILLINS
        if (drug and names.get(a) == drug) or a == asked or (family and drug in PENICILLINS):
            block = True
            hold("allergy", f"The patient is allergic to {a}.")
        elif a not in names and a not in PENICILLIN_WORDS:
            hold("allergy_not_matched", f"The allergy '{a}' could not be checked.")

    findings.sort(key=lambda c: -RANK[c["severity"]])
    shown = [c for c in findings if RANK[c["severity"]] > 0]
    block = block or any(c["severity"] == "contraindicated" and c["reviewed"] for c in shown)

    raw = json.dumps(proposal, sort_keys=True, ensure_ascii=False)
    return {
        "proposal_id": "prp_" + hashlib.sha256(raw.encode()).hexdigest()[:10],
        "verdict": "block" if block else "review" if shown or holds else "allow",
        "findings": [_finding(c) for c in shown],
        "holds": holds,
        "suppressed_count": len(findings) - len(shown),
        "suppressed": [_finding(c) for c in findings if RANK[c["severity"]] == 0],
        "policy_applied": "default-v1",
        "not_checked": NOT_CHECKED,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Check one proposed prescription.")
    ap.add_argument("drug")
    ap.add_argument("--taking", default="", help="comma-separated current medicines")
    ap.add_argument("--allergic", default="", help="comma-separated allergies")
    a = ap.parse_args()
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]
    r = check({"proposed_action": {"type": "prescribe", "drug": {"name": a.drug}},
               "patient_context": {"current_medications": [{"name": m} for m in split(a.taking)],
                                   "allergies": [{"substance": s} for s in split(a.allergic)]}}, load())
    print(r["verdict"].upper())
    for h in r["holds"]:
        print(f"  {h['text']}")
    for f in r["findings"]:
        print(f"  [{f['severity']}] {' + '.join(f['subjects'])}\n    \"{f['evidence'][0]['quote'][:300]}\"\n    {f['evidence'][0]['url']}")
    return {"allow": 0, "review": 1, "block": 2}[r["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
