"""Tests for artifact 2: routing, FHIR emission, and day-14 replay."""

from __future__ import annotations

import json
import unittest
from datetime import date, timedelta
from typing import Any, Dict, Tuple

from demo import FIXTURES, run_case
from healthloop import fhir
from healthloop.replay import replay_day14
from healthloop.routing import RoutingDecision, route


def load_fixture(prefix: str) -> Dict[str, Any]:
    for path in sorted(FIXTURES.glob("case_*.json")):
        if path.name.startswith(prefix):
            return json.loads(path.read_text())
    raise KeyError(prefix)


def decision_for(prefix: str, **kwargs: Any) -> Tuple[Dict[str, Any], RoutingDecision]:
    case = load_fixture(prefix)
    return case, route(case, run_case(case), **kwargs)


class RoutingTests(unittest.TestCase):
    def test_active_supported_emits_preauth_bundle(self):
        _, decision = decision_for("case_01", claim_amount_usd=1200.0)
        self.assertEqual(decision.disposition, "bill_as_active")
        self.assertEqual(decision.route, "active_billable")
        kinds = [a["resourceType"] for a in decision.artifacts]
        self.assertEqual(kinds, ["ServiceRequest", "ClaimResponse", "CarePlan", "Task"])

        claim = next(a for a in decision.artifacts if a["resourceType"] == "ClaimResponse")
        self.assertEqual(claim["use"], "preauthorization")
        self.assertTrue(claim["preAuthRef"])
        self.assertEqual(claim["meta"]["tag"][0], fhir.SIMULATION_TAG)

        self.assertEqual(decision.reserve["status"], "reserved")
        self.assertEqual(decision.reserve["amount_usd"], 1200.0)
        self.assertIn("policy proposal", decision.reserve["caveat"])

    def test_insufficient_routes_to_cdi_and_never_denies(self):
        _, decision = decision_for("case_02")
        self.assertEqual(decision.disposition, "route_to_cdi_query")
        self.assertEqual(decision.route, "cdi_restraint")
        kinds = [a["resourceType"] for a in decision.artifacts]
        self.assertNotIn("ClaimResponse", kinds)

        task = decision.artifacts[0]
        self.assertEqual(task["resourceType"], "Task")
        self.assertTrue(task["input"])
        self.assertEqual(task["businessStatus"]["text"], "restraint_gate")
        self.assertEqual(decision.reserve["status"], "not_applicable")

    def test_transient_resolved_is_not_billed(self):
        _, decision = decision_for("case_03")
        self.assertEqual(decision.disposition, "do_not_bill_as_active")
        self.assertEqual(decision.route, "inactive_supported")
        self.assertNotIn("ClaimResponse", [a["resourceType"] for a in decision.artifacts])
        self.assertEqual(decision.reserve["status"], "not_applicable")

    def test_contradicted_quarantines_with_timestamps(self):
        case = load_fixture("case_01")
        first = case["docs"][0]
        adjudication = {
            "final_verdict": "CONTRADICTED",
            "final_state": "ACTIVE_CONFIRMED",
            "flags": [],
            "spans": [
                {
                    "source_doc_id": first["doc_id"],
                    "timestamp": first["timestamp"],
                    "clinical_role": "contradicts",
                }
            ],
        }
        decision = route(case, adjudication)
        self.assertEqual(decision.disposition, "prebill_removal_candidate")
        self.assertEqual(decision.route, "prebill_removal")

        task = decision.artifacts[0]
        self.assertEqual(task["businessStatus"]["text"], "quarantine_candidate")
        notes = " ".join(n["text"] for n in task["note"])
        self.assertIn(first["doc_id"], notes)
        self.assertIn(first["timestamp"], notes)
        self.assertNotIn("ClaimResponse", [a["resourceType"] for a in decision.artifacts])

    def test_conflicting_state_routes_to_human_review(self):
        case = load_fixture("case_01")
        adjudication = {
            "final_verdict": "SUPPORTED",
            "final_state": "CONFLICTING",
            "flags": [],
            "spans": [],
        }
        decision = route(case, adjudication)
        self.assertEqual(decision.disposition, "hold_for_review")
        self.assertEqual(decision.route, "human_review")
        self.assertEqual(decision.artifacts[0]["businessStatus"]["text"], "human_review")

    def test_artifacts_are_json_and_deterministic(self):
        case = load_fixture("case_01")
        adjudication = run_case(case)
        first = route(case, adjudication)
        second = route(case, adjudication)
        self.assertEqual(first.to_dict(), second.to_dict())
        json.dumps(first.to_dict())
        for artifact in first.artifacts:
            json.dumps(artifact)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        _, self.decision = decision_for("case_01", claim_amount_usd=1200.0)
        self.window_end = self.decision.followup["due"]

    def _event(self, effective: str | None = None, event_id: str = "obs-1") -> Dict[str, Any]:
        protocol = self.decision.followup
        code: Dict[str, Any] = {"text": protocol["label"]}
        if protocol.get("loinc"):
            code["coding"] = [{"system": fhir.LOINC, "code": protocol["loinc"]}]
        return {
            "resourceType": "Observation",
            "id": event_id,
            "status": "final",
            "code": code,
            "effectiveDateTime": effective or self.window_end,
        }

    def test_completed_followup_releases_reserve(self):
        outcome = replay_day14(self.decision, [self._event()])
        self.assertEqual(outcome.loop_status, "closed")
        self.assertEqual(outcome.reserve["status"], "released")
        self.assertEqual(outcome.matched_event_id, "obs-1")
        self.assertEqual(outcome.artifacts[0]["status"], "completed")
        self.assertEqual(outcome.artifacts[0]["businessStatus"]["text"], "closed_loop")

    def test_noncompletion_escalates_without_billing_the_patient(self):
        outcome = replay_day14(self.decision, [])
        self.assertEqual(outcome.loop_status, "escalated")
        self.assertEqual(outcome.reserve["status"], "escalated_to_navigation")
        self.assertEqual(
            outcome.artifacts[0]["code"]["coding"][0]["code"], "sdoh-navigation"
        )
        self.assertEqual({a["resourceType"] for a in outcome.artifacts}, {"Task"})
        text = json.dumps(outcome.to_dict()).lower()
        self.assertIn("do not bill the patient", text)
        self.assertIn("do not claw back", text)

    def test_late_event_does_not_close_loop(self):
        late = (date.fromisoformat(self.window_end) + timedelta(days=1)).isoformat()
        outcome = replay_day14(self.decision, [self._event(late)])
        self.assertEqual(outcome.loop_status, "escalated")
        self.assertEqual(outcome.late_event_ids, ["obs-1"])
        self.assertIsNone(outcome.matched_event_id)

    def test_unrelated_event_does_not_close_loop(self):
        event = {
            "resourceType": "Observation",
            "id": "obs-unrelated",
            "status": "final",
            "code": {"text": "Chest radiograph"},
            "effectiveDateTime": self.window_end,
        }
        outcome = replay_day14(self.decision, [event])
        self.assertEqual(outcome.loop_status, "escalated")

    def test_medication_dispense_matches(self):
        token = self.decision.followup["match"][0]
        event = {
            "resourceType": "MedicationDispense",
            "id": "med-1",
            "whenHandedOver": self.window_end,
            "medicationCodeableConcept": {"text": token},
        }
        outcome = replay_day14(self.decision, [event])
        self.assertEqual(outcome.loop_status, "closed")

    def test_replay_rejects_non_billable_route(self):
        _, decision = decision_for("case_02")
        with self.assertRaises(ValueError):
            replay_day14(decision, [])


if __name__ == "__main__":
    unittest.main()
