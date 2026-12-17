"""Tests for the deterministic long-record expansion."""

from __future__ import annotations

import unittest

from ablation.longcontext import expand_case
from ablation.runner import load_cases
from healthloop.resolvers import resolve_for_code


class LongContextTests(unittest.TestCase):
    def setUp(self):
        self.cases = {case["case_id"]: case for case in load_cases()}
        self.case = self.cases["ckd_transient_then_normalized"]
        self.target = 5000

    def test_deterministic(self):
        self.assertEqual(expand_case(self.case, self.target), expand_case(self.case, self.target))

    def test_original_docs_preserved(self):
        expanded = expand_case(self.case, self.target)
        got = {d["doc_id"]: d["text"] for d in expanded["docs"]}
        for doc in self.case["docs"]:
            self.assertEqual(got[doc["doc_id"]], doc["text"])

    def test_reaches_target_size(self):
        expanded = expand_case(self.case, self.target)
        chars = sum(len(d["text"]) for d in expanded["docs"])
        self.assertGreaterEqual(chars, self.target * 4 * 0.9)

    def test_as_of_unchanged(self):
        expanded = expand_case(self.case, self.target)
        self.assertEqual(
            max(d["timestamp"] for d in expanded["docs"]),
            max(d["timestamp"] for d in self.case["docs"]),
        )

    def test_resolver_output_unchanged(self):
        expanded = expand_case(self.case, self.target)
        as_of = max(d["timestamp"] for d in self.case["docs"])
        before = resolve_for_code(self.case["candidate_code"], self.case["observations"], self.case["orders"], as_of)
        after = resolve_for_code(expanded["candidate_code"], expanded["observations"], expanded["orders"], as_of)
        self.assertEqual(before, after)

    def test_filler_does_not_contain_gold_condition_terms(self):
        expanded = expand_case(self.case, self.target)
        originals = {d["doc_id"] for d in self.case["docs"]}
        filler_text = " ".join(d["text"] for d in expanded["docs"] if d["doc_id"] not in originals).lower()
        for term in ("kidney", "renal", "diabetes", "malnutrition", "pneumonia", "heart failure"):
            self.assertNotIn(term, filler_text)

    def test_zero_target_is_identity(self):
        self.assertIs(expand_case(self.case, 0), self.case)

    def test_case_already_larger_than_target_is_identity(self):
        self.assertIs(expand_case(self.case, 1), self.case)


if __name__ == "__main__":
    unittest.main()
