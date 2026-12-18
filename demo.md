# Demo runbook

What to run, in what order, and what to point out. Every command is offline
except the optional live ablation.

## Setup (once)

```bash
cd fde-health-loop
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt   # pydantic v2
```

With `uv`: `uv venv && uv pip install -r requirements.txt`.

All commands below use `.venv/bin/python` so they do not depend on the shell
being activated.

## 1. The adjudication core (1 minute)

```bash
.venv/bin/python demo.py
```

Three recorded charts, one per interesting path:

- `diabetes_valid_high_acuity` - model and resolver agree; action `bill_as_active`.
- `malnutrition_hallucinated_quote` - the model invented a supporting quote;
  the span verifier marks it `not_found` and downgrades the verdict to
  `INSUFFICIENT`. Point at the bad-span rate (0.5) and the `route_to_cdi_query`
  action: the false-downcode path is blocked, and the false-upcode path is
  turned into a question instead of a payment.
- `ckd_transient_then_normalized` - the model called a 2023 code active; the
  eGFR resolver overrides state to `TRANSIENT_RESOLVED`, so the action is
  `do_not_bill_as_active` even though the verdict stays `SUPPORTED`. This is
  the case a single-encounter view gets wrong.

## 2. The HITL workbench (5 minutes)

```bash
.venv/bin/python hitl_app.py
```

Open http://127.0.0.1:8765. The model proposes, rules route, a person decides -
that is the whole pitch.

Suggested click path:

1. **`malnutrition_hallucinated_quote` (E43)** - open it. Show the red evidence
   span (`not_found`), the `cdi_restraint` route, and the CDI `Task` carrying
   the missing-evidence criteria. Expand the X12 278 block: the response is
   `HCR*A4` (pended), not a certification. Click **Send CDI query** with your
   name.
2. **`ckd_transient_then_normalized` (N18.3)** - show `TRANSIENT_RESOLVED` and
   `do_not_bill_as_active`. There is no payer artifact: an inactive condition is
   not billed as active. Click **Acknowledge**.
3. **`diabetes_valid_high_acuity` (E11.65)** - show the FHIR bundle. Expand
   `ClaimResponse`: `use=preauthorization` but tagged
   `simulated_payer_response`, and the note says a provider cannot grant
   authorization. Click **Approve pre-bill bundle**.
4. A new **Day-14 follow-up replay** item appears. Click **Follow-up missed**:
   the reserve escalates to care navigation, with no clawback and no patient
   billing. To show the other branch, reset and repeat:

   ```bash
   rm -f hitl_state.json   # reset the ledger
   ```

   then approve again and click **Follow-up completed**: the reserve is released
   and the loop closes.

The ledger is `hitl_state.json` (gitignored). It survives a restart and can be
deleted to reset the demo. The app binds to `127.0.0.1` and has no auth on
purpose - do not expose it.

## 3. The scorecard snapshot (2 minutes)

```bash
.venv/bin/python build_scorecard.py
```

Open `scorecard.html`. If `results/*.json` exist it adds the ablation tables and
the long-context scaling table; otherwise it renders the walkthrough only. Point
out the card marked **clinical accompaniment: not computed** - it is shown as a
gap, not filled with a proxy.

## 4. The ablation harness (optional, 3 minutes simulated)

```bash
.venv/bin/python run_ablation.py --repeats 3
```

The header says **SIMULATED** - the verdicts come from an error-injection double,
tokens are real. Do not quote these dispositions as model performance.

If `.env` has `MODEL_BASE_URL` / `MODEL_NAME` / `MODEL_API_KEY`:

```bash
.venv/bin/python run_ablation.py --live --repeats 3                  # costs tokens
.venv/bin/python run_ablation.py --live --repeats 3 --perturb order,sentence
.venv/bin/python run_ablation.py --live --context-sizes 1000,10000,50000,200000 \
    --long-context-mode hard_negative --arms full_record,retrieval_window --repeats 1
```

The last one is the contextmax question: accuracy versus prompt size under
padding designed to confuse retrieval. It is expensive; `results/` is gitignored.

## 5. Tests (30 seconds)

```bash
.venv/bin/python -m unittest discover -s tests -q
```

## What not to claim

- No accuracy figure: nine hand-written synthetic cases, one labeler, no dual
  adjudication, no confidence intervals.
- The payer response is simulated and tagged; no money moves.
- The reserve is a policy proposal, not payment withholding.
- Resolver and follow-up thresholds are placeholders, not clinical guidance.
- The HITL app is a local workbench, not a deployment (no auth, single user).
