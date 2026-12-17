"""Deterministic longitudinal-state resolvers from structured data.

The model proposes a longitudinal state; these resolvers recompute it from
observations and orders where a condition has a mechanical definition. When a
resolver has enough data, its answer wins and a disagreement is logged. When it
does not, the model state stands and is labelled `model_only`.

Important: the thresholds below are illustrative placeholders for the demo, not
clinical guidance. Replace them with your institution's criteria before using any
of this on real data.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

Observation = Dict[str, Any]


def _d(value: str) -> date:
    return date.fromisoformat(value)


def _series(observations: List[Observation], code: str) -> List[Observation]:
    return sorted((o for o in observations if o.get("code") == code), key=lambda o: o["date"])


def _within(value: str, as_of: str, days: int) -> bool:
    return (_d(as_of) - _d(value)) <= timedelta(days=days)


def resolve_ckd(observations: List[Observation], as_of: str) -> Optional[Dict[str, str]]:
    series = _series(observations, "egfr")
    if len(series) < 2:
        return None

    latest = series[-1]
    prior_lows = [o for o in series[:-1] if float(o["value"]) < 60]

    if float(latest["value"]) >= 60 and prior_lows:
        return {
            "state": "TRANSIENT_RESOLVED",
            "basis": (
                f"latest eGFR {latest['value']} on {latest['date']}; "
                f"{len(prior_lows)} earlier value(s) below 60"
            ),
        }

    if float(latest["value"]) < 60:
        lows = [o for o in series if float(o["value"]) < 60]
        if len(lows) >= 2:
            return {
                "state": "ACTIVE_CONFIRMED",
                "basis": f"{len(lows)} eGFR values below 60; latest {latest['value']} on {latest['date']}",
            }
        return {
            "state": "INDETERMINATE",
            "basis": "single low eGFR; chronicity not established",
        }

    return None


def resolve_diabetes(observations: List[Observation], orders: List[Dict[str, Any]], as_of: str) -> Optional[Dict[str, str]]:
    recent = [o for o in _series(observations, "a1c") if _within(o["date"], as_of, 365)]
    if not recent:
        return None

    latest = recent[-1]
    value = float(latest["value"])
    if value >= 6.5:
        return {
            "state": "ACTIVE_CONFIRMED",
            "basis": f"A1c {value} on {latest['date']} within 365 days",
        }
    return None


def resolve_for_code(
    code: str,
    observations: List[Observation],
    orders: List[Dict[str, Any]],
    as_of: str,
) -> Optional[Dict[str, str]]:
    if code.upper().startswith("N18"):
        return resolve_ckd(observations, as_of)
    if code.upper().startswith("E11"):
        return resolve_diabetes(observations, orders, as_of)
    return None


def merge_state(
    model_state: str,
    rule: Optional[Dict[str, str]],
) -> tuple[str, str, List[str]]:
    """Return (final_state, source, flags)."""
    if rule is None:
        return model_state, "model_only", []

    rule_state = rule["state"]
    if rule_state == model_state:
        return model_state, "rules_agree", []

    return rule_state, "rules_override", ["rule_state_overrides_model"]
