# Sources cited in the origin documents

These are the publications and organizations named in the two source
conversations (see `ORIGIN.md`). They are recorded as **leads**, grouped by what
they were cited for.

> **Verification status: none verified.** Both documents are AI-generated
> summaries, web search was unavailable when these were extracted, and some
> titles, dates, or attributions may be misstated. Confirm each source directly
> before using it in a memo or a pitch.

## 1. Coding and documentation practice

| Source | Cited for |
|---|---|
| ICD-10-CM Official Guidelines for Coding and Reporting (CMS/NCHS) | The actual coding authority; basis for treating MEAT as a heuristic, not guidance |
| AAPC | AI in medical coding; AI-driven claim review can raise denial rates when documentation doesn't support the code |
| KZA | AI coding tools frequently fail to verify MEAT criteria |
| AB7 Solutions / QuickIntell | AI vs human coding accuracy comparisons (AI reads literally; humans apply clinical context) |

## 2. Billing economics and the payer-provider "AI arms race"

| Source | Cited for |
|---|---|
| Health Affairs - Michelle Mello, "The AI Arms Race In Health Insurance Utilization Review" (Jan 2026) | Payer AI across prior auth, concurrent review, post-payment audits |
| KFF - "The AI Arms Race in Administrative Health Care" (Jul 2026) | Richer tools pushing E/M 3 -> 4/5 |
| STAT News - "That AI scribe your doctor is using? It may make your bill go up" (Aug 2025) | Scribe/coding intensity |
| PwC report (Jun 2026), cited via UnitedHealthcare | 70% of surveyed plans rank AI revenue-capture tools among top cost inflators |
| Garner Health (Jan 2026) | AI coding shifts adding ~1.7% to annual employer healthcare spend |
| BCBS Tennessee (Jan 2026) | "Discordant treatment": billed diagnosis with no matching follow-up care |
| BCBSA claims analysis (Sep 2026) | ~$942M added 2023-2025, no evidence of corresponding change in care delivered |
| HFMA | "Battle of the bots"; denial rates 10.15% (2020) -> 11.99% |
| MGMA | Payers auto-downcoding E/M levels using historical data, not records |
| NBC News (Oct 2025) | "Guilty until proven innocent": downcoding fight |
| Oliver Wyman (Sep 2025) | Agentic AI on both sides escalating administrative friction |
| Becker's Hospital Review | Payer executives on "aggressive provider coding"; AI arms race |
| Healthcare IT News / Modern Healthcare / Healthcare Dive | Payer-provider AI escalation coverage |

## 3. Health-outcome and measurement evidence

| Source | Cited for |
|---|---|
| AHRQ | Documentation-process changes can move measured rates independently of quality |
| Massachusetts Health Policy Commission (HPC) | Risk scores rising 2-3%/year with much growth inflationary |
| Jung et al. (PMC) | **36.1-46.6%** of risk-score increments from chart review/HRA not accompanied by increased resource use - the benchmark for the accompaniment KPI |
| European PMC | Contracts ranked as more coding-intensive administer fewer relevant procedures/prescriptions |
| PubMed - 25-study review on prior authorization | PA linked to exacerbation, preventable hospitalization, lower disease-free survival |
| PubMed - head/neck cancer delay study | Delay beyond 45 days associated with worse locoregional control and survival |
| JAMA Network - radiation denials | Denials delayed 34.9% of radiation cases (mean 7.8 days), technique/dose compromised |
| ASCO Publications | New prior authorization raised discontinuation odds 7.1x |
| PubMed - problem-list trial | Better problem lists did not move HEDIS measures |
| NCBI - diabetes measure comparison | Claims-based measures find 75% of patients vs 97% with EHR-coded data |
| Health Affairs - ACO analysis | Prefer self-reported health to diagnosis codes for risk adjustment |
| NEJM AI - scribe RCT | Scribe benefit measured as time-in-note only |

## 4. AI vs human review performance

| Source | Cited for |
|---|---|
| Pena4 coding/audit contest (Nov 2026) | With unsupported codes penalized, specialized auditing AI scored below the best human auditor |
| MDPI / VA Central Data Warehouse (Apr 2025) | ML phenotypes from 894,154 records predicted hard outcomes better than human-assigned ICD codes |
| PMC/NIH - ML-DRG two-stage grouper (Nov 2025) | ML flagged/reduced DRG upcoding vs rule-based grouping |
| Annals of Internal Medicine / VA ambient scribe study (Apr 2026) | Human notes scored higher on accuracy and thoroughness than AI scribes |
| ResearchGate - upcoding/ghost-billing detection | AI excels at cross-system statistical mismatches; weak on clinical intent |
| agentbayes.com peer-review comparison (Nov 2026) | AI caught more planted errors than untrained reviewers |

## 5. Long-context and evaluation methods

| Source | Cited for |
|---|---|
| ACL Anthology papers (several, unnamed in the docs) | Verifier-style support rating; evidence-grounded concept verification at note level; within-chart randomized adjudication; accuracy degrading as EHR context grows; hybrid retrieval vs full context trade-offs |
| ObGynLongBench | Accuracy degrades as EHR context grows |
| AACL | Hybrid retrieval beats full context on some multi-note QA, loses on longitudinal |
| MedLoCoMo | Abstention as a distinct skill in longitudinal clinical reasoning |
| MedicalBench | Evidence-grounding evaluation |

## 6. Data and benchmarks

| Source | Cited for |
|---|---|
| Synthea / MITRE | Open synthetic FHIR R4 records - plumbing/UI only, since it emits SNOMED/RxNorm/LOINC, not ICD-10 |
| MIMIC-IV + MIMIC-IV-Note (PhysioNet) | Credentialed real longitudinal notes linkable to billing codes |
| MIMIC-IV-ICD | Standard note-to-code splits |

## 7. This repo's own measurements

| Source | What it provides |
|---|---|
| `docs/FINDINGS.md` / `results/ablation_live.json` | Live ablation #1: no demonstrated full-context advantage; single-note arm showed false-active billing |
| `ablation/simulate.py` | **Not a source of findings** - declared assumptions used to exercise the harness |
