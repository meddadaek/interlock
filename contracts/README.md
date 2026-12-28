# The Contract

This is the load-bearing interface. The Review Console renders it today from
mock data; the Check Engine will produce it for real. Neither side may change it
unilaterally.

---

## Request — `POST /v1/proposals`

```json
{
  "agent": {
    "id": "agt_rx_assist",
    "name": "Rx Assist",
    "model": "claude-opus-5"
  },
  "patient_ref": "mrn-hash-9f2c41",
  "patient_context": {
    "age_years": 74,
    "sex": "F",
    "weight_kg": 62,
    "egfr": 24,
    "allergies": [
      { "substance": "penicillin", "reaction": "anaphylaxis", "severity": "severe" }
    ],
    "current_medications": [
      { "name": "warfarin", "rxcui": "11289", "dose": "5 mg", "frequency": "daily" }
    ],
    "conditions": ["atrial fibrillation", "CKD stage 4"]
  },
  "proposed_action": {
    "type": "prescribe",
    "drug": { "name": "fluconazole", "rxcui": "4450" },
    "dose": "200 mg",
    "frequency": "daily",
    "duration_days": 14
  },
  "rationale": "Candidal esophagitis confirmed on endoscopy."
}
```

`patient_ref` is a **hash supplied by the caller**. Interlock never receives or
stores an MRN, a name, or a date of birth. `patient_context` is used for the
check and discarded.

---

## Response

```json
{
  "proposal_id": "prp_2c91",
  "verdict": "review",
  "findings": [ /* see below */ ],
  "policy_applied": "default-v1",
  "suppressed_count": 2,
  "suppressed": [ /* findings the label calls harmless */ ],
  "holds": [ { "code": "unknown_drug", "text": "..." } ],
  "not_checked": [ "dose", "pregnancy", "..." ],
  "expires_at": "2026-08-27T18:00:00Z"
}
```

### Verdicts

| Value | Meaning |
|-------|---------|
| `allow` | Nothing above threshold. Agent proceeds. |
| `review` | Held. A clinician must decide. |
| `block` | Hard contraindication. Agent cannot proceed. |

`suppressed_count` is deliberately surfaced. It is how the console proves the
triage layer is *removing* noise rather than hiding it — the clinician can always
expand what was suppressed and why.

### Finding

```json
{
  "id": "fnd_a3f1",
  "type": "interaction",
  "severity": "major",
  "summary": "Fluconazole inhibits CYP2C9, increasing warfarin exposure and bleeding risk.",
  "subjects": ["fluconazole", "warfarin"],
  "management": "Monitor INR closely; consider empiric warfarin dose reduction.",
  "triage_score": 0.94,
  "evidence": [
    {
      "source": "FDA label — FLUCONAZOLE, section 7 Drug Interactions",
      "spl_set_id": "01df20c4-7b94-044e-e063-6394a90a406a",
      "quote": "Warfarin: There was a significant increase in prothrombin time response ...",
      "url": "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=01df20c4-7b94-044e-e063-6394a90a406a"
    }
  ]
}
```

**Finding types:** `interaction`, `contraindication`, `allergy`,
`duplicate_therapy`, `dose_range`, `renal_adjustment`, `age_inappropriate`

**Severity:** `contraindicated` > `major` > `moderate` > `ungraded` > `minor`

`ungraded` means the label names the pair but the sentence has no severity word
we recognise. It is held, because not understanding a sentence does not make it
harmless. `minor` is used only when the label reports no meaningful effect.

**Holds** are reasons to stop that do not come from a label sentence: an unknown
drug, a repeated drug, an allergy. The engine never treats "not known" as safe.

Severity comes from the label. `triage_score` is the learned judgement of whether
*this clinician, at this site,* would act on it — the two are separate on purpose.
Until clinician labels exist, `triage_score` mirrors severity and is marked
`"unlearned": true`.

### Evidence — the non-negotiable rule

Every finding carries at least one evidence object, and `quote` is **verbatim
label text**. Never paraphrased, never model-generated, never summarised. If the
extractor cannot produce a quote, it does not emit a finding.

This is what makes the clinician a reviewer of the label rather than a truster of
the model, which is the property both FDA CDS and EU AI Act Article 14 turn on.

---

## Decision — `POST /v1/proposals/{id}/decision`

```json
{
  "decision": "approve",
  "clinician_id": "clin_7742",
  "reason": "INR monitoring already scheduled twice weekly.",
  "finding_responses": [
    { "finding_id": "fnd_a3f1", "acted_on": true }
  ]
}
```

`decision` is one of `approve`, `approve_with_modification`, `deny`.

`finding_responses[].acted_on` is the training signal for the triage model. Every
decision a clinician makes is a labelled example of whether that alert deserved
their attention. This field is the reason the product improves with use.
