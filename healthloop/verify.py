"""Deterministic span verification.

Every quoted span must exist in the named source document before any rule runs.
Matching is done on a normalized copy of the document (unicode NFKC, smart quotes
and dashes folded, whitespace collapsed), so offsets are reported in normalized
coordinates. A caller that needs original-text offsets should re-locate the quote
in the raw text.

Policy
------
Verification is per-role, not blanket. A bogus span downgrades a verdict only when
it removes the evidence that verdict depends on:

* SUPPORTED with no verified supporting span     -> INSUFFICIENT
* CONTRADICTED with no verified contradicting span -> INSUFFICIENT
* NO_EVIDENCE while a supporting span is verified  -> INSUFFICIENT

A CONTRADICTED verdict whose contradicting evidence checks out is NOT downgraded
because some other quote was fabricated; that case keeps its verdict and raises
`unverified_span_present` plus the hallucinated-span rate. Blanket downgrading on
any bad quote would hide model unreliability inside the abstention bucket and
throw away valid restraint signals.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .schema import CodeJudgement, EvidenceSpan

_FOLD = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u00a0": " ",
}

MATCH_KINDS_OK = ("verbatim", "normalized", "case_insensitive")


def normalize(text: str) -> str:
    out = unicodedata.normalize("NFKC", text)
    for src, dst in _FOLD.items():
        out = out.replace(src, dst)
    return " ".join(out.split())


@dataclass
class SpanResult:
    span: EvidenceSpan
    match_kind: str
    offset: Optional[int] = None
    note: str = ""

    @property
    def verified(self) -> bool:
        return self.match_kind in MATCH_KINDS_OK


@dataclass
class VerifiedJudgement:
    judgement: CodeJudgement
    final_verdict: str
    final_state: str
    span_results: List[SpanResult] = field(default_factory=list)
    changed: bool = False
    flags: List[str] = field(default_factory=list)
    hallucinated_span_rate: float = 0.0

    @property
    def verified_support_spans(self) -> List[SpanResult]:
        return [r for r in self.span_results if r.verified and r.span.clinical_role == "supports"]

    @property
    def verified_contradiction_spans(self) -> List[SpanResult]:
        return [r for r in self.span_results if r.verified and r.span.clinical_role == "contradicts"]


def verify_span(span: EvidenceSpan, normalized_docs: Dict[str, str]) -> SpanResult:
    doc = normalized_docs.get(span.source_doc_id)
    if doc is None:
        return SpanResult(span, "unknown_doc", None, "source_doc_id absent from payload")

    quote = span.exact_quote
    if quote in doc:
        return SpanResult(span, "verbatim", doc.find(quote))

    nq = normalize(quote)
    if nq and nq in doc:
        return SpanResult(span, "normalized", doc.find(nq))

    if nq and nq.lower() in doc.lower():
        return SpanResult(span, "case_insensitive", doc.lower().find(nq.lower()))

    return SpanResult(span, "not_found", None, "quote not present in source document")


def apply_verification(judgement: CodeJudgement, docs: Dict[str, str]) -> VerifiedJudgement:
    normalized_docs = {doc_id: normalize(text) for doc_id, text in docs.items()}
    results = [verify_span(span, normalized_docs) for span in judgement.evidence_spans]

    unverified = [r for r in results if not r.verified]
    support = [r for r in results if r.verified and r.span.clinical_role == "supports"]
    contradict = [r for r in results if r.verified and r.span.clinical_role == "contradicts"]

    flags: List[str] = []
    verdict = judgement.verdict

    if unverified:
        flags.append("unverified_span_present")

    if verdict == "SUPPORTED" and not support:
        verdict = "INSUFFICIENT"
        flags.append("no_verified_supporting_span")
    elif verdict == "CONTRADICTED" and not contradict:
        verdict = "INSUFFICIENT"
        flags.append("no_verified_contradicting_span")
    elif verdict == "NO_EVIDENCE" and support:
        verdict = "INSUFFICIENT"
        flags.append("no_evidence_but_support_verified")

    rate = (len(unverified) / len(results)) if results else 0.0

    return VerifiedJudgement(
        judgement=judgement,
        final_verdict=verdict,
        final_state=judgement.longitudinal_state,
        span_results=results,
        changed=verdict != judgement.verdict,
        flags=flags,
        hallucinated_span_rate=rate,
    )
