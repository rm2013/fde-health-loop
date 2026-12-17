"""Tests for the ablation arms, metrics, and runner."""

from __future__ import annotations

import importlib.util
import unittest

from ablation import metrics
from ablation.arms import build_arm
from ablation.runner import load_cases, run
from ablation.simulate import SimulatedModel
from healthloop.dispositions import action_for

HAS_PPLX = importlib.util.find_spec("pplx") is not None


class ArmTests(unittest.TestCase):
    def setUp(self):
        self.cases = {case["case_id"]: case for case in load_cases()}

    def test_full_record_sees_every_document(self):
        case = self.cases["ckd_transient_then_normalized"]
        context = build_arm(case, "full_record")
        self.assertEqual(len(context["docs"]), len(case["docs"]))

    def test_single_note_sees_one_document(self):
        case = self.cases["ckd_transient_then_normalized"]
        context = build_arm(case, "single_note")
        self.assertEqual(len(context["docs"]), 1)

    def test_retrieval_window_is_bounded(self):
        case = self.cases["ckd_transient_then_normalized"]
        context = build_arm(case, "retrieval_window")
        self.assertGreaterEqual(len(context["docs"]), 1)
        self.assertLessEqual(len(context["docs"]), 3)

    def test_distractor_is_larger_than_full_record(self):
        case = self.cases["ckd_transient_then_normalized"]
        full = build_arm(case, "full_record")
        distractor = build_arm(case, "distractor")
        full_chars = sum(len(d["text"]) for d in full["docs"])
        distractor_chars = sum(len(d["text"]) for d in distractor["docs"])
        self.assertGreater(distractor_chars, full_chars)

    def test_structured_data_is_narrowed_by_arm(self):
        case = self.cases["ckd_transient_then_normalized"]
        full = build_arm(case, "full_record")
        single = build_arm(case, "single_note")
        self.assertGreater(len(full["observations"]), len(single["observations"]))

    def test_unknown_arm_raises(self):
        with self.assertRaises(ValueError):
            build_arm(self.cases["ckd_transient_then_normalized"], "nonsense")


class MetricTests(unittest.TestCase):
    def test_kappa_perfect_agreement(self):
        self.assertAlmostEqual(metrics.cohen_kappa(["a", "b", "a"], ["a", "b", "a"]), 1.0, places=6)

    def test_kappa_below_chance_on_systematic_disagreement(self):
        self.assertLess(metrics.cohen_kappa(["a", "b", "a", "b"], ["b", "a", "b", "a"]), 0.0)

    def test_agreement_unanimous_flag(self):
        result = metrics.agreement([["a", "a", "a"], ["a", "b", "a"]])
        self.assertAlmostEqual(result["unanimous_rate"], 0.5)
        self.assertLess(result["mean_pairwise_agreement"], 1.0)

    def test_ppv_rises_with_prevalence(self):
        low = metrics.ppv_from_sens_spec(0.9, 0.9, 0.05)
        high = metrics.ppv_from_sens_spec(0.9, 0.9, 0.5)
        self.assertLess(low, high)

    def test_false_positive_rate(self):
        matrix = {("x", "x"): 4, ("y", "x"): 1, ("y", "y"): 3}
        self.assertAlmostEqual(metrics.false_positive_rate(matrix, "x"), 0.25)


class DispositionTests(unittest.TestCase):
    def test_supported_but_resolved_is_not_billable(self):
        self.assertEqual(action_for("SUPPORTED", "TRANSIENT_RESOLVED"), "do_not_bill_as_active")

    def test_supported_and_active_is_billable(self):
        self.assertEqual(action_for("SUPPORTED", "ACTIVE_CONFIRMED"), "bill_as_active")

    def test_insufficient_routes_to_human(self):
        self.assertEqual(action_for("INSUFFICIENT", "ACTIVE_CONFIRMED"), "route_to_cdi_query")


class RunnerTests(unittest.TestCase):
    def test_runner_produces_expected_shape(self):
        cases = load_cases()[:3]
        result = run(cases, SimulatedModel(), arms=["full_record", "single_note"], repeats=3)
        self.assertTrue(result["simulated"])
        self.assertEqual(len(result["records"]), 3 * 2 * 3)

        for arm in ("full_record", "single_note"):
            summary = result["summary"][arm]
            self.assertIn("disposition_accuracy", summary)
            self.assertIn("disposition_agreement", summary)
            self.assertIsNotNone(summary["disposition_agreement"]["mean_pairwise_agreement"])

    def test_full_context_costs_more_tokens_than_single_note(self):
        cases = load_cases()[:3]
        result = run(cases, SimulatedModel(), arms=["full_record", "single_note"], repeats=1)
        self.assertGreater(
            result["summary"]["full_record"]["mean_tokens_in"],
            result["summary"]["single_note"]["mean_tokens_in"],
        )

    def test_runs_are_reproducible(self):
        cases = load_cases()[:2]
        first = run(cases, SimulatedModel(), arms=["full_record"], repeats=2)
        second = run(cases, SimulatedModel(), arms=["full_record"], repeats=2)
        first_verdicts = [r["final_verdict"] for r in first["records"]]
        second_verdicts = [r["final_verdict"] for r in second["records"]]
        self.assertEqual(first_verdicts, second_verdicts)


@unittest.skipUnless(HAS_PPLX, "pplx SDK not installed")
class LiveBridgeTests(unittest.TestCase):
    def test_request_key_matches_replay_key(self):
        from ablation import live
        from ablation.runner import request_key as runner_key

        self.assertEqual(
            live.request_key("c1", "single_note", 2), runner_key("c1", "single_note", 2)
        )

    def test_build_request_uses_the_prompt_contract(self):
        from ablation.runner import build_request
        from healthloop.prompt import PROMPT_CONTRACT_VERSION, SYSTEM

        case = {
            "case_id": "c1",
            "candidate_code": "N18.3",
            "code_display": "CKD stage 3b",
            "docs": [{"doc_id": "d1", "timestamp": "2026-01-01", "text": "eGFR 41 today."}],
            "observations": [],
            "orders": [],
            "gold": {"verdict": "SUPPORTED", "state": "ACTIVE_CONFIRMED"},
        }
        messages = build_request(case, "full_record")["messages"]
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("INSUFFICIENT", messages[0]["content"])
        self.assertIn("supports | contradicts | context", messages[0]["content"])
        self.assertRegex(PROMPT_CONTRACT_VERSION, r"^\d+\.\d+\.\d+$")
        self.assertTrue(SYSTEM.startswith("You are a clinical documentation auditor"))
        self.assertIn("eGFR 41", messages[1]["content"])

    def test_replay_model_surfaces_provider_error_prefix(self):
        from ablation.live import ReplayModel

        model = ReplayModel({"c1|full_record|0": {"id": "c1|full_record|0", "error": "provider_error: boom"}})
        with self.assertRaises(ValueError) as ctx:
            model.judge([], {"case_id": "c1", "arm": "full_record", "repeat": 0})
        self.assertTrue(str(ctx.exception).startswith("provider_error"))


if __name__ == "__main__":
    unittest.main()
