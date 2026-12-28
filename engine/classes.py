"""Drug classes that FDA labels name instead of listing every member.

Warfarin's label warns about "NSAIDs", never about ibuprofen, so matching drug
names alone let warfarin + ibuprofen through. Members are only drugs from
drug_list.txt. A claim found through a class can hold a prescription but can
never block one unless its sentence has been read (review.py).
"""
from __future__ import annotations

import re

_NSAID = ["ibuprofen", "naproxen", "meloxicam", "diclofenac", "celecoxib", "indomethacin", "ketorolac", "aspirin"]
_SSRI = ["sertraline", "escitalopram", "citalopram", "fluoxetine", "paroxetine"]
_SNRI = ["venlafaxine", "duloxetine"]
_TCA = ["amitriptyline", "nortriptyline"]
_TRIPTAN = ["sumatriptan", "rizatriptan"]
_BENZO = ["alprazolam", "lorazepam", "clonazepam", "diazepam"]
_OPIOID = ["tramadol", "oxycodone", "morphine", "fentanyl", "methadone", "buprenorphine"]
_STRONG_3A = ["clarithromycin", "itraconazole", "voriconazole"]
_ANTICOAG = ["warfarin", "apixaban", "rivaroxaban", "dabigatran", "edoxaban", "enoxaparin", "heparin"]

CLASSES: list[tuple[str, list[str]]] = [
    (r"\bNSAIDs?\b|\bnon-?\s*steroidal anti-?\s*inflammatory", _NSAID),
    (r"\bSSRIs?\b|\bselective serotonin reuptake inhibitors?\b", _SSRI),
    (r"\bSNRIs?\b|\bserotonin (?:and|-) ?norepinephrine reuptake inhibitors?\b", _SNRI),
    (r"\bTCAs?\b|\btricyclic(?: antidepressants?|s)\b", _TCA),
    (r"\btriptans?\b|\b5-?HT ?1 (?:receptor )?agonists?\b", _TRIPTAN),
    (r"\bserotonergic (?:drugs?|agents?|medications?)\b",
     _SSRI + _SNRI + _TCA + _TRIPTAN + ["tramadol", "fentanyl", "buspirone", "trazodone", "mirtazapine", "linezolid"]),
    (r"\bMAOIs?\b|\bmonoamine oxidase inhibitors?\b", ["linezolid"]),
    (r"\bbenzodiazepines?\b", _BENZO),
    (r"\bopioids?\b|\bnarcotic analgesics?\b", _OPIOID),
    (r"\bCNS depressants?\b|\bcentral nervous system depressants?\b", _BENZO + _OPIOID + ["zolpidem", "phenobarbital"]),
    (r"\bACE inhibitors?\b|\bangiotensin[- ]converting enzyme inhibitors?\b", ["lisinopril", "enalapril", "ramipril"]),
    (r"\bARBs?\b|\bangiotensin (?:II )?receptor (?:blockers?|antagonists?)\b|\bangiotensin II antagonists?\b",
     ["losartan", "valsartan", "irbesartan"]),
    (r"\brenin[- ]angiotensin(?:[- ]aldosterone)?[- ]system (?:antagonists?|inhibitors?|blockers?)\b",
     ["lisinopril", "enalapril", "ramipril", "losartan", "valsartan", "irbesartan", "sacubitril"]),
    (r"\bstatins?\b|\bHMG[- ]?CoA reductase inhibitors?\b",
     ["atorvastatin", "simvastatin", "rosuvastatin", "pravastatin", "lovastatin"]),
    (r"\bdiuretics?\b", ["hydrochlorothiazide", "chlorthalidone", "furosemide", "bumetanide", "spironolactone", "eplerenone"]),
    (r"\bbeta[- ]?(?:adrenergic )?block(?:ers?|ing agents?)\b",
     ["metoprolol", "atenolol", "bisoprolol", "carvedilol", "propranolol", "labetalol", "sotalol"]),
    (r"\bstrong (?:CYP ?(?:450)? ?3A4?|cytochrome P450 3A4) inhibitors?\b|(?<!moderate )\bCYP ?3A4? inhibitors?\b", _STRONG_3A),
    (r"\bCYP ?3A4? inducers?\b", ["rifampin", "carbamazepine", "phenytoin", "phenobarbital"]),
    (r"\bnitrates?\b|\borganic nitrates?\b", ["isosorbide mononitrate"]),
    (r"\bPDE-?5 inhibitors?\b|\bphosphodiesterase(?: type)? 5 inhibitors?\b", ["sildenafil", "tadalafil"]),
    (r"\banticoagulants?\b", _ANTICOAG),
    (r"\bantiplatelet (?:agents?|drugs?)\b", ["clopidogrel", "ticagrelor", "prasugrel", "aspirin"]),
    (r"\bcorticosteroids?\b",
     ["prednisone", "prednisolone", "methylprednisolone", "dexamethasone", "hydrocortisone"]),
    (r"\bsulfonylureas?\b", ["glipizide", "glyburide", "glimepiride"]),
    (r"\bprolong(?:s|ed|ing)?(?: the)? QTc?\b|\bQTc?(?: interval)? prolong",
     ["amiodarone", "sotalol", "flecainide", "ziprasidone", "haloperidol", "citalopram", "escitalopram", "methadone",
      "ondansetron", "moxifloxacin", "levofloxacin", "clarithromycin", "erythromycin", "azithromycin"]),
]
_COMPILED = [(re.compile(p, re.I), members) for p, members in CLASSES]


def members_in(sentence: str) -> dict[str, str]:
    """drug -> the class wording that matched it"""
    found: dict[str, str] = {}
    for pattern, members in _COMPILED:
        m = pattern.search(sentence)
        if m:
            for drug in members:
                found.setdefault(drug, m.group(0))
    return found
