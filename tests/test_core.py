"""Tests for the schema, span verifier, and deterministic resolvers."""

from __future__ import annotations

import unittest

import demo
from healthloop.resolvers import resolve_for_code, resolve_ckd
from healthloop.schema import CodeJudgement, EvidenceSpan
from healthloop.verify import apply_verification, normalize


def _judgement(**overrides):
    base = {
        "code": "N18.3",
        "verdict": "SUPPORTED",
        "longitudinal_state": "ACTIVE_CONFIRMED",
        "evidence_spans": [
            {"source_doc_id": "a", "exact_quote": "stage 3 chronic kidney disease", "clinical_role": "supports"}
        ],
    }
    base.update(overrides)
    return CodeJudgement.model_validate(base)


class SchemaTests(unittest.TestCase):
    def test_supported_requires_a_span(self):
        with self.assertRaises(ValueError):
            CodeJudgement.model_validate(
                {"code": "E43", "verdict": "SUPPORTED", "longitudinal_state": "ACTIVE_CONFIRMED"}
            )

    def test_no_evidence_may_have_no_spans(self):
        judgement = CodeJudgement.model_validate(
            {"code": "E43", "verdict": "NO_EVIDENCE", "longitudinal_state": "INDETERMINATE"}
        )
        self.assertEqual(judgement.verdict, "NO_EVIDENCE")


class VerifierTests(unittest.TestCase):
    def test_verbatim_quote_keeps_verdict(self):
        result = apply_verification(_judgement(), {"a": "Assessment: stage 3 chronic kidney disease."})
        self.assertEqual(result.final_verdict, "SUPPORTED")
        self.assertEqual(result.span_results[0].match_kind, "verbatim")
        self.assertEqual(result.hallucinated_span_rate, 0.0)

    def test_bogus_supporting_quote_downgrades_to_insufficient(self):
        judgement = _judgement(
            evidence_spans=[
                {"source_doc_id": "a", "exact_quote": "severe protein-calorie malnutrition", "clinical_role": "supports"}
            ]
        )
        result = apply_verification(judgement, {"a": "poor oral intake for three weeks"})
        self.assertEqual(result.final_verdict, "INSUFFICIENT")
        self.assertIn("no_verified_supporting_span", result.flags)
        self.assertEqual(result.hallucinated_span_rate, 1.0)

    def test_contradicted_survives_a_bogus_supporting_quote(self):
        judgement = _judgement(
            verdict="CONTRADICTED",
            evidence_spans=[
                {"source_doc_id": "a", "exact_quote": "renal function within normal limits", "clinical_role": "contradicts"},
                {"source_doc_id": "a", "exact_quote": "stage 3 chronic kidney disease", "clinical_role": "supports"},
            ],
        )
        result = apply_verification(judgement, {"a": "eGFR 71. Renal function within normal limits."})
        self.assertEqual(result.final_verdict, "CONTRADICTED")
        self.assertIn("unverified_span_present", result.flags)
        self.assertEqual(result.hallucinated_span_rate, 0.5)

    def test_normalized_match_handles_whitespace(self):
        judgement = _judgement(
            evidence_spans=[
                {
                    "source_doc_id": "a",
                    "exact_quote": "Stage 3   chronic\nkidney disease",
                    "clinical_role": "supports",
                }
            ]
        )
        result = apply_verification(judgement, {"a": "Assessment: Stage 3 chronic kidney disease today."})
        self.assertEqual(result.final_verdict, "SUPPORTED")
        self.assertEqual(result.span_results[0].match_kind, "normalized")

    def test_unknown_document_downgrades(self):
        judgement = _judgement(
            evidence_spans=[{"source_doc_id": "missing", "exact_quote": "anything at all", "clinical_role": "supports"}]
        )
        result = apply_verification(judgement, {"a": "some text"})
        self.assertEqual(result.final_verdict, "INSUFFICIENT")
        self.assertEqual(result.span_results[0].match_kind, "unknown_doc")

    def test_normalize_folds_unicode(self):
        self.assertEqual(normalize("A\u00a0b \u2014 c"), "A b - c")


class ResolverTests(unittest.TestCase):
    def test_ckd_low_then_normal_is_transient(self):
        observations = [
            {"code": "egfr", "value": 42, "date": "2023-04-11"},
            {"code": "egfr", "value": 58, "date": "2023-05-20"},
            {"code": "egfr", "value": 71, "date": "2026-05-02"},
        ]
        result = resolve_ckd(observations, "2026-05-02")
        self.assertEqual(result["state"], "TRANSIENT_RESOLVED")

    def test_ckd_single_low_is_indeterminate(self):
        result = resolve_ckd([{"code": "egfr", "value": 52, "date": "2026-05-02"}], "2026-05-02")
        self.assertIsNone(result)

    def test_ckd_two_recent_lows_is_active(self):
        observations = [
            {"code": "egfr", "value": 44, "date": "2026-03-01"},
            {"code": "egfr", "value": 48, "date": "2026-04-01"},
        ]
        self.assertEqual(resolve_ckd(observations, "2026-05-02")["state"], "ACTIVE_CONFIRMED")

    def test_unknown_code_has_no_resolver(self):
        self.assertIsNone(resolve_for_code("E43", [], [], "2026-01-01"))


class DemoFixtureTests(unittest.TestCase):
    def setUp(self):
        self.rows = {row["case_id"]: row for row in demo.run_all()}

    def test_valid_high_acuity_case(self):
        row = self.rows["diabetes_valid_high_acuity"]
        self.assertEqual(row["final_verdict"], "SUPPORTED")
        self.assertEqual(row["final_state"], "ACTIVE_CONFIRMED")
        self.assertEqual(row["action"], "bill_as_active")

    def test_hallucinated_case_abstains(self):
        row = self.rows["malnutrition_hallucinated_quote"]
        self.assertEqual(row["final_verdict"], "INSUFFICIENT")
        self.assertEqual(row["action"], "route_to_cdi_query")
        self.assertEqual(row["hallucinated_span_rate"], 0.5)

    def test_transient_case_is_overridden_by_rules(self):
        row = self.rows["ckd_transient_then_normalized"]
        self.assertEqual(row["final_verdict"], "SUPPORTED")
        self.assertEqual(row["final_state"], "TRANSIENT_RESOLVED")
        self.assertIn("rule_state_overrides_model", row["flags"])
        self.assertEqual(row["action"], "do_not_bill_as_active")


if __name__ == "__main__":
    unittest.main()
