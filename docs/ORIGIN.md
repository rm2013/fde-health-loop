# Origin of the project

This document records where the project's questions came from, so that later
questions about rationale can be traced back to the original reasoning rather
than reconstructed from memory.

## Primary source conversations

Two saved AI conversations (kept in `~/Downloads`, read Dec 2026):

| File | What it is |
|---|---|
| `ai_driven_healthcare_billing_challenges.html` | A chat-app conversation that starts with AI-driven billing friction and ends with the FDE example and the first ablation run. Contains the "health loop" framing and the design critique. |
| `google_healthcare_operatinal_challemges.html` | A Google AI Mode conversation on the same topic. Contains the published-source survey ("battle of the bots"), the AI-vs-human audit comparisons, the first FDE build plan, and the critique that reshaped it. |

Both are AI-generated conversations. Their citations are **leads, not verified
evidence**; see `SOURCES.md`.

## The chain of thought, in order

1. **Observation.** In healthcare billing, human billers historically missed
   codes. AI coding tools now read every note and capture far more codes, which
   looks like aggressive payout growth to payers.
2. **Payer response.** Payers push back with follow-up requests, downcoding, and
   denials - increasingly with their own AI agents. The documents describe this
   as an "AI arms race" or "battle of the bots".
3. **Question asked of the research.** Is any of this actually improving patient
   care and health? The documented answer was no: it mostly changes financial
   documentation and administrative speed. Coding intensity rose without a
   corresponding change in care delivered.
4. **Reframe: money loop vs health loop.** The billing loop ends at payment; a
   health loop would close only when follow-up care, labs, or pharmacy data
   confirm the patient actually improved. The health loop needs its own ledger
   and outcome measures, not dollars and codes.
5. **Why naive health-loop metrics fail.** Documentation-driven coding inflates
   claims-based quality measures independently of real quality (AHRQ,
   Massachusetts HPC), so the outcome variables must resist inflation -
   hard clinical outcomes, patient-reported measures, and falsification sets.
6. **FDE framing.** Build one narrow, runnable artifact: per-code clinical
   support adjudication over a patient's full longitudinal record, with the
   long-context pipeline measured against a retrieval pipeline. The identified
   gap: temporal attribution across encounters - is the condition active,
   transient, historical - which note-level support adjudication does not do.
7. **First architecture, then critique.** An initial FHIR/Synthea/escrow design
   was proposed. The critique found: MEAT is the wrong gate, FHIR authorization
   is modeled backwards, conditional escrow has an equity harm vector,
   determinism was asserted rather than achieved, there was no abstention state
   (the false-denial path), the test cases were circular, there was no retrieval
   baseline, and no patient outcome. Six fixes followed.
8. **What survived into this repo.** Four verdicts including abstention; span-
   verified evidence; MEAT carried but non-gating; longitudinal state derived
   deterministically; dispositions as the scored unit; a four-arm context
   ablation; explicit simulated-vs-live labeling.

## Who it is meant to be valuable for

- **CDI specialists and coders** - query triage instead of manual chart hunting.
- **Revenue cycle / compliance teams** - pre-bill accuracy, fewer denials and
  appeals, less audit exposure.
- **Payers / medical directors** - payment integrity and a defensible unit of
  review.
- **Patients** - indirectly, through fewer wrongful denials and less forgone
  care; no patient benefit has been measured by this project.

## What has *not* been established

- No accuracy claim. The gold set is nine hand-written cases with one labeler.
- No clinical-outcome claim. The health loop measures accompaniment, not health.
- No claim that long context helps: the first live ablation did not show it
  (see `FINDINGS.md`).
- Resolver thresholds are illustrative placeholders, not clinical guidance.
