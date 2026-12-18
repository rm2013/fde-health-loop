"""Tests for the generated demo scorecard."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Any, Dict

from build_scorecard import _fmt, _scaling_table, render


def _result(tokens: int, accuracy: float) -> Dict[str, Any]:
    return {
        "simulated": False,
        "model": "test-model",
        "repeats": 1,
        "arms": ["full_record", "retrieval_window"],
        "long_context_target_tokens": tokens,
        "long_context_mode": "hard_negative",
        "records": [{}, {}],
        "summary": {
            "full_record": {
                "disposition_accuracy": accuracy,
                "bill_as_active_precision": 1.0,
                "abstention_rate": 0.0,
                "mean_tokens_in": tokens,
                "disposition_agreement": {
                    "mean_pairwise_agreement": None,
                    "mean_pairwise_kappa": None,
                },
            },
            "retrieval_window": {
                "disposition_accuracy": 0.5,
                "bill_as_active_precision": 1.0,
                "abstention_rate": 0.5,
                "mean_tokens_in": 700,
                "disposition_agreement": {
                    "mean_pairwise_agreement": None,
                    "mean_pairwise_kappa": None,
                },
            },
        },
    }


class ScorecardTests(unittest.TestCase):
    def test_renders_walkthrough_without_results(self):
        html = render([], [])
        for case_id in (
            "diabetes_valid_high_acuity",
            "malnutrition_hallucinated_quote",
            "ckd_transient_then_normalized",
        ):
            self.assertIn(case_id, html)
        self.assertIn("Day-14 replay", html)
        self.assertIn("escalated", html)
        self.assertIn("No ablation result files found", html)

    def test_is_offline_and_script_free(self):
        html = render([_result(1000, 0.6)], [Path("results/x.json")])
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("<link", html.lower())
        self.assertIsNone(re.search(r'(src|href)="https?://', html))

    def test_result_table_renders_metrics(self):
        html = render([_result(1000, 0.6)], [Path("results/x.json")])
        self.assertIn("Disposition accuracy", html)
        self.assertIn("full_record", html)
        self.assertIn("0.60", html)
        self.assertIn("test-model", html)
        self.assertIn("LIVE", html)

    def test_simulated_results_are_labelled(self):
        result = _result(1000, 0.6)
        result["simulated"] = True
        result["model"] = None
        html = render([result], [Path("results/x.json")])
        self.assertIn("SIMULATED", html)

    def test_artifact_text_is_escaped(self):
        html = render([], [])
        self.assertNotIn("<script>alert", html)
        # The fixture quotes contain no raw markup, and every injected string
        # goes through escape(); a malicious id must not survive verbatim.
        from build_scorecard import _artifact_details

        rendered = _artifact_details({"resourceType": "Task", "id": "<script>alert(1)</script>", "code": {}})
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_scaling_table_needs_two_sizes(self):
        self.assertEqual(_scaling_table([_result(1000, 0.6)]), "")
        table = _scaling_table([_result(1000, 0.6), _result(5000, 0.4)])
        self.assertIn("1,000", table)
        self.assertIn("5,000", table)
        self.assertIn("hard_negative", table)

    def test_missing_values_render_as_na(self):
        self.assertEqual(_fmt(None), "n/a")
        self.assertEqual(_fmt(0.567), "0.57")
        self.assertEqual(_fmt(1234, 0), "1,234")


if __name__ == "__main__":
    unittest.main()
