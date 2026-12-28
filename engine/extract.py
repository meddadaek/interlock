"""Step 2 -- turn label prose into structured interaction claims.

The obvious approach is "ask an LLM to read the label and output JSON". This
does NOT do that as its first move, for two reasons.

  1. Faithfulness. The contract promises every finding carries VERBATIM label
     text. A model asked to produce a quote will sometimes tidy it. Here the
     quote is a literal slice of the source string, so it cannot drift -- and
     verify_quotes() re-checks that every emitted quote is still a substring
     of the label it came from.

  2. Cost and access. This runs with no API key, no account, and no billing.
     An LLM pass can be layered on afterwards to enrich severity and mechanism,
     but the knowledge base does not depend on one existing.

What it does: for each drug's interaction section, split into sentences, and
keep every sentence that names a DIFFERENT drug from our vocabulary. That
sentence, unmodified, becomes the evidence for a claim between the two.

    python engine/extract.py
    python engine/extract.py --drug warfarin   # inspect one
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

import classes
import review

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "data" / "labels"
OUT = ROOT / "data" / "claims.jsonl"
KNOWLEDGE = ROOT / "data" / "knowledge.json"   # committed: what the engine reads

# Sections that can yield a drug-drug claim, and the finding type each implies.
SOURCE_SECTIONS = {
    "drug_interactions": "interaction",
    "contraindications": "contraindication",
    "boxed_warning": "interaction",
}

# Severity is read from the label's own language, strongest cue first.
# This is a transparent rule, not a model output -- a reviewer can audit
# exactly why a claim was graded the way it was.
SEVERITY_CUES = [
    ("contraindicated", [
        r"\bcontraindicated\b", r"\bmust not be\b", r"\bshould not be (?:used|given|co-?administered)\b",
        r"\bdo not (?:use|start|administer|co-?administer)\b",
        r"\bneither\b.{0,80}\bshould be administered\b",
    ]),
    ("major", [
        r"\bavoid\b", r"\bnot recommended\b", r"\bfatal\b", r"\blife-threatening\b",
        r"\bserious\b", r"\bdiscontinue\b", r"\bdo not exceed\b", r"\breduce the dose\b",
        r"\bdose reduction\b", r"\bincreased risk of\b", r"\bsevere\b", r"\btoxicity\b",
    ]),
    ("moderate", [
        r"\bmonitor\b", r"\bcaution\b", r"\bconsider\b", r"\badjust\b",
        r"\bmay increase\b", r"\bmay decrease\b", r"\bmay reduce\b", r"\bclosely\b",
    ]),
]

# Mechanism cues, purely descriptive -- helps a clinician see WHY at a glance.
MECHANISM_CUES = [
    (r"\bCYP ?3A4\b", "CYP3A4"), (r"\bCYP ?2C9\b", "CYP2C9"),
    (r"\bCYP ?2D6\b", "CYP2D6"), (r"\bCYP ?1A2\b", "CYP1A2"),
    (r"\bCYP ?2C19\b", "CYP2C19"), (r"\bP-?gp\b|\bP-glycoprotein\b", "P-glycoprotein"),
    (r"\bQT\b", "QT prolongation"), (r"\bserotonin\b", "serotonergic"),
    (r"\bbleed", "bleeding risk"), (r"\bhyperkal", "hyperkalemia"),
    (r"\brhabdomyolysis\b|\bmyopathy\b", "myopathy"),
    (r"\brenal\b|\bnephrotox", "renal"),
]

# Above this many distinct drugs in one sentence, treat it as a flattened
# interaction table rather than a claim. Real prose tops out around three
# ("cyclosporine, danazol, or gemfibrozil").
MAX_PARTNERS_PER_SENTENCE = 4

# Words that look like drug names in our vocabulary but generate noise.
STOPWORDS = {"aspirin protect", "oxygen", "water", "alcohol", "insulin"}

ABBREV = re.compile(
    r"\b(?:e\.g|i\.e|vs|approx|cf|Dr|Mr|Mrs|St|No|Fig|et al|mg|mL|kg|hr)\.$",
    re.IGNORECASE)


def load_labels() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(LABELS.glob("*.json"))]


def build_vocab(labels: list[dict]) -> dict[str, dict]:
    """name (lowercase) -> {canonical, rxcui}.

    Built in two phases, because combination products otherwise poison it.
    The ezetimibe label's generic name is "EZETIMIBE AND SIMVASTATIN"; naively
    splitting that on "and" registers "simvastatin" as an alias of *ezetimibe*,
    and since ezetimibe.json sorts first it wins the key. Every sentence in
    simvastatin's own label then resolves to ezetimibe and emits a false pair
    -- including a false "contraindicated", which is the worst possible error
    for this system to make.

    So: the queried name is authoritative and claimed first; openFDA aliases
    only fill keys nobody has taken; and combination names are never split
    into components. Components are covered by their own records if we
    ingested them. Precision over recall -- a missed minor interaction is a
    gap, a fabricated contraindication is a defect.

    Brand names are excluded throughout: noisy, and they collide with ordinary
    English. The engine works in generic space anyway.
    """
    vocab: dict[str, dict] = {}

    def add(name: str, rec: dict) -> None:
        name = name.strip().lower()
        if len(name) < 5 or name in STOPWORDS or name in vocab:
            return
        vocab[name] = {"canonical": rec["query_name"], "rxcui": rec.get("rxcui")}

    for rec in labels:                                   # phase 1: authoritative
        add(rec["query_name"], rec)
    for rec in labels:                                   # phase 2: aliases only
        for g in rec.get("generic_names", []):
            add(g, rec)

    return vocab


def aliases_of(canonical: str, vocab: dict) -> set[str]:
    """Every vocabulary key that resolves to this drug, so a label mentioning
    its own generic name does not match itself as an interaction partner."""
    return {n for n, v in vocab.items() if v["canonical"] == canonical}


def split_sentences(text: str) -> list[str]:
    """Naive splitters break on '2.5 mg' and 'e.g.'. This rejoins those."""
    rough = re.split(r"(?<=[.;])\s+", text)
    out: list[str] = []
    for chunk in rough:
        if out and (ABBREV.search(out[-1]) or re.search(r"\b\d\.$", out[-1])
                    or len(out[-1]) < 25):
            out[-1] = out[-1] + " " + chunk
        else:
            out.append(chunk)
    return [s.strip() for s in out if len(s.strip()) > 30]


# Labels state negatives explicitly -- "neither X nor its metabolites have been
# found to interact with Y" is a statement that there is NO interaction. Naively
# matching two drug names in a sentence turns that into a false alert, which is
# precisely the noise this system exists to remove.
#
# Deliberately NOT included here: "should not be used", "must not be" and
# friends. Those are strong POSITIVE claims (a contraindication) that merely
# happen to contain a negation.
NEGATION_CUES = [
    r"\bno(?:t)? been (?:found|shown|observed) to (?:interact|affect|alter)\b",
    r"\bneither\b.{0,80}\bnor\b.{0,80}\binteract\b",
    r"\bno (?:clinically )?(?:significant |relevant |important )?(?:drug[- ])?interactions?\b",
    r"\bdid not (?:affect|alter|change|influence|result in)\b",
    r"\bdoes not (?:affect|alter|change|influence)\b",
    r"\bno (?:effect|change|alteration|impact) (?:on|in|was)\b",
    r"\bwere not (?:altered|affected|changed)\b",
    r"\bwas not (?:altered|affected|changed)\b",
    r"\bno dosage adjustment (?:is |was )?(?:required|necessary|needed)\b",
    r"\bnot expected to (?:affect|alter|result)\b",
    r"\bno evidence of\b",
    r"\bno (?:clinically )?(?:significant|relevant|important|meaningful) (?:effects?|changes?|differences?)\b",
    r"\bdid not (?:potentiate|have (?:a|any) (?:significant|meaningful))\b",
    r"\bno dos(?:e|age) adjustments? (?:is|are|was|were) (?:required|necessary|needed)\b",
]


def asserts_no_interaction(s: str) -> bool:
    return any(re.search(p, s, re.I) for p in NEGATION_CUES)


# Every label carries a hypersensitivity contraindication, and it names drugs:
#
#   "Hydroxyzine is contraindicated in patients with known hypersensitivity
#    to cetirizine hydrochloride or levocetirizine."
#
# That is about the PATIENT'S ALLERGY HISTORY -- do not give hydroxyzine to
# someone allergic to cetirizine -- not about co-administering the two. The
# check engine treats an interaction claim as "both drugs present at once",
# so filing these as interactions produces confident, systematic nonsense.
#
# They are real clinical facts (cross-sensitivity) and belong in an allergy
# check keyed on the patient's recorded allergies. That is a different
# feature; until it exists they are excluded rather than mislabelled.
HYPERSENSITIVITY_CUES = [
    r"\bhypersensitivity\b",
    r"\bhypersensitive to\b",
    r"\ballergic(?:[- ]type)? (?:manifestations?|reactions?)\b",
    r"\bknown sensitivity\b",
    r"\banaphylactic (?:reactions?|sensitivity)\b",
    r"\bhistory of (?:allergy|allergic)\b",
]


def is_hypersensitivity_claim(s: str) -> bool:
    """True when the sentence is about patient allergy, not co-administration.

    A sentence can legitimately do both ("contraindicated in patients with
    hypersensitivity, and concomitant use with X is contraindicated"), so a
    co-administration cue anywhere in the sentence wins.
    """
    if not any(re.search(p, s, re.I) for p in HYPERSENSITIVITY_CUES):
        return False

    coadmin = (r"\bconcomitant\b|\bco-?administ|\bconcurrent\b|\btogether with\b"
               r"|\bin combination with\b|\bwhen (?:used|given|taken) with\b"
               r"|\bpatients (?:taking|receiving)\b")
    return not re.search(coadmin, s, re.I)


def is_usable_quote(s: str) -> bool:
    """Reject SPL table debris.

    Labels are XML with tables, and flattening them yields strings like
    "] Ezetimibe and Simvastatin Tablets ... ( 2.3 , 2.4 , 4 , 5.1 , 7.1 )".
    That is a table header plus cross-references, not a claim -- showing it to
    a clinician as "evidence" would actively undermine trust in the tool.

    A usable quote reads like prose: mostly letters, few section references,
    and enough real words to stand on its own.
    """
    words = re.findall(r"[A-Za-z]{2,}", s)
    if len(words) < 8:
        return False

    # Dense cross-references: "( 2.3 , 2.4 , 4 , 5.1 )"
    if len(re.findall(r"\d+\.\d+\s*[,)]", s)) >= 3:
        return False

    letters = sum(c.isalpha() for c in s)
    if letters / max(len(s), 1) < 0.62:
        return False

    return True


def tidy(s: str) -> str:
    """Strip leading table punctuation and stray SPL section numbering."""
    s = re.sub(r"^\(\s*\d+(\.\d+)*\s*\)", "", s)      # "( 7.3)" cross-ref
    s = re.sub(r"^[\]\)\.\,;:\s•·-]+", "", s)   # table debris, bullets
    s = re.sub(r"^\d+(\.\d+)*\s+", "", s)               # leading section number
    return s.strip()


def grade(sentence: str) -> str:
    """Strongest cue wins. A sentence with no cue is "ungraded", not "minor".

    The first version called these minor, which let fluconazole + warfarin
    through: that label describes the danger as a "significant increase in
    prothrombin time", with none of the usual warning words. Failing to
    understand a sentence is not evidence that it is harmless.
    """
    low = sentence.lower()
    for level, cues in SEVERITY_CUES:
        if any(re.search(c, low) for c in cues):
            return level
    # A sentence can report no effect on one drug and a change in another, so
    # "minor" also needs the absence of any reported change.
    changed = re.search(r"\b(?:increased|decreased|reduced|elevated|prolonged)\b", low)
    return "minor" if asserts_no_interaction(sentence) and not changed else "ungraded"


def mechanism(sentence: str) -> list[str]:
    found = [name for pat, name in MECHANISM_CUES if re.search(pat, sentence, re.I)]
    return sorted(set(found))


def find_partners(sentence: str, vocab: dict, exclude: set[str],
                  self_names: set[str] | None = None) -> list[dict]:
    """Longest-match-first so 'insulin glargine' wins over 'glargine'."""
    self_names = self_names or set()
    hits: dict[str, dict] = {}
    for name in sorted(vocab, key=len, reverse=True):
        if vocab[name]["canonical"] in exclude or name in self_names:
            continue
        if re.search(rf"\b{re.escape(name)}\b", sentence, re.I):
            canon = vocab[name]["canonical"]
            # Skip if this match sits inside an already-matched longer name.
            if any(name in longer for longer in hits):
                continue
            hits.setdefault(canon, {"name": canon, "rxcui": vocab[name]["rxcui"],
                                    "matched_as": name})
    return list(hits.values())


JOINED = re.compile(r"\band\b|[,;/]", re.I)


def is_combination_label(rec: dict) -> bool:
    """True when the label describes a combination but was filed under one drug.

    Everything such a label says is about the pair, so none of it can be
    credited to a single ingredient. ingest.pick_label() avoids fetching them;
    this is the second lock, for drugs with no single-ingredient label.
    """
    if JOINED.search(rec["query_name"]):
        return False
    return any(JOINED.search(g) for g in rec.get("generic_names", []))


def extract_from(rec: dict, vocab: dict) -> list[dict]:
    if is_combination_label(rec):
        return []
    subject = rec["query_name"]
    exclude = {subject}
    claims = []
    # Names that resolve back to the subject are not interaction partners.
    self_names = aliases_of(subject, vocab)

    for section, ftype in SOURCE_SECTIONS.items():
        body = rec["sections"].get(section)
        if not body:
            continue

        for raw in split_sentences(body):
            sentence = tidy(raw)
            if (not is_usable_quote(sentence)
                    or is_hypersensitivity_claim(sentence)):
                continue
            severity = grade(sentence)
            partners = find_partners(sentence, vocab, exclude, self_names)

            # A flattened SPL interaction table becomes one enormous "sentence"
            # naming every drug in the table. Rifampin's produced a
            # "contraindicated" rifampin+warfarin claim whose quote was about
            # telaprevir, so its severity word cannot be trusted. The mention
            # still counts: dropping these rows let warfarin + aspirin through.
            if len(partners) > MAX_PARTNERS_PER_SENTENCE:
                severity = "ungraded"

            named = {p["name"] for p in partners}
            for drug, wording in classes.members_in(sentence).items():
                if drug in vocab and drug not in named and drug != subject:
                    partners.append({"name": drug, "rxcui": vocab[drug]["rxcui"],
                                     "via_class": wording})

            for partner in partners:
                claims.append({
                    "subject": subject,
                    "subject_rxcui": rec.get("rxcui"),
                    "partner": partner["name"],
                    "partner_rxcui": partner["rxcui"],
                    "type": ftype,
                    "severity": severity,
                    "mechanism": mechanism(sentence),
                    "quote": sentence,
                    "via_class": partner.get("via_class"),
                    "section": section,
                    "spl_set_id": rec.get("spl_set_id"),
                    "url": rec.get("url"),
                })
    return claims


def verify_quotes(claims: list[dict], labels: list[dict]) -> tuple[int, int]:
    """Hard guarantee: every quote must still be found in its source label.

    Cheap to run and worth running -- it is what lets the contract promise
    'verbatim' rather than 'we believe verbatim'.
    """
    by_name = {r["query_name"]: r for r in labels}
    ok = bad = 0
    for c in claims:
        src = by_name.get(c["subject"], {}).get("sections", {}).get(c["section"], "")
        if c["quote"] in src:
            ok += 1
        else:
            bad += 1
    return ok, bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--drug", help="print claims for one drug instead of writing output")
    args = ap.parse_args()

    labels = load_labels()
    if not labels:
        print("no labels found -- run engine/ingest.py first")
        return 1

    vocab = build_vocab(labels)
    print(f"{len(labels)} labels, {len(vocab)} vocabulary terms\n")

    claims = []
    for rec in labels:
        claims.extend(extract_from(rec, vocab))
    claims = review.apply(claims, review.load())

    # Deduplicate on the UNORDERED pair. Both drugs' labels usually describe
    # the same interaction, so (gemfibrozil, simvastatin) and
    # (simvastatin, gemfibrozil) are one clinical fact, not two. Counting them
    # twice would inflate the knowledge base and double-alert the clinician.
    #
    # Ties go to a sentence that was read, then to one that names the drug rather
    # than its class, then to the longer quote.
    rank = {"contraindicated": 4, "major": 3, "moderate": 2, "ungraded": 1, "minor": 0}

    def weight(c: dict) -> tuple:
        return (rank[c["severity"]], c["reviewed"], not c["via_class"], len(c["quote"]))

    best: dict[frozenset, dict] = {}
    for c in claims:
        key = frozenset((c["subject"], c["partner"]))
        if key not in best or weight(c) > weight(best[key]):
            best[key] = c
    deduped = list(best.values())

    ok, bad = verify_quotes(deduped, labels)

    if args.drug:
        rows = [c for c in deduped if args.drug.lower() in (c["subject"], c["partner"])]
        for c in sorted(rows, key=lambda x: -rank[x["severity"]]):
            print(f"[{c['severity']:>15}] {c['subject']} + {c['partner']}"
                  f"  {'/'.join(c['mechanism']) or ''}")
            print(f"                  {c['quote'][:200]}\n")
        print(f"{len(rows)} claims involving {args.drug}")
        return 0

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for c in deduped:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    KNOWLEDGE.write_text(json.dumps({
        "drugs": {r["query_name"]: {"rxcui": r.get("rxcui"),
                                    "aliases": sorted(aliases_of(r["query_name"], vocab)
                                                      - {r["query_name"]})}
                  for r in labels},
        "no_claims_from": sorted(r["query_name"] for r in labels
                                 if is_combination_label(r)),
        "claims": deduped,
    }, ensure_ascii=False, indent=0), encoding="utf-8")

    unread = [c for c in deduped if c["severity"] == "contraindicated" and not c["reviewed"]]
    print(f"unread contraindicated  {len(unread)}")
    sev = Counter(c["severity"] for c in deduped)
    typ = Counter(c["type"] for c in deduped)
    print(f"raw claims        {len(claims)}")
    print(f"after dedupe      {len(deduped)}")
    print(f"quote verified    {ok} ok / {bad} FAILED")
    print(f"severity          {dict(sev)}")
    print(f"type              {dict(typ)}")
    print(f"distinct pairs    {len({(c['subject'], c['partner']) for c in deduped})}")
    print(f"\nwrote {OUT}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
