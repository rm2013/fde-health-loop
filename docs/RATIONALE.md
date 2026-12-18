# Design rationale

Every load-bearing decision in this repo, why it was made, what was rejected,
and where it is enforced. Consult this before changing behavior that looks
arbitrary.

Guiding principle: **never trust the model where deterministic code can check.**
The model proposes; schema, span verification, resolvers, and disposition rules
dispose.

## Adjudication core

### 1. Four verdicts, not three
`SUPPORTED`, `CONTRADICTED`, `INSUFFICIENT`, `NO_EVIDENCE`.

- **Why:** `INSUFFICIENT` (record silent or ambiguous) is not `NO_EVIDENCE`
  (record affirmatively lacks the condition) and not `CONTRADICTED` (record
  affirms the opposite). Collapsing them turns a documentation gap into a false
  downcode.
- **Rejected:** a three-way verdict where "not documented" collapses into
  "unsubstantiated".
- **Enforced in:** `healthloop/schema.py` (`Verdict`), `healthloop/prompt.py`,
  `healthloop/dispositions.py` (`INSUFFICIENT` routes to a human query, never a
  removal).

### 2. Assertive verdicts require evidence spans
Schema validation rejects `SUPPORTED` or `CONTRADICTED` with no spans.

- **Why:** no span, no verdict. An assertion without a citation is exactly the
  behavior the pipeline exists to catch.
- **Enforced in:** `schema.py` `_assertive_verdicts_need_spans`.

### 3. Spans are verified against the named document
Matching happens on a normalized copy of the text (NFKC, folded quotes/dashes,
collapsed whitespace). Match kinds: `verbatim`, `normalized`,
`case_insensitive`, `not_found`, `unknown_doc`.

- **Why:** the model can invent quotes or attribute them to the wrong document.
  Normalization avoids punishing trivial formatting differences while still
  requiring the quote to exist.
- **Rejected:** fuzzy/semantic matching, because it would let paraphrases pass
  as quotes.
- **Enforced in:** `healthloop/verify.py`.

### 4. Per-role downgrade, not blanket downgrade
A bad span only downgrades when it removes the evidence the verdict depends on:
no verified supporting span for `SUPPORTED`, none contradicting for
`CONTRADICTED`, or verified support while claiming `NO_EVIDENCE`.

- **Why:** blanket downgrading lets one fabricated quote push a well-evidenced
  `CONTRADICTED` into the review queue, hiding model unreliability inside the
  abstention bucket and discarding valid restraint.
- **Rejected:** abstain on any bad quote.
- **Enforced in:** `verify.py` `apply_verification`.

### 5. Fabrications are flagged, not automatically fatal
`unverified_span_present` plus `hallucinated_span_rate` (share of spans that
failed verification).

- **Why:** the rate is a measurable quality signal per arm; it should not be
  silently converted into abstention.
- **Enforced in:** `verify.py`, scored in `ablation/runner.py`.

### 6. Resolvers override the model where a mechanical definition exists
eGFR series for CKD, A1c for diabetes. Override is logged as
`rule_state_overrides_model`; without enough data the model state stands as
`model_only`.

- **Why:** the model is bad at longitudinal arithmetic; code is not. But rules
  only win when they actually have data.
- **Rejected:** always trusting the model, or always trusting rules.
- **Enforced in:** `healthloop/resolvers.py` (`merge_state`).
- **Known limits:** thresholds are placeholders; the CKD resolver has no
  recency window; `_within` currently accepts future-dated observations (both
  flagged in review, not yet fixed).

### 7. Disposition, not verdict, is the scored unit
`action_for(verdict, state)` maps to `bill_as_active`,
`do_not_bill_as_active`, `hold_for_review`, `route_to_cdi_query`,
`prebill_removal_candidate`.

- **Why:** a code can be `SUPPORTED` and still wrong to bill because the
  condition resolved. Verdict accuracy alone would score the transient-CKD case
  as correct while the billable answer is wrong.
- **Enforced in:** `healthloop/dispositions.py`, `ablation/runner.py`.

### 8. MEAT is carried but never gates
Monitor/Evaluate/Assess/Treat booleans are recorded for CDI audit alignment
only.

