"""Offline demo: model verdict -> span verification -> deterministic state -> action label.

Runs on recorded model output so the harness works with no endpoint and no PHI.
The action labels are illustrative only; the routing engine is a separate artifact.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from healthloop.dispositions import action_for
from healthloop.resolvers import merge_state, resolve_for_code
from healthloop.schema import CodeJudgement
from healthloop.verify import apply_verification

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def run_case(case: Dict[str, Any]) -> Dict[str, Any]:
    judgement = CodeJudgement.model_validate(case["mock_model_output"])
    docs = {d["doc_id"]: d["text"] for d in case["docs"]}

    verified = apply_verification(judgement, docs)

    as_of = max(d["timestamp"] for d in case["docs"])
    rule = resolve_for_code(
        case["candidate_code"],
        case.get("observations", []),
        case.get("orders", []),
        as_of,
    )
    final_state, state_source, state_flags = merge_state(verified.final_state, rule)

    doc_stamps = {d["doc_id"]: d["timestamp"] for d in case["docs"]}

    return {
        "case_id": case["case_id"],
        "code": case["candidate_code"],
        "model_verdict": judgement.verdict,
        "final_verdict": verified.final_verdict,
        "model_state": judgement.longitudinal_state,
        "final_state": final_state,
        "state_source": state_source,
        "action": action_for(verified.final_verdict, final_state),
        "hallucinated_span_rate": round(verified.hallucinated_span_rate, 2),
        "flags": verified.flags + state_flags,
        "rule_basis": (rule or {}).get("basis", ""),
        "spans": [
            {
                "source_doc_id": result.span.source_doc_id,
                "exact_quote": result.span.exact_quote,
                "timestamp": doc_stamps.get(result.span.source_doc_id),
                "clinical_role": result.span.clinical_role,
                "match_kind": result.match_kind,
            }
            for result in verified.span_results
        ],
    }


def run_all() -> List[Dict[str, Any]]:
    rows = []
    for path in sorted(FIXTURES.glob("case_*.json")):
        rows.append(run_case(json.loads(path.read_text())))
    return rows


def main() -> None:
    rows = run_all()
    if "--json" in sys.argv:
        print(json.dumps(rows, indent=2))
        return

    for row in rows:
        print(f"\n{row['case_id']}  ({row['code']})")
        print(f"  model verdict   : {row['model_verdict']}")
        print(f"  verified verdict: {row['final_verdict']}")
        print(f"  state           : {row['model_state']} -> {row['final_state']} [{row['state_source']}]")
        print(f"  action label    : {row['action']}")
        print(f"  bad span rate   : {row['hallucinated_span_rate']}")
        print(f"  flags           : {', '.join(row['flags']) or 'none'}")
        if row["rule_basis"]:
            print(f"  rule basis      : {row['rule_basis']}")


if __name__ == "__main__":
    main()
