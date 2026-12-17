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
The pipeline emits a disposition label only; routing/escrow/FHIR artifacts are
out of scope here.

- **Why:** the model is a proposer, not an adjudicator. This also avoids the
  equity harm of withholding payment pending care completion (the conditional
  escrow design was rejected for that reason).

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
