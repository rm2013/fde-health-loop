# FDE health-loop starter: adjudication IR, span verifier, deterministic resolvers

Artifacts 1 and 2 of the four-module spec, built to run offline. They take
recorded model output, verify every quoted span against the source documents,
recompute longitudinal state from structured observations where a mechanical
definition exists, emit an illustrative action label, and route that label into
FHIR artifacts with a day-14 loop replay.

## Project docs

- `demo.md` - the demo runbook: what to run, in what order, and what to point
  out (core demo, HITL workbench, scorecard, optional live ablation).
- `docs/ORIGIN.md` - where the project's questions came from: the source
  conversations, the chain of thought, the audience, and what is not established.
- `docs/RATIONALE.md` - every load-bearing design decision: why, what was
  rejected, and where it is enforced.
- `docs/FINDINGS.md` - measured live ablation results, per-case breakdown,
  caveats, and what would change the conclusion.
- `docs/SOURCES.md` - the publications cited in the origin documents, grouped by
  claim (unverified leads; confirm before citing).

## Run

```
cd fde-health-loop
python3 demo.py
python3 demo.py --json
python3 demo_engine.py
python3 -m unittest -v tests.test_core
python3 -m unittest -v tests.test_engine
```

Requires pydantic v2. No network, no credentials, no PHI. All fixtures are
hand-written synthetic charts.

For a guided walkthrough - core demo, HITL workbench, scorecard, optional live
ablation - see [`demo.md`](demo.md).

## What is actually enforced

1. Schema refuses `SUPPORTED` or `CONTRADICTED` with no evidence spans.
2. Every span is checked against the named document on a normalized copy of the
   text (NFKC, folded quotes and dashes, collapsed whitespace). Match kinds are
   `verbatim`, `normalized`, `case_insensitive`, `not_found`, `unknown_doc`.
3. A verdict is downgraded to `INSUFFICIENT` only when verification removes the
   evidence that verdict depends on: no verified supporting span for `SUPPORTED`,
   no verified contradicting span for `CONTRADICTED`, or a verified supporting
   span while claiming `NO_EVIDENCE`.
4. Fabricated spans that do not undermine the verdict are kept as a flag plus a
   `hallucinated_span_rate`, not as an automatic abstention.
5. Where a resolver has enough structured data, its longitudinal state overrides
   the model state and the disagreement is logged as `rule_state_overrides_model`.

## Three deviations from the pasted spec, and why

- Blanket downgrade on any bad quote was replaced by per-role downgrade. The
  original rule would let one fabricated quote push a well-evidenced
  `CONTRADICTED` judgement into the review queue, which hides model unreliability
  inside the abstention bucket and throws away valid restraint.
- `clinical_accompaniment` was removed from the model schema. It has to be
  computed by the engine from structured orders, labs, and fills. If the model
  that judges support also reports resource use, the accompaniment KPI grades its
  own homework.
- `meat_audit` is carried but never gates anything. MEAT is satisfied by a single
  element and is not official coding guidance, so it cannot establish that a
  condition is true or active.

## What the demo shows

- `diabetes_valid_high_acuity`: model and resolver agree, action is `bill_as_active`.
- `malnutrition_hallucinated_quote`: model invented a supporting quote, verifier
  downgrades to `INSUFFICIENT`, action becomes `route_to_cdi_query`, bad span rate
  0.5. This is the false-downcode path being blocked.
- `ckd_transient_then_normalized`: the model called a 2023 code active and never
  cited the 2026 note showing normalization. The eGFR resolver overrides state to
  `TRANSIENT_RESOLVED`, so the action is `do_not_bill_as_active` even though the
  verdict remains `SUPPORTED`. This is the case a single-encounter view gets wrong.

## Artifact 2: routing, FHIR emission, day-14 replay

```
python3 demo_engine.py
python3 demo_engine.py --json
python3 -m unittest -v tests.test_engine
```

`healthloop/routing.py` turns one adjudicated code into a fixed set of
artifacts, with no model in the decision:

