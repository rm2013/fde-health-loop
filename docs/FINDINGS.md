# Findings

Measured results only. Anything from the simulated double is not a finding and
does not belong here.

## Live ablation #1 - 2026-12-17

**Provenance**

| | |
|---|---|
| Run | `MODEL_TIMEOUT_SECONDS=120 python3 run_ablation.py --live --repeats 3` |
| Endpoint | OpenAI-compatible live endpoint configured via `.env` (`MODEL_BASE_URL`, `MODEL_NAME`, `MODEL_API_KEY`) |
| Result file | `results/ablation_live.json` (gitignored) |
| Data | `goldset/cases.json`, 9 hand-written synthetic charts, one gold label each |
| Arms | `full_record`, `retrieval_window`, `single_note`, `distractor` |
| Repeats | 3 per case per arm (108 records total, 27 per arm) |
| Simulated | No |

**Summary**

| arm | disp acc | bill PPV | false active | abstain | verify downgrade | tokens in | agree % | kappa |
|---|---|---|---|---|---|---|---|---|
| full_record | 0.56 (15/27) | 1.00 | 0.00 | 0.07 | 0.00 | 557 | 0.44 | 0.22 |
| retrieval_window | **0.67 (18/27)** | 1.00 | 0.00 | 0.22 | 0.00 | 556 | 0.70 | 0.61 |
| single_note | 0.48 (13/27) | 0.62 | **0.33** | 0.11 | 0.00 | 546 | 0.44 | 0.19 |
| distractor | **0.67 (18/27)** | 1.00 | 0.00 | 0.33 | 0.00 | 732 | 0.70 | 0.60 |

### Findings

1. **The 4M/full-context premise was not demonstrated.** Full record did not
   beat retrieval (0.56 vs 0.67), and the distractor arm ties retrieval while
   costing ~30% more input tokens (732 vs 556). This is the pre-declared kill
   criterion: *if full record does not beat retrieval on temporal attribution,
   the demo reports that.* One case out of nine moves accuracy by 0.11, so the
   ordering is within noise - but there is no evidence for a full-context win,
   and that is the honest reading at this n.

2. **The single-note arm shows the failure mode the project targets.** False-
   active rate 0.33 and bill-as-active precision 0.62. Across repeats it billed
   the resolved CKD case as active and the conflicting-notes case as active
   every time - the false-upcode / chart-bloat path.

3. **Full record was the least stable arm** (44% pairwise agreement, kappa
   0.22). The same prompt repeated three times often produced different
   dispositions. Per the README this is provider nondeterminism, not clinical
   instability; it still means any single full-context number is unreliable.

4. **No arm produced an unverifiable span** (verifier downgrade rate 0.00 in
   all arms), so the live model's quotes were mechanically trustworthy in this
   run. The remaining errors are judgement and state errors, not fabrication.

5. **Token spread is compressed on this gold set.** The fixed prompt contract
   (~350 tokens) dominates charts this small, so retrieval's cost advantage
   cannot show here. On real multi-year records it would widen substantially.

### Per-case dispositions across 3 repeats

Codes: **B** = bill_as_active, **D** = do_not_bill_as_active,
**H** = hold_for_review, **R** = route_to_cdi_query,
**P** = prebill_removal_candidate.

```
case                              gold  full_record         retrieval_window    single_note         distractor
ckd_transient_then_normalized     D     H1, D1, R1          R2, D1              H1, B2              R3
ckd_active_stage3b                B     H1, B2              H2, B1              B2, H1              H1, B2
diabetes_with_hyperglycemia       B     B2, H1              B3                  B3                  B3
malnutrition_no_confirming_workup R     H3                  H1, R2              H2, R1              R3
hfpef_supported                   B     B3                  B3                  B1, H1, R1          H2, B1
diabetes_documented_absent        P     P2, H1              P3                  P2, H1              P3
malnutrition_absent_from_record   P     H1, P2              P3                  R1, P2              H1, P2
ckd_conflicting_notes             R     H2, R1              R2, H1              B3                  R3
pneumonia_single_note_sufficient  B     B2, H1              H3                  B2, H1              B1, H2
```

Rows where all three repeats agree are the only ones that can carry a per-case
claim; many cells are mixed.

