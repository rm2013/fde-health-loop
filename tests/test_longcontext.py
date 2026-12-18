"""Tests for the deterministic long-record expansion and the size sweep."""

from __future__ import annotations

import unittest

from ablation.longcontext import CONTEXT_MODES, expand_case
from ablation.runner import load_cases
from healthloop.resolvers import resolve_for_code
from run_ablation import _out_path, parse_sizes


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

    def test_unknown_mode_raises(self):
        with self.assertRaises(ValueError):
            expand_case(self.case, self.target, "nonsense")


class PaddingModeTests(unittest.TestCase):
    """Invariants every mode must keep, plus what each mode is for."""

    def setUp(self):
        self.cases = {case["case_id"]: case for case in load_cases()}
        self.case = self.cases["ckd_transient_then_normalized"]
        self.target = 5000

    def _padding(self, mode):
        expanded = expand_case(self.case, self.target, mode)
        originals = {d["doc_id"] for d in self.case["docs"]}
        return expanded, [d for d in expanded["docs"] if d["doc_id"] not in originals]

    def test_every_mode_is_deterministic(self):
        for mode in CONTEXT_MODES:
            with self.subTest(mode=mode):
                self.assertEqual(
                    expand_case(self.case, self.target, mode),
                    expand_case(self.case, self.target, mode),
                )

    def test_every_mode_preserves_original_docs(self):
        for mode in CONTEXT_MODES:
            with self.subTest(mode=mode):
                expanded, _ = self._padding(mode)
                got = {d["doc_id"]: d["text"] for d in expanded["docs"]}
                for doc in self.case["docs"]:
                    self.assertEqual(got[doc["doc_id"]], doc["text"])

    def test_every_mode_leaves_as_of_and_resolvers_unchanged(self):
        as_of = max(d["timestamp"] for d in self.case["docs"])
        before = resolve_for_code(self.case["candidate_code"], self.case["observations"], self.case["orders"], as_of)
        for mode in CONTEXT_MODES:
            with self.subTest(mode=mode):
                expanded, _ = self._padding(mode)
                self.assertEqual(max(d["timestamp"] for d in expanded["docs"]), as_of)
                after = resolve_for_code(
                    expanded["candidate_code"], expanded["observations"], expanded["orders"], as_of
                )
                self.assertEqual(before, after)

    def test_hard_negative_mentions_condition_terms(self):
        _, padding = self._padding("hard_negative")
        text = " ".join(d["text"] for d in padding).lower()
        self.assertIn("kidney", text)

    def test_temporal_trap_is_older_than_the_record(self):
        _, padding = self._padding("temporal_trap")
        self.assertTrue(padding)
        first_original = min(d["timestamp"] for d in self.case["docs"])
        last_original = max(d["timestamp"] for d in self.case["docs"])
        self.assertLess(min(d["timestamp"] for d in padding), first_original)
        self.assertLessEqual(max(d["timestamp"] for d in padding), last_original)

    def test_mode_is_recorded(self):
        for mode in CONTEXT_MODES:
            with self.subTest(mode=mode):
                expanded, _ = self._padding(mode)
                self.assertEqual(expanded["long_context_mode"], mode)


class SizeSweepTests(unittest.TestCase):
    def test_single_long_context(self):
        self.assertEqual(parse_sizes(None, 200000), [200000])

    def test_sweep_is_sorted_and_deduped(self):
        self.assertEqual(parse_sizes("50000,1000,50000,10000", None), [1000, 10000, 50000])

    def test_no_padding(self):
        self.assertEqual(parse_sizes(None, None), [None])

    def test_empty_sweep_raises(self):
        with self.assertRaises(ValueError):
            parse_sizes(",", None)

    def test_out_path_suffixes_only_multi_size_runs(self):
        self.assertEqual(_out_path("results/x.json", "live_long1k", 1000, 1).name, "x.json")
        self.assertEqual(_out_path("results/x.json", "live_long1k", 1000, 2).name, "x_long1k.json")
        self.assertEqual(
            _out_path(None, "simulated_long1k", 1000, 1).name,
            "ablation_simulated_long1k.json",
        )


if __name__ == "__main__":
    unittest.main()