- **Why:** MEAT is a risk-adjustment documentation convention, not official
  coding guidance. It is satisfied by a single element (even merely
  referencing a lab) and is applied per encounter, not across years. A MEAT
  boolean would pass a transient resolved condition.
- **Rejected:** using MEAT as the active/payout gate.
- **Enforced in:** `schema.py` (`MeatAudit`), `runner.py` (never consulted).

### 9. `clinical_accompaniment` is computed by the engine, not the model
It is deliberately absent from the model schema.

- **Why:** if the model that judges support also reports resource use, the
  accompaniment KPI grades its own homework.
- **Status:** planned for the engine; not yet implemented in this repo.

### 10. No model output directly moves money
The routing engine consumes the adjudicated label and emits FHIR artifacts plus a
reserve *record*; no money moves and no payer is contacted.

- **Why:** the model is a proposer, not an adjudicator. This also avoids the
  equity harm of withholding payment pending care completion (the conditional
  escrow design was rejected for that reason).
- **Enforced in:** `healthloop/routing.py`, `healthloop/replay.py`.

## Ablation harness

### 11. Four arms, including a distractor
`full_record`, `retrieval_window`, `single_note`, `distractor` (full record plus
length-matched irrelevant notes).

- **Why:** without the distractor, a full-record win cannot be distinguished
  from a length effect. Without the retrieval arm, the no-chunking premise is
  assumed rather than tested.
- **Enforced in:** `ablation/arms.py`.

### 12. Structured data is narrowed per arm
Observations/orders are filtered to the visible documents' date span (or ±30
days for `single_note`).

- **Why:** a retrieval pipeline can only fetch labs it knows to ask for;
  otherwise arms differ only in note text and not in what a real system sees.
- **Enforced in:** `arms.py` `_slice_structured`.

### 13. Agreement is measured two ways
Within-case percent agreement across repeats; Cohen's kappa across cases with
each repeat index as a rater.

- **Why:** a single case repeated three times cannot yield a meaningful kappa;
  kappa here measures stability of one system, not inter-rater reliability.
- **Caveat documented:** without perturbations, repeats send an identical
  prompt, so disagreement is provider nondeterminism, not clinical instability.
  `ablation/perturb.py` now provides seeded, content-preserving perturbations
  (`--perturb order,sentence`); truncation and paraphrase are still absent.
- **Enforced in:** `ablation/metrics.py` `agreement`, `ablation/perturb.py`.

### 14. Simulated results are labelled, never presented as performance
`ablation/simulate.py` is an error-injection double driven by *declared*
per-arm accuracy assumptions. Reports print SIMULATED and JSON carries
`"simulated": true`.

- **Why:** the harness must be exercisable with no endpoint and no PHI, without
  its output ever being mistaken for a measurement.
- **Rejected:** quietly mixing simulated and live rows.

### 19. Long-context padding has modes, and the default is the weakest
`filler` (admin noise), `hard_negative` (condition terms in non-assertive
contexts), `temporal_trap` (stale copied-forward assertions dated before the
record). `--context-sizes` repeats the whole ablation per size and prints a
scaling table.

- **Why:** padding with boilerplate only tests whether the model can ignore
  obvious noise; it cannot show whether carrying the record helps. Hard
  negatives make retrieval earn its keep, and temporal traps target the
  attribution failure the project exists for. A single size is one point on a
  curve - the slope is the actual signal.
- **Rejected:** treating a 200K filler run as evidence about 4M-context utility.
- **Enforced in:** `ablation/longcontext.py`, `run_ablation.py`,
  `tests/test_longcontext.py`.

## Routing, FHIR emission, and replay (artifact 2)

### 20. Payer authorization is simulated and tagged, never granted
The provider side emits a `ServiceRequest`; the `ClaimResponse` carries
`use=preauthorization` and a `preAuthRef` but is a local simulation tagged
`urn:healthloop:simulation|simulated_payer_response`.

- **Why:** authorization is a payer artifact (Claim + ClaimResponse with a
  `preAuthRef` quoted on the later claim). A provider cannot grant it, and a
  demo artifact that looks like it did is credibility loss the moment a payer
  medical director reads it.
- **Rejected:** "emit a pre-approved ServiceRequest so the patient never hits
  prior authorization" (from the source conversation).
- **Enforced in:** `healthloop/fhir.py`, `healthloop/routing.py`,
  `tests/test_engine.py`.