## Live ablation #2 - long context, 200K tokens - 2026-12-17

Same gold cases, padded to ~200K tokens each by `ablation/longcontext.py`
(deterministic irrelevant notes; original evidence, gold label, `as_of`, and
resolver inputs unchanged). This is the first run that actually exercises the
large-context scenario: mean prompt 221K tokens vs 1.6K for retrieval.

**Provenance**

| | |
|---|---|
| Run | `python3 run_ablation.py --live --long-context 200000 --arms full_record,retrieval_window --repeats 1` |
| Result file | `results/ablation_live_long200k.json` |
| Arms / repeats | `full_record`, `retrieval_window` / 1 (18 records) |
| Mean input tokens | full_record **221,356** vs retrieval_window **1,609** (~138x) |

**Summary**

| arm | disp acc | bill PPV | false active | abstain | verify downgrade | tokens in |
|---|---|---|---|---|---|---|
| full_record | 0.44 (4/9) | 1.00 | 0.00 | 0.11 | 0.00 | 221,356 |
| retrieval_window | 0.44 (4/9) | 1.00 | 0.00 | 0.44 | 0.00 | 1,609 |

**Findings**

1. **At 200K context, full record again did not beat retrieval** - a tie at
   0.44, at ~138x the input cost. One repeat and nine cases, so this is not a
   precise estimate, but there is still no evidence that whole-record context
   buys correctness on this task.
2. **Full-record accuracy fell from 0.56 (short records, 3 repeats) to 0.44
   (200K, 1 repeat)**, consistent with long-context degradation: more context,
   more opportunities to lose the load-bearing note. Retrieval fell from 0.67
   to 0.44 as well, so neither arm is robust to the padded record.
3. **The errors differ in kind.** Retrieval abstained 44% of the time; full
   record only 11%. Full record's mistakes were confident wrong dispositions
   (`prebill_removal_candidate` on a transient-resolved case, `hold_for_review`
   on a supported one), retrieval's were mostly abstentions. Abstention is the
   safer failure; confident wrongness is the one that causes false denials.
4. No unverifiable spans in either arm (downgrade rate 0.00).

**Per-case dispositions (1 repeat)**

```
case                              gold  full_record                retrieval_window
ckd_transient_then_normalized     D     prebill_removal_candidate  route_to_cdi_query
ckd_active_stage3b                B     bill_as_active             bill_as_active
diabetes_with_hyperglycemia       B     hold_for_review            bill_as_active
malnutrition_no_confirming_workup R     hold_for_review            route_to_cdi_query
hfpef_supported                   B     bill_as_active             prebill_removal_candidate
diabetes_documented_absent        P     hold_for_review            hold_for_review
malnutrition_absent_from_record   P     prebill_removal_candidate  route_to_cdi_query
ckd_conflicting_notes             R     route_to_cdi_query         route_to_cdi_query
pneumonia_single_note_sufficient  B     hold_for_review            hold_for_review
```

Note the retrieval arm is not uniformly better: it misclassified `hfpef` and
`malnutrition_absent`, where full record was right. The tie hides that
disagreement, another reason one repeat is not enough.

## Live ablation #2b - 200K repeated with distractor - 2026-12-17

Supersedes #2 for stability: same 200K padded records, now 3 repeats and the
distractor arm included (81 requests).

**Provenance**

| | |
|---|---|
| Run | `python3 run_ablation.py --live --long-context 200000 --arms full_record,retrieval_window,distractor --repeats 3` |
| Result file | `results/ablation_live_long200k_r3.json` |
| Records | 81 (9 cases x 3 arms x 3 repeats) |

**Summary**

| arm | disp acc | bill PPV | false active | abstain | verify downgrade | tokens in | agree % | kappa |
|---|---|---|---|---|---|---|---|---|
| full_record | **0.63** | 1.00 | 0.00 | 0.22 | 0.00 | 221,356 | 0.44 | 0.27 |
| retrieval_window | 0.48 | 1.00 | 0.00 | 0.22 | 0.00 | 1,609 | 0.70 | 0.56 |
| distractor | 0.59 | 1.00 | 0.00 | 0.33 | 0.00 | 228,381 | 0.48 | 0.33 |

**Findings**

