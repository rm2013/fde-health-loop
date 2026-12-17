"""Structured IR for per-code clinical support adjudication.

Design notes
------------
1. Four verdicts, not three. "INSUFFICIENT" (record is silent or ambiguous) is
   kept separate from "NO_EVIDENCE" (record affirmatively lacks the condition)
   and from "CONTRADICTED" (record affirms the opposite). Collapsing them is the
   path from a documentation gap to a false downcode.
2. `clinical_accompaniment` is deliberately NOT a field on this model. Whether a
   diagnosis is accompanied by orders, labs, or medication changes must be
   computed from structured data by the engine. Asking the same model that judges
   support to also notice resource use makes the KPI self-fulfilling.
3. `meat_audit` is carried for CDI audit alignment only. It never gates a verdict
   and never gates money: MEAT is satisfied by a single element, including merely
   referencing a lab, so it cannot establish that a condition is active or true.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

Verdict = Literal["SUPPORTED", "CONTRADICTED", "INSUFFICIENT", "NO_EVIDENCE"]
LongitudinalState = Literal[
    "ACTIVE_CONFIRMED",
    "TRANSIENT_RESOLVED",
    "HISTORICAL_INACTIVE",
    "CONFLICTING",
    "INDETERMINATE",
]
ClinicalRole = Literal["supports", "contradicts", "context"]


class EvidenceSpan(BaseModel):
    source_doc_id: str = Field(min_length=1)
    exact_quote: str = Field(min_length=3, max_length=800)
    timestamp: Optional[str] = None
    clinical_role: ClinicalRole = "supports"


class MeatAudit(BaseModel):
    """Non-gating audit alignment flags."""

    monitor: bool = False
    evaluate: bool = False
    assess: bool = False
    treat: bool = False

    def any_element(self) -> bool:
        return any((self.monitor, self.evaluate, self.assess, self.treat))


class CodeJudgement(BaseModel):
    code: str = Field(min_length=1)
    code_system: str = "ICD10CM"
    verdict: Verdict
    longitudinal_state: LongitudinalState
    evidence_spans: List[EvidenceSpan] = Field(default_factory=list)
    meat_audit: MeatAudit = Field(default_factory=MeatAudit)
    rationale: str = ""
    model_confidence: Literal["high", "medium", "low"] = "low"

    @model_validator(mode="after")
    def _assertive_verdicts_need_spans(self) -> "CodeJudgement":
        if self.verdict in ("SUPPORTED", "CONTRADICTED") and not self.evidence_spans:
            raise ValueError(f"{self.verdict} requires at least one evidence span")
        return self
