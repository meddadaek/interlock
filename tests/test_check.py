"""Tests for the check engine. Bare python, no dependencies.

    python tests/test_check.py
"""
from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))

import check as K
import review as R

PASS, FAIL = [], []
KB = K.load()


def eq(label, got, want=True):
    (PASS if got == want else FAIL).append(label)
    print(f"  {'PASS' if got == want else 'FAIL'}  {label}")
    if got != want:
        print(f"          got  {got!r}\n          want {want!r}")


def ask(drug, meds=(), allergies=(), kb=None, **action):
    return K.check({
        "patient_context": {"current_medications": [{"name": m} for m in meds],
                            "allergies": [{"substance": a} for a in allergies]},
        "proposed_action": {"type": "prescribe", "drug": {"name": drug}, **action},
    }, kb or KB)


def test_verdicts():
    print("\nverdicts")
    eq("forbidden pair is blocked", ask("clarithromycin", ["simvastatin"])["verdict"], "block")
    eq("order does not matter", ask("simvastatin", ["clarithromycin"])["verdict"], "block")
    eq("the other direction of a nitrate pair", ask("sildenafil", ["isosorbide mononitrate"])["verdict"], "block")
    eq("a serious but not forbidden pair is held", ask("fluconazole", ["warfarin"])["verdict"], "review")
    eq("no finding is allowed", ask("loratadine", ["metformin"])["verdict"], "allow")
    eq("no other drugs is allowed", ask("amoxicillin")["verdict"], "allow")
    eq("worst finding wins", ask("clarithromycin", ["metformin", "simvastatin", "warfarin"])["verdict"], "block")


def test_mistakes_that_must_not_come_back():
    print("\nfalse blocks that the first version would have made")
    for a, b in [("amoxicillin", "omeprazole"), ("lisinopril", "hydrochlorothiazide"),
                 ("metformin", "linagliptin"), ("folic acid", "cyanocobalamin"),
                 ("lisinopril", "valsartan"), ("quetiapine", "clarithromycin")]:
        eq(f"{a} + {b} is not blocked", ask(a, [b])["verdict"] != "block")


def test_fail_closed():
    print("\nfail closed -- not knowing is never a pass")
    r = ask("madeupamab", ["metformin"])
    eq("unknown drug is held", r["verdict"], "review")
    eq("and says why", r["holds"][0]["code"], "unknown_drug")
    eq("unknown current medicine is held", ask("loratadine", ["madeupamab"])["verdict"], "review")
    eq("a drug with no usable label is held", ask(KB["no_claims_from"][0])["verdict"], "review")
    eq("same drug twice is held", ask("metformin", ["metformin"])["holds"][0]["code"], "duplicate")
    eq("an action other than prescribe is held",
       ask("metformin", type="discontinue")["holds"][0]["code"], "unsupported_action")
    eq("misspelling is held, not guessed", ask("simvastatine")["verdict"], "review")

    kb = json.loads(json.dumps(KB))
    for c in kb["claims"]:
        c["reviewed"] = False
    eq("an unread contraindication is held, not blocked",
       ask("clarithromycin", ["simvastatin"], kb=kb)["verdict"], "review")

    for bad in ({}, {"proposed_action": {}}, [], "x",
                {"proposed_action": {"type": "prescribe", "drug": {"name": 5}}},
                {"proposed_action": {"type": "prescribe", "drug": {"name": "aspirin"}},
                 "patient_context": {"current_medications": "warfarin"}}):
        try:
            K.check(bad, KB); eq(f"rejects {str(bad)[:40]}", False)
        except K.BadRequest:
            eq(f"rejects {str(bad)[:40]}", True)


def test_allergy():
    print("\nallergy")
    eq("same drug is blocked", ask("ibuprofen", allergies=["Ibuprofen"])["verdict"], "block")
    eq("penicillin allergy blocks amoxicillin", ask("amoxicillin", allergies=["penicillin"])["verdict"], "block")
    eq("an allergy we cannot match is held", ask("loratadine", allergies=["latex"])["verdict"], "review")


