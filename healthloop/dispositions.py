"""Disposition mapping shared by the demo, the runner, and the ablations.

A verdict alone is not the operative output. A code can be SUPPORTED by the record
and still be wrong to bill, because the condition resolved. Disposition combines
verdict with longitudinal state into the action a system would actually take, and
it is the unit the ablation scores.
"""

from __future__ import annotations

DISPOSITIONS = (
    "bill_as_active",
    "do_not_bill_as_active",
    "hold_for_review",
    "route_to_cdi_query",
    "prebill_removal_candidate",
)


def action_for(verdict: str, state: str) -> str:
    if verdict == "INSUFFICIENT":
        return "route_to_cdi_query"
    if verdict in ("CONTRADICTED", "NO_EVIDENCE"):
        return "prebill_removal_candidate"
    if state == "ACTIVE_CONFIRMED":
        return "bill_as_active"
    if state in ("TRANSIENT_RESOLVED", "HISTORICAL_INACTIVE"):
        return "do_not_bill_as_active"
    return "hold_for_review"
