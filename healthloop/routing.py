"""Deterministic routing from an adjudicated code to FHIR artifacts.

The model never decides money here. Input is the already-verified verdict,
longitudinal state, and flags from artifact 1; the rules below are fixed
Python:

* billable and active       -> provider ServiceRequest, *simulated* payer
                               ClaimResponse (use=preauthorization), follow-up
                               CarePlan and Task, plus a provider-internal
                               reserve record.
* insufficient/conflicting  -> CDI query Task carrying the missing evidence
                               criteria. Never a downcode, never a denial.
* contradicted/no evidence  -> pre-bill removal / quarantine Task with the
                               longitudinal timestamps of the cited documents.
* supported but inactive    -> not billed; documentation Task noting resolution.
* any other held state      -> human review Task.

The reserve is a policy proposal, not payment withholding: a real withhold is
a payer-provider contract term that needs legal and prompt-pay review, and it
punishes patients who cannot complete follow-up. The day-14 replay shows the
non-completion branch escalating to care navigation instead.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import fhir
from .dispositions import action_for

# Illustrative follow-up protocols, keyed by ICD-10-CM chapter prefix. Like the
# resolver thresholds these are placeholders, not clinical guidance.
FOLLOWUP_PROTOCOLS: Dict[str, Dict[str, Any]] = {
    "E11": {
        "label": "Repeat HbA1c",
        "loinc": "4548-4",
        "match": ["4548-4", "hba1c", "hemoglobin a1c"],
        "window_days": 14,
    },
    "E43": {
        "label": "Dietitian consult and weight tracking",
        "loinc": None,
        "match": ["dietitian", "nutrition", "weight"],
        "window_days": 14,
    },
    "N18": {
        "label": "Repeat BMP / eGFR",
        "loinc": "48642-3",
        "match": ["48642-3", "egfr", "bmp", "basic metabolic"],
        "window_days": 14,
    },
    "I50": {
        "label": "Repeat BMP and volume assessment",
        "loinc": "48642-3",
        "match": ["48642-3", "bmp", "basic metabolic"],
        "window_days": 14,
    },
    "J18": {
        "label": "Follow-up chest imaging",
        "loinc": None,
        "match": ["chest", "x-ray", "radiograph", "imaging"],
        "window_days": 14,
    },
}
DEFAULT_PROTOCOL: Dict[str, Any] = {
    "label": "Clinical follow-up within 14 days",
    "loinc": None,
    "match": [],
    "window_days": 14,
}

RESERVE_CAVEAT = (
    "Provider-internal reserve is a policy proposal, not payment withholding. "
    "Any real withhold needs payer-provider contract language, legal review and "
    "prompt-pay review; see README."
)


@dataclass
class RoutingDecision:
    case_id: str
    code: str
    code_display: str
    verdict: str
    state: str
    disposition: str
    route: str
    as_of: str
    followup: Dict[str, Any]
    reserve: Dict[str, Any]
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def protocol_for(code: str) -> Dict[str, Any]:
    for prefix, protocol in FOLLOWUP_PROTOCOLS.items():
        if code.upper().startswith(prefix):
            return dict(protocol)
    return dict(DEFAULT_PROTOCOL)


def resource_id(kind: str, case_id: str, code: str, suffix: str = "") -> str:
    digest = hashlib.sha256(f"{case_id}|{code}|{kind}|{suffix}".encode()).hexdigest()[:12]
    return f"{kind}-{digest}" if kind else digest


def _reserve(amount_usd: Optional[float], status: str) -> Dict[str, Any]:
    return {
        "kind": "provider_internal_reserve",
        "status": status,
        "amount_usd": amount_usd,
        "caveat": RESERVE_CAVEAT,
    }


def _missing_criteria(verdict: str, state: str, flags: Sequence[str]) -> List[str]:
    criteria: List[str] = []
    if "no_verified_supporting_span" in flags:
        criteria.append(
            "No cited supporting quote verified against its named document: supply a "
            "verbatim quote or confirm the condition is not documented."
        )
    if "no_verified_contradicting_span" in flags:
        criteria.append(
            "No cited contradicting quote verified: supply a verbatim quote or "
            "withdraw the contradiction."
        )
    if "no_evidence_but_support_verified" in flags:
        criteria.append(
            "Verdict said NO_EVIDENCE but a supporting quote verified: reconcile the "
            "verdict with the evidence."
        )
    if "unverified_span_present" in flags:
        criteria.append("At least one cited quote did not verify: withdraw or correct it.")
    if state == "CONFLICTING":
        criteria.append("Conflicting notes across encounters: reconcile which documentation governs.")
    if state == "INDETERMINATE":
        criteria.append("Longitudinal state indeterminate: clarify onset, course, or resolution dates.")
    if verdict == "INSUFFICIENT" and not criteria:
        criteria.append(
            "Record is silent or ambiguous: confirm whether the condition is "
            "documented, active, and code-specific."
        )
    return criteria or ["Clarify documentation for this code."]


def _timeline(case: Dict[str, Any], spans: Sequence[Dict[str, Any]]) -> List[str]:
    timestamps = {d["doc_id"]: d.get("timestamp", "unknown") for d in case.get("docs", [])}
    rows: List[str] = []
    for span in spans:
        doc_id = span.get("source_doc_id", "unknown")
        stamp = span.get("timestamp") or timestamps.get(doc_id, "unknown")
        rows.append(f"{doc_id}@{stamp} ({span.get('clinical_role', 'context')})")
    return rows


def route(
    case: Dict[str, Any],
    adjudication: Dict[str, Any],
    *,
    claim_amount_usd: Optional[float] = None,
    patient_id: str = "example",
    preauth_ref: Optional[str] = None,
) -> RoutingDecision:
    """Apply the fixed routing rules to one adjudicated code.

    `adjudication` is an artifact-1 result: final_verdict, final_state, flags,
    and optionally spans, state_source, rule_basis.
    """
    case_id = case["case_id"]
    code = case["candidate_code"]
    display = case.get("code_display", "")
    as_of = max((d["timestamp"] for d in case.get("docs", [])), default="1970-01-01")

    verdict = adjudication["final_verdict"]
    state = adjudication["final_state"]
    flags = list(adjudication.get("flags", []))
    spans = list(adjudication.get("spans", []))
    disposition = action_for(verdict, state)

    protocol = protocol_for(code)
    window = int(protocol["window_days"])
    due = (date.fromisoformat(as_of) + timedelta(days=window)).isoformat()
    followup = {
        "label": protocol["label"],
        "loinc": protocol.get("loinc"),
        "match": list(protocol.get("match", [])),
        "window_days": window,
        "due": due,
    }

    artifacts: List[Dict[str, Any]] = []
    notes: List[str] = []
    reserve = _reserve(None, "not_applicable")

    if disposition == "bill_as_active":
        route_name = "active_billable"
        service_id = resource_id("ServiceRequest", case_id, code)
        claim_id = resource_id("ClaimResponse", case_id, code)
        plan_id = resource_id("CarePlan", case_id, code)
        task_id = resource_id("Task", case_id, code, "followup")
        auth_ref = preauth_ref or f"SIM-PA-{resource_id('', case_id, code, 'preauth')}"

        artifacts.append(
            fhir.service_request(
                resource_id=service_id,
                as_of=as_of,
                icd10=code,
                code_text=protocol["label"],
                loinc=protocol.get("loinc"),
                patient_id=patient_id,
                note=(
                    "Follow-up order from the illustrative protocol table; "
                    "thresholds are placeholders, not clinical guidance."
                ),
            )
        )
        artifacts.append(
            fhir.claim_response(
                resource_id=claim_id,
                created=as_of,
                preauth_ref=auth_ref,
                patient_id=patient_id,
            )
        )
        artifacts.append(
            fhir.care_plan(
                resource_id=plan_id,
                created=as_of,
                start=as_of,
                end=due,
                title=f"{window}-day follow-up: {protocol['label']}",
                description=(
                    f"Close the health loop for {code}{f' ({display})' if display else ''}. "
                    "Due by the end of the window."
                ),
                activity_text=protocol["label"],
                loinc=protocol.get("loinc"),
                patient_id=patient_id,
            )
        )
        artifacts.append(
            fhir.task(
                resource_id=task_id,
                authored_on=as_of,
                code="care-gap-followup",
                code_text=f"Schedule and confirm: {protocol['label']}",
                owner_display="Care coordinator",
                patient_id=patient_id,
                focus=f"CarePlan/{plan_id}",
                reason=fhir.icd10_reason(code, display),
                business_status="awaiting_followup",
                notes=[f"Window closes {due}."],
            )
        )
        reserve = _reserve(claim_amount_usd, "reserved")
        notes.append(
            "Payer authorization is simulated: a provider cannot grant prior "
            "authorization. See ClaimResponse.meta.tag."
        )

    elif disposition == "route_to_cdi_query":
        route_name = "cdi_restraint"
        artifacts.append(
            fhir.task(
                resource_id=resource_id("Task", case_id, code, "cdi"),
                authored_on=as_of,
                code="cdi-query",
                code_text="Resolve documentation before any billing action",
                owner_display="CDI specialist",
                patient_id=patient_id,
                reason=fhir.icd10_reason(code, display),
                inputs=[("missing evidence", c) for c in _missing_criteria(verdict, state, flags)],
                business_status="restraint_gate",
                notes=[
                    "No downcode and no denial were emitted.",
                    f"State: {state}. Verdict: {verdict}.",
                ],
            )
        )
        notes.append("Restraint gate: the correct answer here is a question, not a decision.")

    elif disposition == "prebill_removal_candidate":
        route_name = "prebill_removal"
        timeline = _timeline(case, spans)
        artifacts.append(
            fhir.task(
                resource_id=resource_id("Task", case_id, code, "removal"),
                authored_on=as_of,
                code="prebill-removal",
                code_text="Remove or quarantine this code before claim submission",
                owner_display="Coding / compliance",
                patient_id=patient_id,
                reason=fhir.icd10_reason(code, display),
                business_status="quarantine_candidate",
                notes=[
                    f"Verdict {verdict} with state {state}.",
                    "Longitudinal evidence: " + ("; ".join(timeline) if timeline else "no spans carried"),
                ],
            )
        )
        notes.append("Removal is a documentation action, not a denial of care.")

    elif disposition == "do_not_bill_as_active":
        route_name = "inactive_supported"
        artifacts.append(
            fhir.task(
                resource_id=resource_id("Task", case_id, code, "inactive"),
                authored_on=as_of,
                code="documentation-note",
                code_text="Supported but not currently active: do not bill as active",
                owner_display="CDI specialist",
                patient_id=patient_id,
                reason=fhir.icd10_reason(code, display),
                business_status="do_not_bill_inactive",
                notes=[
                    f"Final state {state} (source: {adjudication.get('state_source', 'unknown')}).",
                    adjudication.get("rule_basis", "")
                    or "Longitudinal state is not active.",
                ],
            )
        )
        notes.append("No payer artifact: an inactive condition is not billed as active.")

    else:  # hold_for_review
        route_name = "human_review"
        artifacts.append(
            fhir.task(
                resource_id=resource_id("Task", case_id, code, "review"),
                authored_on=as_of,
                code="cdi-query",
                code_text="Human review required before a billing decision",
                owner_display="CDI specialist / physician advisor",
                patient_id=patient_id,
                reason=fhir.icd10_reason(code, display),
                inputs=[("review reason", c) for c in _missing_criteria(verdict, state, flags)],
                business_status="human_review",
                notes=[f"State {state} is not a billable active state."],
            )
        )

    return RoutingDecision(
        case_id=case_id,
        code=code,
        code_display=display,
        verdict=verdict,
        state=state,
        disposition=disposition,
        route=route_name,
        as_of=as_of,
        followup=followup,
        reserve=reserve,
        artifacts=artifacts,
        notes=notes,
    )
