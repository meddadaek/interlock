<div align="center">

# Interlock

### *The check between an AI agent and a patient.*

Open-source safety layer that intercepts clinical AI agent actions, checks them
against drug-label evidence, and escalates only what a clinician must actually decide.

**[Play the pharmacist](https://interlock-game.vercel.app/play/)**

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
discarded. Whether your own use falls under HIPAA is for you to
check.

**Suppression is never silent.** Findings below threshold are suppressed *and
counted* — the console shows how many, and the audit log records them.

## Quickstart

Python 3.11 or newer. Nothing to install, no key, no account.

```bash
git clone https://github.com/meddadaek/interlock
cd interlock
python engine/server.py                 # then open http://localhost:5310/play/
```

**The game:** an AI agent hands you 10 prescriptions. You allow, hold or block each
one, then see what the engine and the FDA label say.

From the command line:

```bash
python engine/check.py clarithromycin --taking simvastatin,metformin
```

```
BLOCK
  [contraindicated] clarithromycin + simvastatin
    "Concomitant administration of clarithromycin tablets with HMG-CoA reductase
     inhibitors (statins) ... (lovastatin or simvastatin) is contraindicated ..."
```

Tests:

```bash
python engine/test_extract.py           # 49 checks on reading labels
python tests/test_check.py              # 75 checks on verdicts, API and game
python db/test_schema.py                # 13 checks on the database (needs Postgres)
```

## Three bugs worth knowing about

**The wrong label.** The first FDA result for "lisinopril" was lisinopril +
hydrochlorothiazide, so one drug's contraindications were filed under the other.
Each drug now uses its own single-drug label, and combination labels are refused.

**"Minor" meant "I did not understand".** Sentences with no severity word were
graded minor and allowed. That let warfarin + fluconazole through, because the label
says "significant increase in prothrombin time" and no usual warning word. Those
sentences are now `ungraded` and held for a person.

**Labels name groups.** Warfarin's label warns about NSAIDs, not ibuprofen.
`engine/classes.py` maps the common groups. A group match can hold a prescription
but never block it.

## Limits

- No pharmacist or physician has reviewed the evidence. The 47 pairs that can block
  were each read against the label text, and the decisions are in
  `engine/reviews.json`.
- "Allow" means the labels we read name no interaction. It does not mean safe.
- It does not check dose, kidney or liver function, age, pregnancy or conditions.
- 30 textbook pairs are used as regression tests. They were used to improve the
  engine, so they are not an accuracy score.
- Of all pairs between the 223 usable drugs, 12.6% are held and 0.2% blocked. Whether that
  is the right amount of interruption has not been measured with clinicians.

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
- [x] FDA labels ingested for 225 drugs
- [x] Label prose turned into 3,238 drug pairs, every quote checked word for word
- [x] The check engine, its local API and the game

**Not built yet**

- [ ] Review of the evidence by a pharmacist
- [ ] Dose, kidney function, age and pregnancy checks
- [ ] **The benchmark** — how often a frontier model proposes something a label flags
- [ ] Triage model (needs clinician labels)
- [ ] Console connected to the engine, MCP server, authentication

The benchmark is the point, and it comes next.

## Repository layout

```
docs/ARCHITECTURE.md     infrastructure design, data model, build order
contracts/README.md      the request/response contract
engine/ingest.py         downloads FDA labels
engine/extract.py        label prose to evidence
engine/review.py         decisions on every "contraindicated" sentence
engine/check.py          the verdict
engine/server.py         local API and pages
api/                     the same API when hosted on Vercel
data/knowledge.json      the evidence the engine reads
web/play/                the game
db/001_schema.sql        Postgres schema
db/test_schema.py        proves the schema enforces what it claims
web/index.html           landing and explanation
web/console.html         clinician review console
web/mock/queue.json      mock queue (synthetic patients, real label quotes)
build_demo.py            bundles the console into a single demo.html
```

## License

MIT.
