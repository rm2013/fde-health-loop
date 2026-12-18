"""Human-in-the-loop workflow over routed adjudications.

The routing engine is deterministic, but several of its outputs are proposals a
human must act on: approve a pre-bill bundle, send a CDI query, approve a
removal, or replay day 14. This module turns RoutingDecisions into a small work
queue with an explicit state machine and an auditable ledger.

Item kinds:

* ``routing`` - one per adjudicated code. Allowed actions depend on the route.
* ``day14``   - created only after a billable-active bundle is approved. The
                reviewer replays the follow-up window: completed releases the
                reserve and closes the loop; missed escalates to care
                navigation with no clawback and no patient billing.

State is a JSON file (status + history per item), so the queue survives a
restart. The decisions themselves are rebuilt deterministically at startup;
only human actions are persisted.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import fhir
from .ccda import clinical_document
from .replay import replay_day14
from .routing import RoutingDecision
from .x12 import to_278

RESERVE_AMOUNT_USD = 1200.0

ACTION_LABELS: Dict[str, str] = {
    "approve_prebill": "Approve pre-bill bundle",
    "send_to_cdi": "Send to CDI",
    "hold": "Hold for more review",
    "send_cdi_query": "Send CDI query",
    "documentation_sufficient": "Documentation sufficient",
    "approve_removal": "Approve removal / quarantine",
    "keep_for_review": "Keep for review",
    "acknowledge": "Acknowledge",
    "approve_bill": "Approve billing",
    "followup_completed": "Follow-up completed",
    "followup_missed": "Follow-up missed",
}

ROUTE_ACTIONS: Dict[str, Tuple[str, ...]] = {
    "active_billable": ("approve_prebill", "send_to_cdi", "hold"),
    "cdi_restraint": ("send_cdi_query", "documentation_sufficient", "hold"),
    "prebill_removal": ("approve_removal", "keep_for_review"),
    "inactive_supported": ("acknowledge", "send_to_cdi"),
    "human_review": ("approve_bill", "send_to_cdi", "hold"),
}

ROUTE_TITLES: Dict[str, str] = {
    "active_billable": "Pre-bill bundle awaiting approval",
    "cdi_restraint": "Restraint gate: resolve documentation",
    "prebill_removal": "Pre-bill removal / quarantine",
    "inactive_supported": "Supported but inactive: documentation note",
    "human_review": "Human review required",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class HistoryEntry:
    at: str
    action: str
    label: str
    reviewer: str = ""
    note: str = ""
    detail: Dict[str, Any] = field(default_factory=dict)


@dataclass
class WorkItem:
    id: str
    kind: str  # routing | day14
    case_id: str
    code: str
    code_display: str
    route: str
    title: str
    status: str = "pending"  # pending | in_review | actioned
    payload: Dict[str, Any] = field(default_factory=dict)
    history: List[HistoryEntry] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def decision_key(case_id: str, code: str) -> str:
    return f"{case_id}:{code}"


def routing_item_id(case_id: str, code: str) -> str:
    return f"{decision_key(case_id, code)}:routing"


def day14_item_id(case_id: str, code: str) -> str:
    return f"{decision_key(case_id, code)}:day14"


def item_from_decision(
    case: Dict[str, Any],
    adjudication: Dict[str, Any],
    decision: RoutingDecision,
) -> WorkItem:
    return WorkItem(
        id=routing_item_id(decision.case_id, decision.code),
        kind="routing",
        case_id=decision.case_id,
        code=decision.code,
        code_display=decision.code_display,
        route=decision.route,
        title=ROUTE_TITLES.get(decision.route, decision.route),
        payload={
            "verdict": decision.verdict,
            "state": decision.state,
            "disposition": decision.disposition,
            "reserve": decision.reserve,
            "followup": decision.followup,
            "artifacts": decision.artifacts,
            "notes": decision.notes,
            "flags": adjudication.get("flags", []),
            "spans": adjudication.get("spans", []),
            "x12_278": to_278(decision),
            "ccda": clinical_document(decision),
        },
    )


class Workflow:
    """Queue of human actions over deterministic routing decisions."""

    def __init__(
        self,
        entries: Sequence[Tuple[Dict[str, Any], Dict[str, Any], RoutingDecision]],
        state_path: Optional[Path] = None,
        now: Optional[Callable[[], str]] = None,
    ) -> None:
        self.now = now or _utc_now
        self.state_path = Path(state_path) if state_path else None
        self.items: Dict[str, WorkItem] = {}
        self.decisions: Dict[str, RoutingDecision] = {}

        for case, adjudication, decision in entries:
            self.decisions[decision_key(decision.case_id, decision.code)] = decision
            item = item_from_decision(case, adjudication, decision)
            self.items[item.id] = item

        self._load()

    # -- state -----------------------------------------------------------

    def _load(self) -> None:
        if not self.state_path or not self.state_path.is_file():
            return
        saved = json.loads(self.state_path.read_text())
        for item_id, state in saved.get("items", {}).items():
            if item_id not in self.items and item_id.endswith(":day14"):
                key = item_id[: -len(":day14")]
                decision = self.decisions.get(key)
                if decision is not None:
                    self._ensure_day14(decision)
            item = self.items.get(item_id)
            if item is None:
                continue
            item.status = state.get("status", item.status)
            item.history = [HistoryEntry(**entry) for entry in state.get("history", [])]
            if "outcome" in state:
                item.payload["outcome"] = state["outcome"]

    def _save(self) -> None:
        if not self.state_path:
            return
        items: Dict[str, Any] = {}
        for item_id, item in self.items.items():
            # Day-14 items exist only because a human approved the bundle, so
            # they are persisted even while pending. Plain items are persisted
            # once someone touched them.
            if item.status == "pending" and not item.history and item.kind != "day14":
                continue
            entry: Dict[str, Any] = {
                "status": item.status,
                "history": [asdict(h) for h in item.history],
            }
            if "outcome" in item.payload:
                entry["outcome"] = item.payload["outcome"]
            items[item_id] = entry
        self.state_path.write_text(json.dumps({"version": 1, "items": items}, indent=2))

    # -- queue -----------------------------------------------------------

    def _get(self, item_id: str) -> WorkItem:
        item = self.items.get(item_id)
        if item is None:
            raise KeyError(f"unknown work item: {item_id}")
        return item

    def _ensure_day14(self, decision: RoutingDecision) -> WorkItem:
        item_id = day14_item_id(decision.case_id, decision.code)
        if item_id not in self.items:
            self.items[item_id] = WorkItem(
                id=item_id,
                kind="day14",
                case_id=decision.case_id,
                code=decision.code,
                code_display=decision.code_display,
                route=decision.route,
                title="Day-14 follow-up replay",
                payload={"followup": decision.followup, "reserve": decision.reserve},
            )
        return self.items[item_id]

    def allowed_actions(self, item: WorkItem) -> List[Dict[str, str]]:
        if item.status == "actioned":
            return []
        if item.kind == "day14":
            return [
                {"id": "followup_completed", "label": ACTION_LABELS["followup_completed"]},
                {"id": "followup_missed", "label": ACTION_LABELS["followup_missed"]},
            ]
        return [{"id": a, "label": ACTION_LABELS[a]} for a in ROUTE_ACTIONS.get(item.route, ())]

    def describe(self, item: WorkItem) -> Dict[str, Any]:
        data = item.to_dict()
        data["allowed_actions"] = self.allowed_actions(item)
        return data

    def queue(self) -> List[Dict[str, Any]]:
        order = {"pending": 0, "in_review": 1, "actioned": 2}
        items = sorted(self.items.values(), key=lambda i: (order.get(i.status, 3), i.id))
        return [self.describe(item) for item in items]

    # -- actions ---------------------------------------------------------

    def act(self, item_id: str, action: str, reviewer: str = "", note: str = "") -> WorkItem:
        item = self._get(item_id)
        if item.kind == "day14":
            raise ValueError("day-14 items are replayed, not actioned")
        allowed = {a["id"] for a in self.allowed_actions(item)}
        if action not in allowed:
            raise ValueError(f"action {action!r} not allowed for {item.id}")

        item.history.append(
            HistoryEntry(
                at=self.now(),
                action=action,
                label=ACTION_LABELS[action],
                reviewer=reviewer,
                note=note,
            )
        )
        item.status = "in_review" if action == "hold" else "actioned"
        if action == "approve_prebill":
            self._ensure_day14(self.decisions[decision_key(item.case_id, item.code)])
        self._save()
        return item

    def replay(self, item_id: str, outcome: str, reviewer: str = "", note: str = "") -> WorkItem:
        item = self._get(item_id)
        if item.kind != "day14":
            raise ValueError(f"{item_id} is not a day-14 item")
        if item.status == "actioned":
            raise ValueError(f"{item_id} has already been replayed")
        if outcome not in ("completed", "missed"):
            raise ValueError(f"unknown replay outcome: {outcome}")

        decision = self.decisions[decision_key(item.case_id, item.code)]
        events = [self._followup_event(decision)] if outcome == "completed" else []
        result = replay_day14(decision, events)

        item.history.append(
            HistoryEntry(
                at=self.now(),
                action=f"followup_{outcome}",
                label=ACTION_LABELS[f"followup_{outcome}"],
                reviewer=reviewer,
                note=note,
                detail=result.to_dict(),
            )
        )
        item.status = "actioned"
        item.payload["outcome"] = result.to_dict()
        self._save()
        return item

    @staticmethod
    def _followup_event(decision: RoutingDecision) -> Dict[str, Any]:
        protocol = decision.followup
        code: Dict[str, Any] = {"text": protocol["label"]}
        if protocol.get("loinc"):
            code["coding"] = [
                {"system": fhir.LOINC, "code": protocol["loinc"], "display": protocol["label"]}
            ]
        return {
            "resourceType": "Observation",
            "id": "hitl-day14-event",
            "status": "final",
            "code": code,
            "effectiveDateTime": protocol["due"],
        }
