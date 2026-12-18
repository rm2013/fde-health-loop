"""Artifact 2 demo: adjudication -> routing -> FHIR artifacts -> day-14 replay.

Runs the same three recorded fixtures as demo.py, routes each adjudicated code
with the deterministic engine, and for the billable-active case replays day 14
both ways: the follow-up completed and the follow-up missed. Offline, no
endpoint, no PHI.

    python3 demo_engine.py
    python3 demo_engine.py --json
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List

from demo import FIXTURES, run_case
from healthloop import fhir
from healthloop.ccda import clinical_document
from healthloop.replay import replay_day14
from healthloop.routing import route
from healthloop.x12 import to_278

# Illustrative only: the reserve is a policy proposal, not money moved.
RESERVE_AMOUNT_USD = 1200.0


def example_followup_event(decision: Dict[str, Any]) -> Dict[str, Any]:
    protocol = decision["followup"]
    code: Dict[str, Any] = {"text": protocol["label"]}
    if protocol.get("loinc"):
        code["coding"] = [
            {"system": fhir.LOINC, "code": protocol["loinc"], "display": protocol["label"]}
        ]
    return {
        "resourceType": "Observation",
        "id": "obs-day14-followup",
        "status": "final",
        "code": code,
        "effectiveDateTime": protocol["due"],
    }


def run_all() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for path in sorted(FIXTURES.glob("case_*.json")):
        case = json.loads(path.read_text())
        adjudication = run_case(case)
        decision = route(case, adjudication, claim_amount_usd=RESERVE_AMOUNT_USD)

        row: Dict[str, Any] = {"decision": decision.to_dict(), "replays": []}
        row["interop"] = {
            "x12_278": to_278(decision),
            "ccda": clinical_document(decision),
        }
        if decision.route == "active_billable":
            closed = replay_day14(decision, [example_followup_event(decision.to_dict())])
            escalated = replay_day14(decision, [])
            row["replays"] = [closed.to_dict(), escalated.to_dict()]
        rows.append(row)
    return rows


def main() -> None:
    rows = run_all()
    if "--json" in sys.argv:
        print(json.dumps(rows, indent=2))
        return

    for row in rows:
        decision = row["decision"]
        print(f"\n{decision['case_id']}  ({decision['code']})")
        print(f"  verdict     : {decision['verdict']}   state: {decision['state']}")
        print(f"  disposition : {decision['disposition']}")
        print(f"  route       : {decision['route']}")
        print(f"  artifacts   : {', '.join(a['resourceType'] for a in decision['artifacts'])}")
        interop = row["interop"]
        x12 = interop["x12_278"]
        x12_text = (
            f"X12 278 ({x12.count('ST*278')} transactions)"
            if x12
            else "no X12 278 (nothing submitted to a payer)"
        )
        print(f"  interop     : {x12_text}; C-CDA {len(interop['ccda']):,} chars")

        reserve = decision["reserve"]
        if reserve.get("amount_usd") is not None:
            detail = f" (${reserve['amount_usd']:.2f}; policy proposal)"
        else:
            detail = ""
        print(f"  reserve     : {reserve['status']}{detail}")
        for note in decision["notes"]:
            print(f"  note        : {note}")
        for replay in row["replays"]:
            print(f"  day-14 [{replay['loop_status']:<9}] reserve -> {replay['reserve']['status']}")
            for line in replay["log"]:
                print(f"      {line}")


if __name__ == "__main__":
    main()