def test_textbook_pairs():
    """Well-known interactions, chosen from general pharmacology, not from our data."""
    print("\ntextbook pairs that must never be allowed")
    for a, b in [
        ("warfarin", "aspirin"), ("warfarin", "ibuprofen"), ("warfarin", "amiodarone"),
        ("warfarin", "metronidazole"), ("warfarin", "fluconazole"), ("digoxin", "amiodarone"),
        ("digoxin", "verapamil"), ("methotrexate", "ibuprofen"), ("lithium carbonate", "lisinopril"),
        ("lithium carbonate", "ibuprofen"), ("spironolactone", "lisinopril"), ("tramadol", "sertraline"),
        ("oxycodone", "alprazolam"), ("fentanyl", "clarithromycin"), ("clopidogrel", "omeprazole"),
        ("theophylline", "ciprofloxacin"), ("allopurinol", "azathioprine"), ("methadone", "ziprasidone"),
        ("tacrolimus", "voriconazole"), ("phenytoin", "fluconazole"), ("carbamazepine", "erythromycin"),
        ("levothyroxine", "ferrous sulfate"), ("sumatriptan", "fluoxetine"),
        ("lamotrigine", "valproate sodium"), ("simvastatin", "itraconazole"),
        ("sildenafil", "isosorbide mononitrate"), ("tizanidine", "ciprofloxacin"),
        ("sertraline", "linezolid"), ("colchicine", "clarithromycin"), ("clonazepam", "morphine"),
    ]:
        eq(f"{a} + {b}", ask(a, [b])["verdict"] != "allow")


def test_evidence():
    print("\nevidence")
    r = ask("clarithromycin", ["simvastatin"])
    e = r["findings"][0]["evidence"][0]
    eq("quote names both drugs", all(d in e["quote"].lower() for d in ("clarithromycin", "simvastatin")))
    eq("quote links to its FDA label", e["url"].startswith("https://dailymed.nlm.nih.gov/"))
    eq("minor findings are counted, not hidden", isinstance(r["suppressed_count"], int))
    eq("limits are stated in every answer", "dose" in r["not_checked"])
    eq("every finding in the knowledge base has a quote", all(c["quote"] and c["url"] for c in KB["claims"]))
    reviews = R.load()
    blocking = [c for c in KB["claims"] if c["severity"] == "contraindicated" and c["reviewed"]]
    eq("every pair that can block was read",
       all(reviews.get(R.key(c["subject"], c["partner"], c["quote"]), {}).get("decision") == "confirmed"
           for c in blocking))
    print(f"          {len(blocking)} blocking pairs, {len(KB['claims'])} claims")


def test_every_blocking_pair_blocks():
    print("\nevery confirmed pair, both ways round")
    pairs = [(c["subject"], c["partner"]) for c in KB["claims"]
             if c["severity"] == "contraindicated" and c["reviewed"]]
    eq("all block", [p for p in pairs if ask(p[0], [p[1]])["verdict"] != "block"
                     or ask(p[1], [p[0]])["verdict"] != "block"], [])


def test_game_cases():
    print("\ngame cases agree with the engine")
    cases = json.loads((ROOT / "web/play/cases.json").read_text(encoding="utf-8"))
    eq("every case gets the verdict it is filed under",
       [c["drug"] for c in cases
        if ask(c["drug"], c["takes"], c.get("allergies", []))["verdict"] != c["verdict"]], [])


def test_http():
    print("\nHTTP")
    import server as S
    srv = S.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(body, raw=None):
        req = urllib.request.Request(base + "/v1/proposals", raw or json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    ok = {"proposed_action": {"type": "prescribe", "drug": {"name": "clarithromycin"}},
          "patient_context": {"current_medications": [{"name": "simvastatin"}]}}
    eq("POST /v1/proposals blocks", post(ok)[1]["verdict"], "block")
    eq("bad JSON is a 400", post(None, b"{nope")[0], 400)
    eq("bad shape is a 400", post({})[0], 400)
    eq("oversized body is a 413", post(None, b"[" + b" " * 70000 + b"]")[0], 413)
    for path in ("/../engine/check.py", "/..%2fengine%2fcheck.py", "/.git/config"):
        try:
            code = urllib.request.urlopen(base + path, timeout=5).status
        except urllib.error.HTTPError as e:
            code = e.code
        eq(f"does not serve {path}", code, 404)
    srv.shutdown()


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"\n{len(PASS)}/{len(PASS) + len(FAIL)} checks passed")
    raise SystemExit(1 if FAIL else 0)