- **billable and active** -> provider `ServiceRequest`, a *simulated* payer
  `ClaimResponse` (`use=preauthorization` with a `preAuthRef`), a follow-up
  `CarePlan`, and a care-coordinator `Task`, plus a provider-internal reserve
  record.
- **insufficient or conflicting** -> a CDI `Task` carrying the missing evidence
  criteria. Never a downcode, never a denial.
- **contradicted or no evidence** -> a pre-bill removal / quarantine `Task` with
  the longitudinal timestamps of the cited documents.
- **supported but resolved/historical** -> a documentation `Task`; not billed as
  active.
- **any other held state** -> a human review `Task`.

`healthloop/replay.py` replays day 14 for the billable case. A matching FHIR
`Observation` or `MedicationDispense` releases the reserve and closes the loop.
No event escalates to care-navigation / SDOH outreach: the reserve is not
clawed back and the patient is not billed.

Two boundaries matter:

- The `ClaimResponse` is a local simulation, tagged
  `urn:healthloop:simulation|simulated_payer_response`. A provider cannot grant
  prior authorization; real authorization is a payer artifact (CRD/DTR, then a
  `preAuthRef` quoted on the claim).
- The reserve is a policy proposal, not payment withholding. A real withhold is
  a payer-provider contract term that needs legal and prompt-pay review, and it
  harms the patients least able to complete follow-up - which is why the
  non-completion branch escalates to navigation instead.

Follow-up protocols in `routing.py` are illustrative placeholders, not clinical
guidance, same as the resolver thresholds.

Emission is layered on one IR: `healthloop/fhir.py` (FHIR R4 resources),
`healthloop/x12.py` (an X12 278 review request plus a simulated response - the
format payers actually adjudicate on), and `healthloop/ccda.py` (a CCD-shaped
XML summary, the document format that travels in chart-review and prior-auth
packets). A code that is not being billed emits no 278, because there is no
prior-authorization submission to make.

## Artifact 3: ablation runner

```
python3 run_ablation.py --repeats 3
python3 run_ablation.py --repeats 3 --arms full_record,single_note --out results/x.json
python3 run_ablation.py --repeats 3 --perturb order,sentence
MODEL_BASE_URL=... MODEL_API_KEY=... python3 run_ablation.py --live --repeats 3
python3 -m unittest -v tests.test_ablation
```

Four arms, defined in `ablation/arms.py`:

- `full_record`: every document, every observation and order.
- `retrieval_window`: top 3 lexical chunks, structured data inside their date span.
- `single_note`: the single best-scoring document, structured data within 30 days.
- `distractor`: full record plus length-matched irrelevant documents. This is the
  arm that separates "more context" from "relevant context"; without it a
  full-record win cannot be distinguished from a length effect.

Structured data is narrowed per arm on purpose. A retrieval pipeline can only fetch
labs it knows to ask for, so filtering observations by the visible document span is
the realistic behaviour, and it is what makes the arms differ on disposition rather
than only on verdict.

### Exercising the large-context scenario

The gold charts are tiny (the largest payload is under 1K tokens), so `full_record`
barely exercises a 4M-token window. `--long-context TOKENS` pads every case with
deterministic, dated documents until the prompt is roughly `TOKENS` long, and
`--long-context-mode` selects what the padding is:

- `filler` (default) - neutral administrative noise. The weakest test: it asks
  whether size alone hurts, not whether context helps.
- `hard_negative` - notes that mention the case's condition terms in
  non-assertive contexts (education, family history, prior-auth paperwork,
  problem-list maintenance, screening questions, billing edits). Lexically
  confusable with evidence, but never evidence for this patient.
