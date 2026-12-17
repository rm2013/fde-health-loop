# FDE health-loop starter: adjudication IR, span verifier, deterministic resolvers

Artifact 1 of the four-module spec, built to run offline. It takes recorded model
output, verifies every quoted span against the source documents, recomputes
longitudinal state from structured observations where a mechanical definition
exists, and emits an illustrative action label.

## Project docs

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
python3 -m unittest -v tests.test_core
```

Requires pydantic v2. No network, no credentials, no PHI. All fixtures are
hand-written synthetic charts.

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
deterministic, irrelevant, dated documents until the prompt is roughly `TOKENS`
long:

```
python3 run_ablation.py --long-context 200000 --arms full_record,retrieval_window --repeats 1
```

The expansion (`ablation/longcontext.py`) preserves the original documents byte for
byte, keeps filler timestamps inside the original date range (so `as_of` and
resolver recency are unchanged), adds only observation codes no resolver reads, and
avoids every condition term in the gold set. The gold label therefore stays valid:
differences across arms come from context size, not a different case.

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


## Limits

Routing, FHIR artifact emission, and the day-14 replay (artifact 2) are not built.

Resolver thresholds are illustrative placeholders, not clinical guidance. Replace
them with your own criteria and validate them before any real use. `HttpModel` in
`healthloop/llm.py` is the only network path and is unexercised.