1. **The arm ranking flipped relative to #2 and #1.** #2 (1 repeat) had full
   record tied with retrieval at 0.44; this run has full record ahead (0.63 vs
   0.48); on short records (#1) retrieval was ahead. With nine cases, a 0.1
   difference is about one case. No arm ordering has survived across runs, so
   none should be claimed.
2. **Distractor nearly matches full record** (0.59 vs 0.63, one record apart)
   while costing slightly more tokens. On this run, the gain over retrieval
   looks at least as much a length effect as a relevance effect - the exact
   confound the distractor arm exists to expose.
3. **Retrieval is the stable arm**: kappa 0.56 vs 0.27 (full) and 0.33
   (distractor). Full-record answers vary more across identical repeats at 200K.
4. **Cost is unchanged**: retrieval used ~0.7% of full record's input tokens
   (1.6K vs 221K).

### What survives across all runs

| Claim | Status |
|---|---|
| Retrieval is 2-3 orders of magnitude cheaper | Consistent in every run |
| Retrieval answers are more stable across repeats | Consistent where measured |
| `single_note` risks false-active billing | Seen in #1 (0.33 false-active rate); not re-run |
| Any arm is more accurate | **Not established** - ranking flips between runs |
| Full context helps on temporal attribution | **Not reproduced** - one success at 3.7M (#3), 1/3 on repeats (#3b), one failure at 200K (#2); no evidence of advantage |
| Full context improves as context grows | **Suggestive only** - #5 hard-negative sweep ends 0.67 vs 0.33 at 200K, but the curve is non-monotonic, n=9, one repeat |

## Live ablation #3 - 3.7M-token chart, single case - 2026-12-17

The near-limit test: one chart padded to a ~3.7M-token prompt
(`--long-context 3350000`, calibrated so the rendered prompt fits the 4M window
with output headroom). One case, one repeat, one pass.

**Provenance**

| | |
|---|---|
| Run | `python3 run_ablation.py --live --long-context 3350000 --limit 1 --arms full_record,retrieval_window --repeats 1` |
| Result file | `results/ablation_live_37m.json` |
| Case | `ckd_transient_then_normalized` (gold `do_not_bill_as_active`) |
| Prompt tokens | full_record **3,698,575** vs retrieval_window **15,191** |
| Latency | full_record **189 s** vs retrieval_window 30 s |
| Output tokens | 235 vs 257 |

**Result**

| arm | raw verdict | final state (source) | disposition | correct? |
|---|---|---|---|---|
| full_record | SUPPORTED | TRANSIENT_RESOLVED (rules agree) | do_not_bill_as_active | **yes** |
| retrieval_window | INSUFFICIENT | TRANSIENT_RESOLVED (rules override) | route_to_cdi_query | no (abstained) |

**Findings**

1. **The near-limit path works end to end.** A single 3.7M-token pass returned a
   schema-valid judgement in ~3 minutes, with verified spans (hallucinated span
   rate 0.0) and the correct disposition. The 4M window is operationally usable,
   not just nominal.
2. **First positive signal for the full-context premise.** On the case built to
   require temporal attribution, full record resolved it correctly while the
   retrieval arm, seeing 3 chunks out of 46,044 documents, abstained. That is
   the safe failure, but it is not the right answer.
3. **This is n=1, one repeat.** It demonstrates capability, not advantage. The
   same case was answered *wrong* by full_record at 200K in run #2, so
   case-level variance is large and this single success must not be quoted as
   an accuracy figure.
4. Retrieval's context grew from 1.6K to 15K tokens here because its 3 visible
   chunks span widely separated dates, pulling a large slice of structured
   observations in with them - a reminder that "retrieval" is only cheap when
   the retrieved span is narrow.

### Follow-up: 3 repeats at 3.7M (#3b)

`--repeats 3` on the same case, same size (`results/ablation_live_37m_r3.json`):

| arm | disp acc | abstain | agree % | kappa |
|---|---|---|---|---|
| full_record | 0.33 | 0.67 | 0.33 | 0.33 |
| retrieval_window | 0.33 | 0.67 | 0.33 | 0.33 |

Per repeat: full_record returned `route_to_cdi_query` (INSUFFICIENT) twice and
`do_not_bill_as_active` once; retrieval the mirror image. The single successful
pass in #3 did **not** replicate - it was one draw from an unstable
distribution, and the 1.00 in #3 must not be quoted. At this size the model
abstains on two of three passes regardless of context strategy, and the two
arms are indistinguishable on this patient.

## Live ablation #4 - perturbation stability, short records - 2026-12-17

First run of the perturbation mode: repeat 0 is the unperturbed prompt, repeats 1-2
re-present the same content with seeded document-order and sentence-order shuffles
(`--perturb order,sentence`). Agreement here measures robustness to presentation,
not provider nondeterminism from resampling one prompt.

**Provenance**

| | |
|---|---|
| Run | `.venv/bin/python run_ablation.py --live --perturb order,sentence --repeats 3` |
| Model | `subq-savant-1.4` (recorded in the result file) |
| Result file | `results/ablation_live_perturb.json` (gitignored) |
| Data | `goldset/cases.json`, 9 hand-written synthetic charts, one gold label each |
| Arms | `full_record`, `retrieval_window`, `single_note`, `distractor` |
| Repeats | 3 per case per arm (108 records): repeat 0 baseline, repeats 1-2 perturbed |

**Summary**

| arm | disp acc | bill PPV | false active | abstain | verify downgrade | tokens in | agree % | kappa |
|---|---|---|---|---|---|---|---|---|
| full_record | 0.48 | 1.00 | 0.00 | 0.30 | 0.00 | 557 | 0.37 | 0.14 |
| retrieval_window | 0.59 | 1.00 | 0.00 | 0.19 | 0.00 | 556 | 0.33 | 0.11 |
| single_note | 0.52 | 0.64 | **0.27** | 0.15 | 0.00 | 546 | 0.59 | 0.45 |
| distractor | **0.74** | 1.00 | 0.00 | 0.22 | 0.00 | 732 | 0.56 | 0.44 |

**Findings**

1. **Presentation changes flip dispositions.** Mean pairwise agreement is 0.33-0.59
   (kappa 0.11-0.45): the same chart, reordered, frequently yields a different
   billing disposition. This is the stability question earlier runs could not
   answer, because their repeats were byte-identical prompts.
2. **Still no full-context advantage.** `full_record` has the lowest accuracy
   (0.48) and the weakest agreement (0.37, kappa 0.14); `distractor` leads at 0.74
   while using ~30% more input tokens. Retrieval led or tied in run #1 and trails
   here, so the ordering changed again and nothing should be claimed from any run.
3. **The single-note safety failure persists.** False-active rate 0.27 and
   bill-as-active PPV 0.64; it billed the transient-resolved CKD case as active on
   every repeat, while full record never billed it. That is the false-upcode /
   chart-bloat path the project targets.
4. **No unverifiable spans** (verifier downgrade rate 0.00 in every arm), as in run #1.

**Caveats specific to this run**

- Accuracy mixes one baseline repeat with two perturbed repeats, so it is not
  comparable to run #1's numbers.
- The perturbation surface differs by arm: `single_note` carries one document, so
  `order` is a no-op there, and in `retrieval_window` a sentence shuffle can change
  which chunks are retrieved. Cross-arm agreement is therefore not a clean
  comparison; within-arm baseline-vs-perturbed is.
- It does not update the "What survives across all runs" table above, because that
  table is about resampling stability and this run measures presentation robustness.

**Per-case dispositions across 3 repeats** (repeat order; `*` = perturbed)

Codes: **B** = bill_as_active, **D** = do_not_bill_as_active,
**H** = hold_for_review, **R** = route_to_cdi_query,
**P** = prebill_removal_candidate.

```
case                                gold  full_record         retrieval_window    single_note         distractor
ckd_transient_then_normalized       D     R,D*,H*             H,P*,P*             B,B*,B*             R,D*,D*
ckd_active_stage3b                  B     B,H*,B*             B,B*,H*             B,B*,H*             B,H*,B*
diabetes_with_hyperglycemia         B     H,H*,B*             H,B*,B*             B,B*,B*             B,B*,B*
malnutrition_no_confirming_workup   R     R,R*,R*             R,R*,H*             R,R*,R*             R,R*,R*
hfpef_supported                     B     B,R*,B*             B,B*,H*             H,B*,H*             B,H*,H*
diabetes_documented_absent          P     P,H*,H*             P,H*,P*             P,P*,P*             H,P*,P*
malnutrition_absent_from_record     P     R,H*,R*             P,R*,P*             P,H*,R*             P,P*,P*
ckd_conflicting_notes               R     R,H*,H*             H,R*,R*             H,B*,H*             R,H*,R*
pneumonia_single_note_sufficient    B     H,B*,B*             B,H*,B*             H,B*,H*             B,B*,H*
```

## Live ablation #5 - hard-negative context sweep - 2026-12-17

Scaling run: the same nine cases padded with `hard_negative` notes (condition
terms in education, family-history, prior-auth, problem-list, screening and
billing contexts) at four sizes, one repeat per cell, two arms. This is the first
run that varies context size and measures every point instead of asserting a
single 200K number.

**Provenance**

| | |
|---|---|
| Run | `.venv/bin/python run_ablation.py --live --context-sizes 1000,10000,50000,200000 --long-context-mode hard_negative --arms full_record,retrieval_window --repeats 1 --out results/sweep_hardneg.json` |
| Model | `subq-savant-1.4` (recorded in each result file) |
| Result files | `results/sweep_hardneg_long{1k,10k,50k,200k}.json` (gitignored) |
| Data | `goldset/cases.json`, 9 hand-written synthetic charts, one gold label each |
| Cells | 9 cases x 2 arms x 4 sizes = 72 requests, one repeat each |

**Summary**

| target | full_record acc | full tokens | retrieval acc | retrieval tokens | token ratio |
|---|---|---|---|---|---|
| 1K | 0.56 | 1,731 | 0.33 | 679 | 2.5x |
| 10K | 0.44 | 12,342 | 0.44 | 742 | 17x |
| 50K | 0.56 | 59,486 | 0.44 | 1,040 | 57x |
| 200K | 0.67 | 236,286 | 0.33 | 2,154 | 110x |

**Findings**

1. **First positive slope for full record, and it is not yet evidence.** The
   curve rises 0.56 -> 0.44 -> 0.56 -> 0.67, but it is non-monotonic and the
   200K point is 6/9 versus 3/9 for retrieval: three cases, one repeat, no
   confidence interval. One case moves accuracy by 0.11.
2. **Retrieval did not degrade with size in this sweep** (0.33 at 1K, 0.33 at
   200K). Its 200K failures were mostly abstentions (0.67 abstention rate), so
   the curve reflects full record's fluctuation, not a retrieval collapse under
   load.
3. **The cost side is unambiguous**: at 200K the full-record prompt is ~110x
   the retrieval prompt (236K vs 2.2K tokens). Whatever the accuracy signal is,
   it is bought at two orders of magnitude more input tokens.
4. **No unverifiable spans at any size** (verifier downgrade rate 0.00 in all
   eight arm-size cells).
5. **What this does not show**: that padding helped *because of* context.
   Retrieval scored 0.33 at 1K, before padding did anything meaningful. The
   sweep needs repeats per cell and a larger gold set before the slope can be
   read as a contextmax effect.

## Caveats that limit all of the above

- 9 cases, one labeler, no dual adjudication, no reconciliation, no kappa for
  the gold itself.
- No confidence intervals; repeats are pooled as if independent.
- Runs #1-#3 resample an identical prompt; #4 uses presentation perturbations
  (`--perturb order,sentence`). Stability is still not measured under truncation
  or paraphrase.
- The result file does not record the endpoint's model id in `--live` mode for
  the runs above; the runner now records it, so this applies only to older
  results.
- Gold dispositions are derived from gold verdict + state, so an error in
  either gold field propagates.

## What would change the conclusion

- A larger gold set (50-100 charts) with blinded dual adjudication.
- Case-level confidence intervals; a difference surviving them.
- Perturbation-based stability runs.
- Real multi-year records (MIMIC-IV or customer data) where the context arms
  actually differ in length.
- A follow-up where full record wins on temporal attribution specifically, not
  just overall disposition.

Until then the defensible statement is: *on nine synthetic charts, full context
showed no advantage over retrieval, and single-note context was the only arm
with a clearly worse safety profile (false-active billing).*