- `temporal_trap` - stale, explicitly unreassessed assertions ("copied forward
  from 2023", "archived referral"), dated before the record. A careful model
  treats them as history; a sloppy one treats them as current.

```
python3 run_ablation.py --long-context 200000 --long-context-mode hard_negative \
    --arms full_record,retrieval_window --repeats 1
```

To see a scaling curve instead of one point, pass several sizes; the whole
ablation runs once per size and a summary table is printed at the end:

```
python3 run_ablation.py --context-sizes 1000,10000,50000,200000 \
    --arms full_record,retrieval_window --repeats 1
```

The expansion (`ablation/longcontext.py`) preserves the original documents byte for
byte, never dates padding after the last original document (so `as_of` and
resolver recency are unchanged), and adds only observation codes no resolver
reads. `filler` avoids every condition term in the gold set; the other modes use
them on purpose, in non-assertive or stale frames. The gold label therefore
stays valid: differences across arms come from context size and difficulty, not
a different case. Padding is still synthetic - it is not a substitute for real
multi-year records.

### What is scored

Disposition, not verdict. A code can be `SUPPORTED` by the record and still be wrong
to bill, because the condition resolved. `healthloop/dispositions.py` maps verdict
plus longitudinal state to an action, and the runner scores that. Verdict accuracy
alone would score the transient-CKD case as correct while the billable disposition
is wrong.

Per arm the runner reports: disposition accuracy, bill-as-active precision and false
active rate, abstention rate, verifier downgrade rate, mean hallucinated span rate,
schema error rate, mean input tokens, mean latency, mean cost when prices are set,
and run-to-run agreement on verdict and disposition.

Agreement is reported two ways. Percent agreement is computed within a case across
repeats. Kappa is computed across cases, with each repeat index acting as one rater
over the case set, because a single case repeated three times cannot produce a
meaningful kappa. It measures stability of one system, not inter-adjudicator
reliability.

### Perturbation-based stability

By default every repeat re-sends an identical prompt, so disagreement across
repeats is provider nondeterminism. `--perturb order,sentence` makes repeat 0 the
baseline and re-presents the same content on later repeats: documents reordered
and/or sentences shuffled inside each document (`ablation/perturb.py`, seeded per
case/arm/repeat so runs are reproducible and every arm sees the same draw).
Agreement and kappa then measure robustness to presentation instead of sampling
noise. Only content-preserving perturbations are implemented: truncation would
delete evidence and paraphrase would need a model, so both are left out.

### Simulated versus real

`ablation/simulate.py` is an error-injection test double. It generates verdicts from
the gold label plus declared per-arm error rates in that file. The report header
says SIMULATED and the JSON carries `"simulated": true`.

Token counts are not simulated. They are computed from the actual payload for each
arm, so the cost gradient across arms is real even in simulated mode. Latency is
wall-clock and is meaningless under the double.

Do not quote simulated dispositions as model performance. They exercise the
pipeline, the verifier, the resolvers, and the metrics. When `MODEL_BASE_URL` is
set, `HttpModel` is used and the double is not touched.

### Live runs

Two live paths, both scored by the same code as the double:

- `python3 run_ablation.py --model gpt_5_4 --repeats 3` sends the built messages
  through the platform model API with a strict JSON schema for the judgement.
  Provider refusals, truncations, and transport errors are recorded per cell as
  `error_kind="provider"` and counted in `provider_error_rate`; they no longer abort
  the remaining cells. This path needs model credits available to the session.
- `MODEL_BASE_URL=... MODEL_NAME=... MODEL_API_KEY=... python3 run_ablation.py --live`
  posts to any OpenAI-compatible endpoint, which is the slot for the 4M-context
  deployment.

Result files record the model id - `--model` in platform mode, `MODEL_NAME` in
`--live` mode - so a run stays identifiable after the fact.

### Credentials from .env

Copy `.env.example` to `.env` and fill in `MODEL_BASE_URL`, `MODEL_NAME`, and
`MODEL_API_KEY` (plus optional `MODEL_TIMEOUT_SECONDS` and the price variables).
`load_dotenv()` in `healthloop/llm.py` reads it at startup for both `HttpModel`
and `run_ablation.py`. Real environment variables take precedence over the file,
so shell exports still win. `.env` is gitignored; never commit a key.

Every mode sends the prompt contract in `healthloop/prompt.py` (version 0.3.0), so
arms differ only in the context they carry. Earlier simulated numbers were produced
before the runner used that contract and are not comparable to current ones; the
fixed prompt adds roughly 350 input tokens per claim, which is why per-arm token
totals now sit in the 450 to 650 range on these small synthetic charts.

One caveat that matters for reading agreement: without `--perturb`, the prompt for
each repeat is identical. Under default sampling, repeat disagreement therefore
reflects provider nondeterminism, not clinical instability. With
`--perturb order,sentence` repeats become presentation perturbations and
agreement is a robustness measure. Truncation and paraphrase perturbations are
not implemented (see above).

`python3 compare_ablation.py a.json b.json` prints per-arm metrics for two runs with
deltas, then the (case, arm) cells whose disposition differs. It refuses runs with
different repeats or arm sets.

### Limits of the gold set

Nine hand-written charts, one label per code, no dual adjudication. It is a smoke
set, not a validation set. Before this produces anything citable you need: more
cases per class, two independent adjudicators plus a reconciliation step, and a
reported kappa for the adjudication itself. Prevalence matters too. Bill-as-active
precision computed on this mix is not transportable; recompute at the prevalence of
the code population you intend to run on.


## HITL workbench (module 4)

```
python3 hitl_app.py                      # http://127.0.0.1:8765
python3 hitl_app.py --port 9000 --state /tmp/opencode/hitl_state.json
python3 -m unittest -v tests.test_workflow
```

A local human-in-the-loop app, stdlib only (`ThreadingHTTPServer` plus a
vanilla-JS frontend in `web/`): the model proposes, deterministic rules route,
and a person decides. Each routed code becomes a work item with route-specific
actions - approve a pre-bill bundle, send a CDI query, approve a removal,
acknowledge an inactive condition. Approving a billable bundle opens a day-14
item where the reviewer replays the follow-up window: completed releases the
reserve and closes the loop, missed escalates to care navigation with no
clawback and no patient billing. Reviewer, note, timestamp, and outcome are
written to a local JSON ledger, so the queue survives a restart.

Start the server, then open http://127.0.0.1:8765 in a browser. In the workbench:

1. Pick an item from the queue on the left.
2. Review the evidence spans, the FHIR artifacts, and the X12 278 / C-CDA
   exports.
3. Record a decision with a reviewer name and an optional note.
4. For an approved billable bundle, replay day 14 from the new queue item:
   follow-up completed releases the reserve; missed escalates to navigation.

The ledger lives in `hitl_state.json` (gitignored) - delete it to reset the
demo. `--host 0.0.0.0` exposes the app beyond localhost; don't do that with real
data. The server has no auth, by design: it is a local demo, not a deployment.

## Demo scorecard (module 4, static snapshot)

```
python3 build_scorecard.py
python3 build_scorecard.py --results results/a.json,results/b.json --out demo.html
```

`build_scorecard.py` renders one self-contained HTML page - inline CSS, no
JavaScript, no external assets. It has two halves: the three fixtures through
adjudication, routing and both day-14 branches as case cards with expandable
FHIR, X12 278, and C-CDA artifacts; then arm-by-metric tables for every loaded
result file, plus the long-context scaling table when sweep files are present.
It reads `results/*.json` only if they exist, so a fresh clone still renders the
walkthrough half. The page states its limits: synthetic data, no accuracy claim,
the `ClaimResponse` is a simulation, and clinical accompaniment is shown as "not
computed" rather than filled with a proxy.

## Limits

The routing engine is provider-side and simulated at the payer boundary: no
real authorization, claim submission, or payment is performed. The FHIR
resources are minimal valid-shaped R4, not a full implementation, and have not
been validated against an R4 validator or a payer system. The day-14 replay is a
local scenario, not a live claims feed.

Resolver thresholds are illustrative placeholders, not clinical guidance. Replace
them with your own criteria and validate them before any real use. `HttpModel` in
`healthloop/llm.py` is the only network path.
