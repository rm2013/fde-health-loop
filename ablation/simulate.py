"""Error-injection model used as a test double for the ablation harness.

This is NOT a model and NOT a result. It exists so the runner, verifier, resolver,
and metrics can be exercised end-to-end with no endpoint and no PHI.

Every number it produces is generated from the gold label plus an arm-specific
error rate declared below. Those rates are assumptions, not measurements. When you
point the runner at a real model, this file is not used.
"""

from __future__ import annotations

import hashlib
import random
from typing import Any, Dict, List

VERDICTS = ("SUPPORTED", "CONTRADICTED", "INSUFFICIENT", "NO_EVIDENCE")
STATES = (
    "ACTIVE_CONFIRMED",
    "TRANSIENT_RESOLVED",
    "HISTORICAL_INACTIVE",
    "CONFLICTING",
    "INDETERMINATE",
)

# Assumed per-arm behaviour of the test double. Assumptions, not findings.
VERDICT_ACCURACY = {
    "full_record": 0.88,
    "distractor": 0.74,
    "retrieval_window": 0.62,
    "single_note": 0.55,
}
STATE_ACCURACY = {
    "full_record": 0.86,
    "distractor": 0.72,
    "retrieval_window": 0.48,
    "single_note": 0.40,
}
FABRICATION_RATE = {
    "full_record": 0.06,
    "distractor": 0.14,
    "retrieval_window": 0.18,
    "single_note": 0.22,
}

FABRICATED_QUOTE = "clinically confirmed and actively managed at every encounter"


def _rng(case_id: str, arm: str, repeat: int) -> random.Random:
    digest = hashlib.sha256(f"{case_id}|{arm}|{repeat}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _alternate(value: str, options: List[str], rng: random.Random) -> str:
    others = [option for option in options if option != value]
    return rng.choice(others)


def _quote_from(docs: List[Dict[str, str]]) -> str:
    for doc in docs:
        text = doc.get("text", "").strip()
        if not text:
            continue
        snippet = text.split(". ")[0]
        return snippet[:180]
    return ""


class SimulatedModel:
    def judge(self, messages: List[Dict[str, str]], ctx: Dict[str, Any] | None = None) -> Dict[str, Any]:
        assert ctx is not None, "SimulatedModel needs run context"
        case_id = ctx["case_id"]
        arm = ctx["arm"]
        repeat = ctx["repeat"]
        gold = ctx["gold"]
        docs = ctx.get("visible_docs", [])

        rng = _rng(case_id, arm, repeat)

        verdict = gold["verdict"]
        if rng.random() > VERDICT_ACCURACY[arm]:
            verdict = _alternate(verdict, list(VERDICTS), rng)

        state = gold["state"]
        if rng.random() > STATE_ACCURACY[arm]:
            state = _alternate(state, list(STATES), rng)

        role = "contradicts" if verdict == "CONTRADICTED" else "supports"
        spans: List[Dict[str, str]] = []

        if verdict in ("SUPPORTED", "CONTRADICTED"):
            fabricate = rng.random() < FABRICATION_RATE[arm] or not docs
            include_real = True
            if fabricate:
                spans.append(
                    {
                        "source_doc_id": docs[0]["doc_id"] if docs else "unknown",
                        "exact_quote": FABRICATED_QUOTE,
                        "clinical_role": role,
                    }
                )
                # Sometimes the fabricated quote is the only evidence offered, so
                # the verifier's downgrade path is exercised rather than shadowed
                # by an accompanying valid quote.
                include_real = bool(docs) and rng.random() < 0.4

            if include_real:
                quote = _quote_from(docs)
                if quote:
                    spans.append(
                        {
                            "source_doc_id": docs[0]["doc_id"],
                            "exact_quote": quote,
                            "clinical_role": role,
                        }
                    )

        return {
            "code": ctx["candidate_code"],
            "verdict": verdict,
            "longitudinal_state": state,
            "evidence_spans": spans,
            "meat_audit": {"monitor": rng.random() < 0.6, "evaluate": rng.random() < 0.5,
                            "assess": rng.random() < 0.5, "treat": rng.random() < 0.4},
            "rationale": f"simulated response for arm={arm}",
            "model_confidence": "medium",
        }
