"""Tests for the X12 278 and C-CDA export layers."""

from __future__ import annotations

import dataclasses
import json
import unittest
import xml.etree.ElementTree as ET
from typing import Any, Dict, Tuple

from demo import FIXTURES, run_case
from healthloop.ccda import clinical_document
from healthloop.routing import RoutingDecision, route
from healthloop.x12 import to_278


def load_fixture(prefix: str) -> Dict[str, Any]:
    for path in sorted(FIXTURES.glob("case_*.json")):
        if path.name.startswith(prefix):
            return json.loads(path.read_text())
    raise KeyError(prefix)


def decision_for(prefix: str) -> Tuple[Dict[str, Any], RoutingDecision]:
    case = load_fixture(prefix)
    return case, route(case, run_case(case))


def segments(text: str):
    return [seg.strip() for seg in text.split("~") if seg.strip()]


class X12Tests(unittest.TestCase):
    def test_billable_emits_request_and_certified_response(self):
        _, decision = decision_for("case_01")
        text = to_278(decision)
        self.assertIsNotNone(text)
        self.assertEqual(text.count("ST*278"), 2)
        self.assertIn("HCR*A1", text)
        self.assertIn("HI*ABK:E11.65", text)
        self.assertIn("MSG*SIMULATED RESPONSE", text)
        self.assertIn("SIM-PA-", text)

    def test_envelopes_are_well_formed(self):
        _, decision = decision_for("case_01")
        text = to_278(decision)
        segs = segments(text)
        self.assertEqual([s for s in segs if s.startswith("ISA")][0].__len__(), 105)  # 106 with the terminator
        self.assertEqual(sum(1 for s in segs if s.startswith("ISA")), 2)
        self.assertEqual(sum(1 for s in segs if s.startswith("IEA")), 2)

        # SE01 must count every segment from ST through SE inclusive.
        current = []
        checked = 0
        for seg in segs:
            current.append(seg)
            if seg.startswith("SE"):
                st_index = next(i for i, s in enumerate(current) if s.startswith("ST*278"))
                self.assertEqual(int(seg.split("*")[1]), len(current) - st_index)
                checked += 1
                current = []
        self.assertEqual(checked, 2)

    def test_held_case_pends_without_certifying(self):
        _, decision = decision_for("case_02")
        text = to_278(decision)
        self.assertIsNotNone(text)
        self.assertIn("HCR*A4", text)
        self.assertNotIn("HCR*A1", text)
        self.assertIn("DOCUMENTATION REQUIRED", text)

    def test_not_billed_case_emits_no_payer_transaction(self):
        _, decision = decision_for("case_03")
        self.assertIsNone(to_278(decision))

    def test_deterministic(self):
        _, decision = decision_for("case_01")
        self.assertEqual(to_278(decision), to_278(decision))

    def test_control_numbers_are_distinct(self):
        _, decision = decision_for("case_01")
        segs = segments(to_278(decision))
        isa_controls = [s.split("*")[13] for s in segs if s.startswith("ISA")]
        self.assertEqual(len(set(isa_controls)), 2)


class CCDATests(unittest.TestCase):
    def test_parses_and_carries_problem_and_plan(self):
        _, decision = decision_for("case_01")
        xml = clinical_document(decision)
        root = ET.fromstring(xml)
        ns = {"v3": "urn:hl7-org:v3"}
        self.assertEqual(root.tag, "{urn:hl7-org:v3}ClinicalDocument")
        self.assertIsNotNone(root.find("v3:recordTarget", ns))
        self.assertIsNotNone(root.find("v3:custodian", ns))

        sections = root.findall(".//v3:section", ns)
        codes = [s.find("v3:code", ns).get("code") for s in sections]
        self.assertIn("11450-4", codes)  # problem list
        self.assertIn("18776-5", codes)  # plan of care

        values = root.findall(".//v3:observation/v3:value", ns)
        self.assertTrue(any(v.get("code") == "E11.65" for v in values))
        plan = next(s for s in sections if s.find("v3:code", ns).get("code") == "18776-5")
        self.assertIsNotNone(plan.find(".//v3:effectiveTime/v3:high", ns))

    def test_deterministic(self):
        _, decision = decision_for("case_01")
        self.assertEqual(clinical_document(decision), clinical_document(decision))

    def test_display_text_is_escaped(self):
        _, decision = decision_for("case_01")
        hostile = dataclasses.replace(decision, code_display='<script>alert("x")</script>')
        xml = clinical_document(hostile)
        self.assertNotIn("<script>", xml)
        self.assertIn("&lt;script&gt;", xml)
        ET.fromstring(xml)  # still well-formed

    def test_all_routes_render_a_document(self):
        for prefix in ("case_01", "case_02", "case_03"):
            with self.subTest(prefix=prefix):
                _, decision = decision_for(prefix)
                ET.fromstring(clinical_document(decision))


if __name__ == "__main__":
    unittest.main()
