<div align="center">

# Interlock

### *The check between an AI agent and a patient.*

Open-source safety layer that intercepts clinical AI agent actions, checks them
against drug-label evidence, and escalates only what a clinician must actually decide.

![status](https://img.shields.io/badge/Status-Prototype-A3FF12?style=for-the-badge&labelColor=111111&color=A3FF12)
![python](https://img.shields.io/badge/Python-111111?style=for-the-badge&logo=python&logoColor=3776AB)
![postgres](https://img.shields.io/badge/PostgreSQL-111111?style=for-the-badge&logo=postgresql&logoColor=4169E1)
![license](https://img.shields.io/badge/License-MIT-111111?style=for-the-badge)

</div>

---

> **Interlock is a research and evaluation tool.** It does not make clinical
> decisions, is not a medical device, and must not be used to treat patients.

---

## Why

Two things are true at once.

**Agents are already acting.** They draft prescriptions, order tests, message
patients. Under the EU AI Act, software producing diagnostic or treatment
recommendations is high-risk, and Article 14 requires effective human oversight.
FDA's clinical-decision-support position turns on whether the clinician can
independently review the *basis* of a recommendation rather than relying on it.

**But naive oversight fails.** The known way clinical decision support dies is
volume — clinicians override the large majority of interaction alerts because
most are noise. A gateway that forwards every agent action to a doctor rebuilds
that failure on day one.

So the problem worth solving is not *"ask a human."* It is *"decide what is worth
asking a human about"* — and prove it with a citation.

## How it works

```
agent proposes  ->  normalize (RxCUI)  ->  rule checks  ->  triage  ->  verdict
                                                                          |
                          allow / review / block  <----------------------- +
                                    |
                          clinician decides  ->  append-only audit log
```

| Verdict | Meaning |
|---------|---------|
| `allow` | Nothing above policy threshold. The agent proceeds. |
| `review` | Held until a clinician decides. |
| `block` | Hard contraindication. The agent cannot proceed. |

Every finding carries **verbatim** label text with a resolvable source URL. Never
paraphrased, never model-generated. The database refuses to store a finding with
no evidence — that property is what lets a clinician review the label rather than
trust the model.

## Two design rules

**Interlock never stores PHI.** There is no patient table, and no name, DOB, MRN,
or free-text note column anywhere in the schema. A patient is a 64-character
salted hash the *caller* computes. Clinical context is used for the check and
discarded. This keeps an operator outside HIPAA covered-entity scope and makes
self-hosting a download rather than a compliance project.

**Suppression is never silent.** Findings below threshold are suppressed *and
counted* — the console shows how many, and the audit log records them.

## Quickstart

```bash
git clone https://github.com/meddadaek/interlock
cd interlock
python -m http.server 4173 --directory web
```

Open <http://localhost:4173> for the landing page, or `/console.html` for the
review console. No build step — static HTML, CSS, and vanilla JavaScript.

Database:

```bash
psql "$DATABASE_URL" -f db/001_schema.sql
python db/test_schema.py     # 13 safety checks, all should pass
```

No extensions required — `gen_random_uuid()` is core since PostgreSQL 13, and
case-insensitive email uses a `lower()` index rather than `citext`, so the schema
runs on a minimal or managed instance.

A single self-contained `demo.html` (console + mock data inlined, no server) is
produced by `python build_demo.py`.

## Where the knowledge comes from

NLM retired the RxNav Drug Interaction API — it returns 404. There is no free,
structured drug-interaction database. The knowledge exists as prose inside FDA
labels (the warfarin interactions section alone is ~6.5 KB of running text).
Building the structured layer out of that prose is the core technical work.

| Source | Use | Status |
|--------|-----|--------|
| RxNav / RxNorm | Drug name to RxCUI | live, keyless |
| openFDA labels | Interactions, contraindications, warnings | live, keyless |
| RxNav Interaction API | Structured pairs | **retired — 404** |

## Status

**Built and verified**

- [x] Infrastructure architecture and data model — [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- [x] Request/response contract — [`contracts/README.md`](contracts/README.md)
- [x] Review console rendering that contract
- [x] Landing and explanation page
- [x] Postgres schema — executes clean on a minimal instance
- [x] 13 database-level safety checks, all passing
- [x] Evidence quotes verified against live openFDA labels

**Not built yet**

- [ ] Label ingestion for the ~200 most-prescribed drugs
- [ ] Prose → structured claim extraction
- [ ] The check engine itself
- [ ] **The benchmark** — how often a frontier model proposes something a label flags
- [ ] Triage model (needs clinician labels)
- [ ] Gateway API, MCP server, authentication

The benchmark is the point. Nobody has published that number.

## Repository layout

```
docs/ARCHITECTURE.md     infrastructure design, data model, build order
contracts/README.md      the request/response contract
db/001_schema.sql        Postgres schema
db/test_schema.py        proves the schema enforces what it claims
web/index.html           landing and explanation
web/console.html         clinician review console
web/mock/queue.json      mock queue (synthetic patients, real label quotes)
build_demo.py            bundles the console into a single demo.html
```

## License

MIT.
