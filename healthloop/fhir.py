"""FHIR R4 artifact builders for the routing engine.

These emit minimal, valid-shaped R4 JSON: provider-side resources
(ServiceRequest, CarePlan, Task) plus one clearly tagged *simulated* payer
ClaimResponse. They are not a full implementation of each resource; they carry
the fields that make the artifact meaningful (status, intent, subject, code,
reason) and nothing speculative.

Nothing here grants prior authorization. Authorization is a payer artifact
(ClaimResponse with use=preauthorization and a preAuthRef), and a provider
cannot issue one - the ClaimResponse produced here is a local simulation,
tagged urn:healthloop:simulation|simulated_payer_response so it can never be
mistaken for a real payer reply.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

ICD10 = "http://hl7.org/fhir/sid/icd-10-cm"
LOINC = "http://loinc.org"
SIMULATION_TAG = {
    "system": "urn:healthloop:simulation",
    "code": "simulated_payer_response",
    "display": "Simulated payer response, not issued by a payer",
}
ENGINE_DISPLAY = "health-loop adjudication engine"


def patient_ref(patient_id: str = "example") -> Dict[str, str]:
    return {"reference": f"Patient/{patient_id}"}


def icd10_reason(code: str, display: str = "") -> Dict[str, Any]:
    reason: Dict[str, Any] = {"coding": [{"system": ICD10, "code": code}]}
    if display:
        reason["text"] = display
    return reason


def _codeable(text: str, loinc: Optional[str] = None) -> Dict[str, Any]:
    concept: Dict[str, Any] = {"text": text}
    if loinc:
        concept["coding"] = [{"system": LOINC, "code": loinc, "display": text}]
    return concept


def service_request(
    *,
    resource_id: str,
    as_of: str,
    icd10: str,
    code_text: str,
    loinc: Optional[str] = None,
    patient_id: str = "example",
    note: Optional[str] = None,
) -> Dict[str, Any]:
    resource: Dict[str, Any] = {
        "resourceType": "ServiceRequest",
        "id": resource_id,
        "status": "active",
        "intent": "order",
        "priority": "routine",
        "code": _codeable(code_text, loinc),
        "subject": patient_ref(patient_id),
        "authoredOn": as_of,
        "reasonCode": [icd10_reason(icd10)],
        "requester": {"display": ENGINE_DISPLAY},
    }
    if note:
        resource["note"] = [{"text": note}]
    return resource


def claim_response(
    *,
    resource_id: str,
    created: str,
    preauth_ref: str,
    patient_id: str = "example",
) -> Dict[str, Any]:
    return {
        "resourceType": "ClaimResponse",
        "id": resource_id,
        "meta": {"tag": [SIMULATION_TAG]},
        "status": "active",
        "type": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/claim-type",
                    "code": "professional",
                }
            ]
        },
        "use": "preauthorization",
        "patient": patient_ref(patient_id),
        "created": created,
        "insurer": {"display": "Simulated payer (not a real payer)"},
        "requestor": {"display": ENGINE_DISPLAY},
        "outcome": "complete",
        "preAuthRef": preauth_ref,
        "disposition": (
            "Simulated preauthorization response generated locally by the routing "
            "engine. It is not issued by a payer and carries no authorization."
        ),
    }


def care_plan(
    *,
    resource_id: str,
    created: str,
    start: str,
    end: str,
    title: str,
    description: str,
    activity_text: str,
    loinc: Optional[str] = None,
    patient_id: str = "example",
) -> Dict[str, Any]:
    return {
        "resourceType": "CarePlan",
        "id": resource_id,
        "status": "active",
        "intent": "plan",
        "title": title,
        "description": description,
        "subject": patient_ref(patient_id),
        "created": created,
        "period": {"start": start, "end": end},
        "activity": [
            {
                "detail": {
                    "kind": "ServiceRequest",
                    "status": "scheduled",
                    "code": _codeable(activity_text, loinc),
                    "scheduledPeriod": {"start": start, "end": end},
                }
            }
        ],
    }


def task(
    *,
    resource_id: str,
    authored_on: str,
    code: str,
    code_text: str,
    owner_display: str,
    status: str = "requested",
    patient_id: str = "example",
    focus: Optional[str] = None,
    reason: Optional[Dict[str, Any]] = None,
    inputs: Optional[List[Tuple[str, str]]] = None,
    business_status: Optional[str] = None,
    notes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    resource: Dict[str, Any] = {
        "resourceType": "Task",
        "id": resource_id,
        "status": status,
        "intent": "order",
        "priority": "routine",
        "code": {"coding": [{"system": "urn:healthloop:task", "code": code}], "text": code_text},
        "for": patient_ref(patient_id),
        "authoredOn": authored_on,
        "requester": {"display": ENGINE_DISPLAY},
        "owner": {"display": owner_display},
    }
    if focus:
        resource["focus"] = {"reference": focus}
    if reason:
        resource["reasonCode"] = [reason]
    if inputs:
        resource["input"] = [
            {"type": {"text": label}, "valueString": value} for label, value in inputs
        ]
    if business_status:
        resource["businessStatus"] = {"text": business_status}
    if notes:
        resource["note"] = [{"text": note} for note in notes]
    return resource
