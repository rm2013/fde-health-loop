"""Day-14 replay for the reserve branch.

Given a RoutingDecision whose route is ``active_billable``, replay what happens
when the follow-up window closes. Two outcomes are demonstrated:

* the protocol event arrives (a FHIR Observation or MedicationDispense): the
  provider-internal reserve is released, the follow-up Task is completed, and
  the loop is logged closed;
* nothing arrives: the reserve is NOT clawed back from the provider and the
  patient is NOT billed. The loop escalates to care-navigation / SDOH outreach,
  because non-completion is usually a transport, scheduling, cost, or language
  problem, not a compliance problem.

The reserve is a policy proposal, not a payment withhold; see
routing.RESERVE_CAVEAT. Events dated after the window are logged as late and do
not close the loop at replay time.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from . import fhir
from .routing import RoutingDecision, resource_id


@dataclass
class ReplayOutcome:
    case_id: str
    code: str
    window_end: str
    matched_event_id: Optional[str]
    late_event_ids: List[str]
    reserve: Dict[str, Any]
    loop_status: str
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    log: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _event_codes(event: Dict[str, Any]) -> List[str]:
    resource = event.get("resourceType")
    if resource == "Observation":
        concept = event.get("code", {})
    elif resource == "MedicationDispense":
        concept = event.get("medicationCodeableConcept", {})
    else:
        return []
    codes = [coding.get("code", "") for coding in concept.get("coding", [])]
    codes.append(concept.get("text", ""))
    return [code for code in codes if code]


def _event_date(event: Dict[str, Any]) -> Optional[str]:
    return (
        event.get("effectiveDateTime")
        or event.get("whenHandedOver")
        or event.get("recorded")
    )


def _matches(protocol: Dict[str, Any], event: Dict[str, Any]) -> bool:
    wanted = [token.lower() for token in protocol.get("match", [])]
    if not wanted:
        return False
    for code in _event_codes(event):
        code_lower = code.lower()
        if any(token in code_lower for token in wanted):
            return True
    return False


def _artifact_id(decision: RoutingDecision, resource_type: str) -> Optional[str]:
    for artifact in decision.artifacts:
        if artifact.get("resourceType") == resource_type:
            return artifact.get("id")
    return None


def replay_day14(
    decision: RoutingDecision,
    events: Sequence[Dict[str, Any]],
    *,
    patient_id: str = "example",
) -> ReplayOutcome:
    """Replay day 14 for a billable-active decision.

    ``events`` are FHIR resources that arrived during the window (Observation,
    MedicationDispense). The first matching, on-time event closes the loop;
    otherwise the loop escalates.
    """
    if decision.route != "active_billable":
        raise ValueError(
            f"day-14 replay only applies to active_billable routes, got {decision.route}"
        )

    window_end = decision.followup["due"]
    plan_id = _artifact_id(decision, "CarePlan")

    matched: Optional[Dict[str, Any]] = None
    late: List[str] = []
    for event in events:
        if not _matches(decision.followup, event):
            continue
        when = _event_date(event)
        event_id = event.get("id", "unnamed-event")
        if when and when[:10] > window_end:
            late.append(event_id)
            continue
        matched = event
        break

    log: List[str] = []
    artifacts: List[Dict[str, Any]] = []

    if matched is not None:
        event_id = matched.get("id", "unnamed-event")
        codes = ", ".join(_event_codes(matched)) or "no coded value"
        reserve = {**decision.reserve, "status": "released"}
        log.append(f"Day-14 replay at {window_end}: matched {event_id} ({codes}).")
        log.append("Reserve released; the follow-up actually happened.")
        log.append("Loop closed.")
        artifacts.append(
            fhir.task(
                resource_id=resource_id("Task", decision.case_id, decision.code, "closed"),
                authored_on=window_end,
                code="care-gap-followup",
                code_text="Follow-up completed; release reserve",
                owner_display="Care coordinator",
                status="completed",
                patient_id=patient_id,
                focus=f"CarePlan/{plan_id}" if plan_id else None,
                business_status="closed_loop",
                notes=[
                    f"Matched event {event_id}.",
                    "Reserve released. No further outreach is generated.",
                ],
            )
        )
        loop_status = "closed"
    else:
        reserve = {**decision.reserve, "status": "escalated_to_navigation"}
        log.append(f"Day-14 replay at {window_end}: no matching follow-up event.")
        log.append("Reserve is not clawed back and the patient is not billed.")
        log.append("Loop escalated to care navigation; not closed.")
        if late:
            log.append(f"Late events ignored at replay time: {', '.join(late)}.")
        artifacts.append(
            fhir.task(
                resource_id=resource_id("Task", decision.case_id, decision.code, "navigation"),
                authored_on=window_end,
                code="sdoh-navigation",
                code_text="Outreach: follow-up not completed",
                owner_display="Care navigator / social work",
                patient_id=patient_id,
                focus=f"CarePlan/{plan_id}" if plan_id else None,
                business_status="patient_noncompletion",
                notes=[
                    "Do not bill the patient. Do not claw back the provider reserve.",
                    "Check transport, scheduling, cost, language, and caregiver barriers.",
                    "Re-offer the follow-up before any further billing decision.",
                ],
            )
        )
        loop_status = "escalated"

    return ReplayOutcome(
        case_id=decision.case_id,
        code=decision.code,
        window_end=window_end,
        matched_event_id=(matched.get("id") if matched else None),
        late_event_ids=late,
        reserve=reserve,
        loop_status=loop_status,
        artifacts=artifacts,
        log=log,
    )
