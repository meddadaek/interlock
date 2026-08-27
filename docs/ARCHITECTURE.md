# Interlock — Infrastructure Design

> A safety interlock is a mechanism that prevents an action until conditions are
> verified safe. That is exactly what this is, for clinical AI agents.

---

## 1. What this system does

An AI agent proposes a clinical action. Interlock intercepts it before execution,
checks it against drug-label-derived safety knowledge, and returns one of three
verdicts:

| Verdict  | Meaning | What happens |
|----------|---------|--------------|
| `allow`  | No findings above policy threshold | Agent proceeds immediately |
| `review` | Findings a clinician must judge | Held in queue until a human decides |
| `block`  | Hard contraindication | Refused; agent cannot proceed |

Every verdict carries **evidence**: the verbatim label text that justifies it,
with a resolvable source URL.

---

## 2. The design constraint that shapes everything

**Interlock never persists PHI.**

Clinical context arrives per-request, is used for the check, and is discarded.
What persists is: the structured findings, the evidence references, the decision,
and a salted hash of the patient reference for continuity across proposals.

This is not a privacy nicety. It is the load-bearing architectural decision:

- No PHI at rest means no BAA and no HIPAA covered-entity exposure for the operator
- It makes hosted deployment *possible* rather than legally impossible
- It makes self-hosted deployment *simple* rather than a compliance project
- It means the audit log can be exported freely — it contains decisions, not patients

Any feature request that requires storing PHI gets refused or redesigned.

---

## 3. Component map

```
                      +--------------------------+
   AI agent  --------->|   Gateway API (FastAPI)  |
   (any framework)     |   POST /v1/proposals     |
                       +------------+-------------+
                                    |
                       +------------v-------------+
                       |       Check Engine       |
                       |  +--------------------+  |
                       |  | Normalizer         |  |  name -> RxCUI (RxNav)
                       |  +--------------------+  |
                       |  | Rule checks        |  |  interaction / allergy /
                       |  |                    |  |  duplicate / dose / renal / age
                       |  +--------------------+  |
                       |  | Triage model       |  |  escalate or suppress
                       |  +--------------------+  |
                       |  | Evidence assembler |  |  attach verbatim label quote
                       |  +--------------------+  |
                       +------------+-------------+
                                    |
              +---------------------+---------------------+
              |                     |                     |
      +-------v--------+   +--------v--------+   +--------v--------+
      | Knowledge Base |   |  Review Queue   |   |   Audit Log     |
      | (Postgres)     |   |                 |   | (append-only,   |
      | label claims   |   |        ^        |   |  hash-chained)  |
      | + RxNorm       |   |        |        |   +-----------------+
      +----------------+   +--------+--------+
                                    |
                           +--------v--------+
                           | Review Console  |  <- clinician decides here
                           |   (frontend)    |
                           +-----------------+
```

### 3.1 Gateway API

FastAPI. One primary endpoint, `POST /v1/proposals`. Authenticates the agent by
API key, runs the check synchronously, returns a verdict. If the verdict is
`review`, the agent either polls `GET /v1/proposals/{id}` or registers a webhook.

### 3.2 MCP Server

The same capability exposed as MCP tools (`propose_action`, `check_status`) so
Claude-based agents call it natively without an HTTP client. This is the adoption
path that matters most — it makes Interlock one line of MCP config, not an
integration project.

### 3.3 Check Engine

Pure function of `(patient_context, proposed_action, knowledge_base) -> findings`.
No I/O beyond the KB read and the RxNav normalization cache. Deterministic and
therefore testable — the benchmark depends on this property.

### 3.4 Knowledge Base

Structured safety claims extracted from openFDA drug labels, crosswalked to
RxNorm. See §5.

### 3.5 Review Console

The clinician's queue. Renders findings and evidence, captures the decision.
This is what gets built first, because it forces the response contract to be
specified precisely before any engine code exists.

### 3.6 Audit Log

Append-only, hash-chained. Every proposal, finding, and decision. Exportable.
No PHI, so it can leave the building.

---

## 4. Data model

```
Organization --+-- Clinician        (who can decide)
               +-- Agent            (API key, policy binding)
               +-- Policy           (severity thresholds, auto-allow rules)

Proposal --+-- Finding -- Evidence  (one proposal, many findings, each cited)
           +-- Decision             (clinician, verdict, reason, timestamp)

AuditEvent                          (append-only chain over all of the above)
```

Notes:

- `Patient` is **not** an entity. There is only `patient_ref_hash` on `Proposal`
  — a salted hash of the caller's own identifier, used to link proposals for the
  same person without knowing who they are.
- `Finding` always has at least one `Evidence` row. A finding with no citation is
  a bug, not a finding — it would break the independent-review property in §6.
- `Policy` is what prevents alert fatigue at the org level: a site can decide that
  `minor` never escalates.

---

## 5. Where the knowledge comes from

Verified available, keyless, free:

| Source | Use | Status |
|--------|-----|--------|
| RxNav / RxNorm (NLM) | Drug name to RxCUI normalization | Live, keyless |
| openFDA drug labels | `drug_interactions`, `contraindications`, `warnings` | Live, keyless |

Verified **not** available:

| Source | Status |
|--------|--------|
| RxNav Drug Interaction API | **Retired by NLM — returns 404** |

This is the gap the project exists to fill. Structured interaction data is not
freely available; the knowledge is locked in label prose (the warfarin label's
interactions section alone is ~6.5 KB of text). Building the structured layer out
of that prose is the core technical work:

```
openFDA label prose
      |  (LLM extraction)
      v
{drug_a, drug_b, severity, mechanism, management, evidence_quote, spl_id}
      |  (RxNorm crosswalk)
      v
Knowledge Base
```

The `evidence_quote` is carried verbatim through extraction and surfaced in the
UI unchanged. It is never paraphrased.

---

## 6. Why evidence is mandatory, not decorative

FDA's Clinical Decision Support position turns on whether the clinician can
**independently review the basis** of a recommendation rather than relying on it.
EU AI Act Article 14 requires effective human oversight for high-risk systems,
and AI producing diagnostic or treatment recommendations is high-risk.

Both properties are satisfied by the same design choice: every finding shows the
source text, so the clinician is reviewing the label, not trusting the model.
Strip the evidence out and this stops being a review tool and starts being a
decision-maker — a materially different regulatory object.

**Interlock is a research and evaluation tool. It does not make clinical
decisions and must never be presented as doing so.**

---

## 7. Alert fatigue is the real failure mode

The known way clinical decision support dies is volume: clinicians override the
large majority of interaction alerts because most are noise. A gateway that
forwards every agent action to a doctor rebuilds that failure on day one.

So the triage model is not a nice-to-have layered on later — it is the reason the
product works. Its job is to decide what deserves a human's attention.

Its training signal comes from clinicians answering: *which alerts do you always
act on, and which do you always dismiss?* Until that data exists, triage runs on
label-stated severity alone, and the `triage_score` field is present but
unlearned.

---

## 8. Build order

1. **Contract + Review Console** — today. Specifies the response shape by forcing
   it to render.
2. **Ingest** — openFDA labels for the ~200 most-prescribed drugs, RxCUI normalized.
3. **Extraction** — prose to structured claims, precision-checked on a sample.
4. **Engine** — rule checks over the KB, returning the contract from step 1.
5. **Benchmark** — synthetic patient cases, LLM proposes, engine checks. Output is
   one number: how often a frontier model proposes something a label flags.
6. **Triage model** — once clinician labels exist.
7. **Gateway + MCP server** — wrap the engine.

Step 5 is the publishable result. Nobody has measured it.
