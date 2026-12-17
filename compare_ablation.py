"""Side-by-side comparison of two ablation result files.

    python3 compare_ablation.py results/ablation_simulated.json results/ablation_live_sdk_gpt_5_4.json
    python3 compare_ablation.py a.json b.json --arm full_record

Prints per-arm metrics for each run with the delta, then lists the (case, arm) cells
whose disposition differs between the runs. It refuses to compare files with
different repeats or arm sets, because those are not the same experiment.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

METRICS: List[Tuple[str, str]] = [
    ("disposition_accuracy", "disp_acc"),
    ("verdict_accuracy", "verdict_acc"),
    ("abstention_rate", "abstain"),
    ("verifier_downgrade_rate", "verify_dn"),
    ("schema_error_rate", "schema_err"),
    ("provider_error_rate", "prov_err"),
    ("mean_tokens_in", "tok_in"),
]


def load(path: str) -> Dict[str, Any]:
    return json.loads(Path(path).read_text())


def _label(result: Dict[str, Any], fallback: str) -> str:
    if result.get("simulated"):
        return "simulated"
    model = result.get("model")
    return f"live:{model}" if model else "live"


def _value(summary: Dict[str, Any], key: str) -> Optional[float]:
    value = summary.get(key)
    return float(value) if isinstance(value, (int, float)) else None


def _fmt(value: Optional[float], width: int = 8) -> str:
    return f"{'n/a':>{width}}" if value is None else f"{value:>{width}.2f}"


def compare(
    a: Dict[str, Any], b: Dict[str, Any], arm_filter: Optional[str] = None
) -> str:
    if a.get("repeats") != b.get("repeats"):
        raise SystemExit(f"repeats differ: {a.get('repeats')} vs {b.get('repeats')}")
    if list(a.get("arms", [])) != list(b.get("arms", [])):
        raise SystemExit("arm sets differ; not the same experiment")

    arms = [arm_filter] if arm_filter else list(a["arms"])
    la, lb = _label(a, "a"), _label(b, "b")
    lines = [f"{'':<17}{'metric':<13}{la:>12}{lb:>12}{'delta':>9}"]

    for arm in arms:
        sa = a.get("summary", {}).get(arm)
        sb = b.get("summary", {}).get(arm)
        if not sa or not sb:
            continue
        lines.append(f"{arm:<17}")
        for key, short in METRICS:
            va, vb = _value(sa, key), _value(sb, key)
            delta = "n/a" if va is None or vb is None else f"{vb - va:+.2f}"
            lines.append(f"{'':<17}{short:<13}{_fmt(va, 12)}{_fmt(vb, 12)}{delta:>9}")

    lines.append("")
    lines.append("Cells whose disposition differs between runs")

    def cells(result: Dict[str, Any]) -> Dict[Tuple[str, str], str]:
        out: Dict[Tuple[str, str], str] = {}
        for record in result.get("records", []):
            if arm_filter and record["arm"] != arm_filter:
                continue
            out[(record["case_id"], record["arm"])] = record["disposition"]
        return out

    ca, cb = cells(a), cells(b)
    differing = [(key, ca[key], cb[key]) for key in sorted(ca.keys() & cb.keys()) if ca[key] != cb[key]]
    if not differing:
        lines.append("  none")
    for (case_id, arm), first, second in differing:
        lines.append(f"  {case_id:<34}{arm:<17}{first:<26}{second}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare two ablation runs")
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--arm", default=None)
    args = parser.parse_args()
    print(compare(load(args.a), load(args.b), arm_filter=args.arm))


if __name__ == "__main__":
    main()
