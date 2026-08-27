"""Tests for the extraction logic.

Every case here is a bug that actually occurred and was caught by reading the
output for a drug whose interactions I already knew. They are written down so
they cannot come back silently.

Dependency-free on purpose -- runs with a bare `python`, same as the rest.

    python engine/test_extract.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import extract as X

PASS, FAIL = [], []


def check(label: str, got, want) -> None:
    if got == want:
        PASS.append(label)
        print(f"  PASS  {label}")
    else:
        FAIL.append(label)
        print(f"  FAIL  {label}\n          got  {got!r}\n          want {want!r}")


# ---------------------------------------------------------------- negation

def test_negation():
    print("\nnegation -- a label stating there is NO interaction")

    # The real sentence from ramipril's label that produced a false claim.
    check("'neither X nor ... interact' is a negation",
          X.asserts_no_interaction(
              "Other Neither ramipril nor its metabolites have been found to "
              "interact with food, digoxin, antacid, furosemide, cimetidine, "
              "indomethacin, and simvastatin."),
          True)

    for s in [
        "No clinically significant drug interactions were observed.",
        "Coadministration did not affect the pharmacokinetics of warfarin.",
        "Plasma concentrations were not altered by concomitant use.",
        "No dosage adjustment is required.",
    ]:
        check(f"negation: {s[:44]}...", X.asserts_no_interaction(s), True)

    # These CONTAIN a negation but are strong positive claims. Filtering them
    # would delete real contraindications -- the most dangerous possible bug.
    for s in [
        "Simvastatin is contraindicated with strong CYP3A4 inhibitors.",
        "This product should not be used with monoamine oxidase inhibitors.",
        "Warfarin must not be co-administered with this agent.",
        "Do not use with potassium-sparing diuretics.",
    ]:
        check(f"NOT a negation: {s[:40]}...", X.asserts_no_interaction(s), False)


# ---------------------------------------------------------------- vocabulary

def test_vocab_combination_products():
    print("\nvocabulary -- combination products must not steal keys")

    # ezetimibe sorts first and its openFDA generic name names both drugs.
    labels = [
        {"query_name": "ezetimibe", "rxcui": "341248",
         "generic_names": ["EZETIMIBE AND SIMVASTATIN"], "sections": {}},
        {"query_name": "simvastatin", "rxcui": "36567",
         "generic_names": ["SIMVASTATIN"], "sections": {}},
    ]
    vocab = X.build_vocab(labels)

    check("'simvastatin' resolves to simvastatin, not ezetimibe",
          vocab["simvastatin"]["canonical"], "simvastatin")
    check("'ezetimibe' still resolves to ezetimibe",
          vocab["ezetimibe"]["canonical"], "ezetimibe")
    check("combination name is not split into components",
          "ezetimibe and simvastatin" in vocab, True)

    # A drug must never be its own interaction partner.
    check("self-names excluded from partner search",
          X.find_partners("Simvastatin is metabolised by CYP3A4.",
                          vocab, {"simvastatin"},
                          X.aliases_of("simvastatin", vocab)),
          [])


# ---------------------------------------------------------------- quotes

def test_quote_quality():
    print("\nquote quality -- SPL table debris is not evidence")

    debris = ("] Ezetimibe and Simvastatin Tablets Drug Interactions Associated "
              "With Increased Risk of Myopathy ( 2.3 , 2.4 , 4 , 5.1 , 7.1 , 7.2 )")
    check("table header with cross-refs rejected", X.is_usable_quote(debris), False)
    check("too short rejected", X.is_usable_quote("Digoxin: monitor levels."), False)

    prose = ("Concomitant use of strong CYP3A4 inhibitors with simvastatin is "
             "contraindicated because of the risk of rhabdomyolysis.")
    check("real prose accepted", X.is_usable_quote(prose), True)

    check("strips leading section reference", X.tidy("( 7.3) Patients receiving"),
          "Patients receiving")
    check("strips leading table bracket", X.tidy("] Interacting Agents"),
          "Interacting Agents")


# ---------------------------------------------------------------- severity

def test_hypersensitivity_vs_interaction():
    print("\nhypersensitivity -- patient allergy is not a drug-drug interaction")

    # Real sentences that produced false "contraindicated" interaction claims.
    for s in [
        "Hydroxyzine is contraindicated in patients with known hypersensitivity "
        "to cetirizine hydrochloride or levocetirizine.",
        "Ketorolac tromethamine is CONTRAINDICATED in patients with previously "
        "demonstrated hypersensitivity to ketorolac or allergic manifestations "
        "to aspirin or other nonsteroidal anti-inflammatory drugs.",
        "Carbamazepine should not be used in patients with known sensitivity "
        "to any of the tricyclic compounds such as amitriptyline.",
    ]:
        check(f"allergy, not interaction: {s[:38]}...",
              X.is_hypersensitivity_claim(s), True)

    # Genuine co-administration contraindications must survive untouched.
    for s in [
        "Concomitant use of strong CYP3A4 inhibitors with simvastatin is contraindicated.",
        "Spironolactone is contraindicated with concomitant use of eplerenone.",
        "Do not use isosorbide mononitrate in patients who are taking sildenafil.",
    ]:
        check(f"real interaction kept: {s[:40]}...",
              X.is_hypersensitivity_claim(s), False)

    # A sentence doing both: co-administration wins, because dropping it would
    # delete a real contraindication.
    both = ("Contraindicated in patients with hypersensitivity to the drug, and "
            "concomitant use with linezolid is contraindicated.")
    check("mixed sentence keeps the interaction",
          X.is_hypersensitivity_claim(both), False)


def test_table_row_rejection():
    print("\ntable rows -- a sentence naming many drugs is a flattened table")

    labels = [{"query_name": d, "rxcui": None, "generic_names": [], "sections": {}}
              for d in ("rifampin", "warfarin", "telaprevir", "digoxin",
                        "phenytoin", "verapamil", "quinidine", "simvastatin")]
    vocab = X.build_vocab(labels)

    # Shape of the rifampin row that produced a false "contraindicated"
    # rifampin+warfarin claim whose quote was about telaprevir.
    row = ("Telaprevir Decrease AUC by 92% Warfarin Monitor INR Digoxin "
           "Decrease exposure Phenytoin Decrease exposure Verapamil Decrease "
           "exposure Quinidine Decrease exposure Simvastatin Decrease exposure")
    found = X.find_partners(row, vocab, {"rifampin"}, X.aliases_of("rifampin", vocab))
    check("table row matches many drugs", len(found) > X.MAX_PARTNERS_PER_SENTENCE, True)

    prose = "Concomitant use of cyclosporine, danazol, or gemfibrozil is contraindicated."
    small = X.build_vocab([{"query_name": d, "rxcui": None, "generic_names": [],
                            "sections": {}}
                           for d in ("cyclosporine", "danazol", "gemfibrozil",
                                     "simvastatin")])
    got = X.find_partners(prose, small, {"simvastatin"},
                          X.aliases_of("simvastatin", small))
    check("real prose stays under the cap",
          len(got) <= X.MAX_PARTNERS_PER_SENTENCE, True)


def test_severity():
    print("\nseverity -- graded from the label's own words, strongest first")

    check("contraindicated wins over 'monitor' in same sentence",
          X.grade("Use is contraindicated; monitor closely if exposure occurs."),
          "contraindicated")
    check("'do not exceed' is major",
          X.grade("For patients taking verapamil, do not exceed simvastatin 10 mg daily."),
          "major")
    check("'monitor' is moderate",
          X.grade("During initiation, monitor digoxin levels."), "moderate")
    check("no cue defaults to minor",
          X.grade("Both agents are eliminated primarily by the renal route somehow."),
          "minor")


# ---------------------------------------------------------------- sentences

def test_sentence_splitting():
    print("\nsentence splitting -- decimals and abbreviations must not split")

    joined = " ".join(X.split_sentences(
        "Do not exceed simvastatin 2.5 mg daily in these patients always. "
        "Monitor the patient carefully for signs of myopathy or weakness."))
    check("decimal dose not split mid-number", "2.5 mg" in joined, True)

    parts = X.split_sentences(
        "Strong inhibitors, e.g. clarithromycin, raise exposure substantially here. "
        "Consider an alternative antibiotic for this particular patient group.")
    check("'e.g.' does not create a fragment",
          all("e.g." not in p or "clarithromycin" in p for p in parts), True)


# ---------------------------------------------------------------- verbatim

def test_verbatim_guarantee():
    print("\nverbatim guarantee -- a tampered quote must be caught")

    labels = [{"query_name": "warfarin", "rxcui": "11289", "generic_names": [],
               "sections": {"drug_interactions":
                            "Fluconazole increases warfarin exposure markedly."}}]

    good = [{"subject": "warfarin", "section": "drug_interactions",
             "quote": "Fluconazole increases warfarin exposure markedly."}]
    check("faithful quote verifies", X.verify_quotes(good, labels), (1, 0))

    # Paraphrased -- exactly what an LLM would produce, and what must not pass.
    bad = [{"subject": "warfarin", "section": "drug_interactions",
            "quote": "Fluconazole significantly increases warfarin exposure."}]
    check("paraphrased quote is rejected", X.verify_quotes(bad, labels), (0, 1))


def main() -> int:
    for fn in (test_negation, test_vocab_combination_products, test_quote_quality,
               test_hypersensitivity_vs_interaction, test_table_row_rejection, test_severity, test_sentence_splitting, test_verbatim_guarantee):
        fn()

    total = len(PASS) + len(FAIL)
    print(f"\n{len(PASS)}/{total} checks passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
