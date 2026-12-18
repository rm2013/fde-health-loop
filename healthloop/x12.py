"""X12 278 (Health Care Services Review) export for a routing decision.

X12 EDI, not FHIR, is what payers actually adjudicate on: 837 claims, 835
remittance, 270/271 eligibility, 276/277 status, and 278 for prior
authorization. This module emits 278 interchanges from the same
RoutingDecision the FHIR builders consume - the internal IR does not change,
only the emission layer.

What is emitted, and what is not:

* ``active_billable``      -> a request interchange (UM + HI + DTP) followed by
                             a *simulated* responder interchange with
                             HCR*A1 (certified) carrying the same
                             preauthorization reference as the FHIR
                             ClaimResponse.
* ``cdi_restraint`` /
  ``human_review``         -> request + simulated HCR*A4 (pended), with the
                             documentation criteria in an MSG segment.
* ``prebill_removal`` /
  ``inactive_supported``   -> nothing. There is no prior-authorization
                             submission for a code that is not being billed;
                             the right payer interaction is a corrected claim
                             or none at all.

The response is an interchange we generate locally. It is not issued by a
payer and cannot grant authorization; every response carries an MSG segment
saying so. The 005010X217 implementation guide is assumed, and the envelopes
are minimal but valid in shape.
"""

from __future__ import annotations

from typing import List, Optional

from .routing import RoutingDecision

ELEMENT = "*"
COMPOSITE = ":"
TERMINATOR = "~"

_BILLABLE = "active_billable"
_HELD = ("cdi_restraint", "human_review")


def _clean(value: str, limit: int = 35) -> str:
    """X12 free text: upper case, no delimiters, bounded length."""
    text = " ".join(str(value).upper().split())
    for char in (ELEMENT, COMPOSITE, TERMINATOR, "\n", "\r"):
        text = text.replace(char, " ")
    return text[:limit].strip()


def _render(segments: List[str]) -> str:
    return (TERMINATOR + "\n").join(segments) + TERMINATOR


def _isa(sender: str, receiver: str, stamp: str, time: str, control: str) -> str:
    ymd = stamp.replace("-", "")[2:]
    return (
        "ISA*00*          *00*          *ZZ*"
        + _clean(sender, 15).ljust(15)
        + "*ZZ*"
        + _clean(receiver, 15).ljust(15)
        + f"*{ymd}*{time}*^*00501*{control}*0*T*:"
    )


def _interchange(
    segments: List[str],
    *,
    sender: str,
    receiver: str,
    stamp: str,
    time: str,
    control: int,
    st_control: str,
) -> str:
    envelope = [
        _isa(sender, receiver, stamp, time, f"{control:09d}"),
        f"GS*HI*{_clean(sender, 15)}*{_clean(receiver, 15)}*{stamp.replace('-', '')}*{time}*{control}*X*005010X217",
        f"ST*278*{st_control}",
    ]
    trailer = [
        f"SE*{len(segments) + 2}*{st_control}",
        f"GE*1*{control}",
        f"IEA*1*{control:09d}",
    ]
    return _render(envelope + segments + trailer)


def _preauth_ref(decision: RoutingDecision) -> Optional[str]:
    for artifact in decision.artifacts:
        if artifact.get("resourceType") == "ClaimResponse":
            return artifact.get("preAuthRef")
    return None


def _review_reasons(decision: RoutingDecision) -> List[str]:
    reasons: List[str] = []
    for artifact in decision.artifacts:
        if artifact.get("resourceType") != "Task":
            continue
        for item in artifact.get("input", []):
            value = item.get("valueString")
            if value:
                reasons.append(value)
    return reasons


def _patient_loop(icd10: str) -> List[str]:
    return [
        "HL*1**20*1",
        "NM1*PR*2*SIMULATED PAYER*****PI*99999",
        "HL*2*1*21*1",
        "NM1*1P*2*HEALTH LOOP ENGINE*****XX*1234567890",
        "HL*3*2*22*0",
        "NM1*IL*1*DOE*JOHN",
        "NM1*QC*1*DOE*JOHN",
        "UM*HS*1*1",
        f"HI*ABK:{icd10}",
    ]


def to_278(
    decision: RoutingDecision,
    *,
    stamp: Optional[str] = None,
    time: str = "1200",
    control_number: int = 1,
    sender: str = "HEALTHLOOP",
    receiver: str = "SIMPAYER",
) -> Optional[str]:
    """Return the 278 interchange(s), or None when no payer review exists."""
    if decision.route not in (_BILLABLE,) + _HELD:
        return None

    when = stamp or decision.as_of
    ymd = when.replace("-", "")
    reference = _clean(f"HL{decision.case_id}", 30)
    icd10 = _clean(decision.code, 8)

    request_segments = [
        f"BHT*0007*13*{reference}*{ymd}*{time}*DG",
        *_patient_loop(icd10),
        f"DTP*472*D8*{ymd}",
    ]
    request = _interchange(
        request_segments,
        sender=sender,
        receiver=receiver,
        stamp=when,
        time=time,
        control=control_number,
        st_control=f"{control_number:04d}",
    )

    if decision.route == _BILLABLE:
        action = "A1"
        message = "SIMULATED RESPONSE - NOT ISSUED BY A PAYER."
        auth_ref = _preauth_ref(decision) or "SIM-PA-UNKNOWN"
    else:
        action = "A4"
        reasons = " ".join(_review_reasons(decision))
        message = _clean(
            "SIMULATED RESPONSE - NOT ISSUED BY A PAYER. PENDED - DOCUMENTATION REQUIRED: "
            + (reasons or "CLARIFY DOCUMENTATION."),
            264,
        )
        auth_ref = _clean(f"PEND-{decision.case_id}", 35)

    response_segments = [
        f"BHT*0007*11*{reference}*{ymd}*{time}*DG",
        *_patient_loop(icd10),
        f"HCR*{action}*{auth_ref}",
        f"MSG*{message}",
    ]
    response = _interchange(
        response_segments,
        sender=receiver,
        receiver=sender,
        stamp=when,
        time=time,
        control=control_number + 1,
        st_control=f"{control_number + 1:04d}",
    )

    return request + "\n\n" + response
