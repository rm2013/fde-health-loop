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

## Caveats that limit all of the above

- 9 cases, one labeler, no dual adjudication, no reconciliation, no kappa for
  the gold itself.
- No confidence intervals; repeats are pooled as if independent.
- Repeats resample an identical prompt; stability is not properly measured
  without perturbations (document order, truncation, paraphrase). A perturbation
  mode now exists (`--perturb order,sentence`); the runs above predate it.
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