### 21. Restraint gate: insufficient or conflicting never downcodes or denies
`INSUFFICIENT` routes to a CDI `Task` carrying the missing evidence criteria;
`CONFLICTING`/held states route to human review. No payer artifact is emitted.

- **Why:** a documentation gap is not a denial, and an automatic downcode here
  is the false-denial path the whole project exists to avoid.
- **Enforced in:** `routing.py` (`cdi_restraint`, `human_review`).

### 22. Reserve is a policy proposal; non-completion escalates to navigation
The reserve record is labelled a provider-internal policy proposal with a legal
and prompt-pay caveat. At day 14, a matching event releases it; no event
escalates to SDOH/care-navigation outreach, with no clawback and no patient
billing.

- **Why:** withholding an adjudicated claim pending care completion is a
  contract term, not a rules-engine branch, and it punishes the patients least
  able to return. The non-completion branch is the interesting failure and is
  replayed explicitly.
- **Rejected:** conditional escrow; punitive patient billing.
- **Enforced in:** `routing.py`, `replay.py`, `demo_engine.py`.

### 23. FHIR artifacts are minimal, deterministic, and JSON-only
Resource ids are content hashes of (case, code, kind), so replay and tests can
reference the same artifact across runs.

- **Why:** deterministic ids make the emitted bundle reproducible and diffable;
  minimal valid-shaped R4 keeps the demo honest about being a subset profile,
  not a certified FHIR implementation.

### 24. Payer-facing emission includes X12 278 and C-CDA, not only FHIR
FHIR stays the canonical artifact, but payers adjudicate on X12 EDI and exchange
clinical documents as C-CDA, so the engine also emits a 278 review request with
a simulated response, and a CCD-shaped summary.

- **Why:** FHIR is the mandated API direction, not the prevalent payer runtime.
  A demo that stops at FHIR talks to the wrong interface. The 278 is emitted only
  where a payer review would exist - a code not being billed gets none.
- **Enforced in:** `healthloop/x12.py`, `healthloop/ccda.py`,
  `tests/test_interop.py`.

### 25. The scorecard is generated, offline, and shows only computed metrics
One self-contained HTML file from `build_scorecard.py`: inline CSS, no
JavaScript, no external assets. Missing metrics print as `n/a` or "not
computed", never as a proxy.

- **Why:** a demo page that fetches a CDN or quietly fills a KPI with a proxy is
  the failure mode this project exists to catch, and a medical director will ask
  where each number came from.
- **Enforced in:** `build_scorecard.py`, `tests/test_scorecard.py`.

### 26. Human actions are a state machine with a persisted ledger
The HITL workbench (`hitl_app.py`) exposes the routed queue over a local
stdlib HTTP server. Only human actions are persisted (`hitl_state.json`);
decisions are rebuilt deterministically at startup.

- **Why:** the interesting part of the loop is the human decision and its
  audit trail, not a mutable copy of the model output. Persisting actions only
  keeps the ledger honest and the restart story simple.
- **Rejected:** a hosted app with accounts and a database - needs credentials,
  network, and a deployment story that adds nothing to the demo.
- **Enforced in:** `healthloop/workflow.py`, `hitl_app.py`,
  `tests/test_workflow.py`.

## Rejected designs (from the source conversations)

| Rejected | Reason |
|---|---|
| MEAT as the active/payout gate | Weak, per-encounter, not official guidance |
| "Emit a pre-approved ServiceRequest" | Authorization is a payer artifact (`ClaimResponse` + `preAuthRef`); a provider cannot grant it |
| Conditional escrow of payment | It is a contract term needing legal review, and it punishes patients least able to return |
| Synthea as the accuracy dataset | Synthea emits SNOMED/RxNorm/LOINC, not ICD-10; ground truth would be your own crosswalk |
| Three verdicts | No abstention state reproduces the false-denial path |
| Model-reported accompaniment | Self-grading KPI |

## Known open items

- Future-dated observations pass the diabetes recency check (`resolvers._within`).
- Repeats are pooled as independent samples in the summary; no confidence
  intervals.
- Only content-preserving perturbations exist (`order`, `sentence`); truncation
  and paraphrase stability are not measured.
- FHIR artifacts are not validated against an R4 validator, and the follow-up
  protocol table is illustrative, not clinical guidance.
