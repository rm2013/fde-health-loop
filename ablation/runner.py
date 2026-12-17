"""Three-arm ablation runner.

Per case, per arm, per repeat: build the context, call the model, verify spans,
resolve longitudinal state, map to a disposition, and score it.

Token counts are computed from the actual payload, so context cost by arm is real
even when the test double is generating verdicts. When `simulated` is true, the
verdicts and dispositions come from the error-injection double in simulate.py and
must not be read as model performance.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from healthloop.dispositions import action_for
from healthloop.prompt import build_messages
from healthloop.resolvers import merge_state, resolve_for_code
from healthloop.schema import CodeJudgement
from healthloop.verify import apply_verification

from . import metrics, perturb
from .arms import ARMS, build_arm

DEFAULT_CASES = Path(__file__).resolve().parent.parent / "goldset" / "cases.json"


def load_cases(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    data = json.loads(Path(path or DEFAULT_CASES).read_text())
    return data["cases"]


def request_key(case_id: str, arm: str, repeat: int) -> str:
    return f"{case_id}|{arm}|{repeat}"


def build_request(case: Dict[str, Any], arm: str) -> Dict[str, Any]:
    """One arm's context and the exact messages sent for it.

    The messages come from the shared prompt contract, not from an ad hoc payload.
    The live bridge replays against this same function so what was measured and
    what was scored cannot drift apart.
    """
    context = build_arm(case, arm)
    as_of = max((d["timestamp"] for d in context["docs"]), default="1970-01-01")
    messages = build_messages(
        case["candidate_code"],
        context["docs"],
        context["observations"],
        context["orders"],
    )
    return {"context": context, "as_of": as_of, "messages": messages}


def _call(client: Any, messages: List[Dict[str, str]], ctx: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return client.judge(messages, ctx)
    except TypeError:
        return client.judge(messages)


def _token_estimate(messages: List[Dict[str, str]]) -> int:
    return max(1, len(json.dumps(messages)) // 4)


def _price(tokens_in: int, tokens_out: int, rate_in: Optional[float], rate_out: Optional[float]) -> Optional[float]:
    if rate_in is None or rate_out is None:
        return None
    return (tokens_in / 1000) * rate_in + (tokens_out / 1000) * rate_out


def run(
    cases: List[Dict[str, Any]],
    client: Any,
    arms: List[str] = list(ARMS),
    repeats: int = 3,
    price_in: Optional[float] = None,
    price_out: Optional[float] = None,
    simulated: bool = True,
    perturbations: Optional[List[str]] = None,
    seed: int = 0,
) -> Dict[str, Any]:
    records: List[Dict[str, Any]] = []
    perturbations = list(perturbations or [])

    for case in cases:
        for arm in arms:
            for repeat in range(repeats):
                # Repeat 0 is the baseline; later repeats re-present the same
                # content when perturbations are enabled (see ablation/perturb.py).
                case_view, applied = perturb.apply(
                    case, perturbations, seed=seed, arm=arm, repeat=repeat
                )
                request = build_request(case_view, arm)
                context = request["context"]
                as_of = request["as_of"]
                messages = request["messages"]
                visible_docs = {d["doc_id"]: d["text"] for d in context["docs"]}

                tokens_in = _token_estimate(messages)

                started = time.perf_counter()
                call_error: Optional[Exception] = None
                raw: Dict[str, Any] = {}
                try:
                    raw = _call(
                        client,
                        messages,
                        {
                            "case_id": case["case_id"],
                            "candidate_code": case["candidate_code"],
                            "arm": arm,
                            "repeat": repeat,
                            "gold": case["gold"],
                            "visible_docs": context["docs"],
                        },
                    )
                except Exception as exc:
                    # A transport or provider failure is a scored record, not a
                    # reason to abandon the remaining cells of the matrix.
                    call_error = exc
                latency_ms = (time.perf_counter() - started) * 1000

                try:
                    if call_error is not None:
                        raise call_error
                    judgement = CodeJudgement.model_validate(raw)
                    verified = apply_verification(judgement, visible_docs)
                    rule = resolve_for_code(
                        case["candidate_code"], context["observations"], context["orders"], as_of
                    )
                    state, state_source, state_flags = merge_state(verified.final_state, rule)
                    raw_verdict = judgement.verdict
                    final_verdict = verified.final_verdict
                    hallucinated = verified.hallucinated_span_rate
                    changed = verified.changed
                    error_kind = None
                except Exception as exc:  # a failed judgement is a result, not a crash
                    raw_verdict = "SCHEMA_ERROR"
                    final_verdict = "SCHEMA_ERROR"
                    state = "SCHEMA_ERROR"
                    state_source = "none"
                    state_flags = [str(exc).splitlines()[0]]
                    error_kind = (
                        "provider" if str(exc).startswith("provider_error") else "schema"
                    )
                    hallucinated = None
                    changed = False

                records.append(
                    {
                        "case_id": case["case_id"],
                        "arm": arm,
                        "repeat": repeat,
                        "perturbations": applied,
                        "raw_verdict": raw_verdict,
                        "final_verdict": final_verdict,
                        "final_state": state,
                        "state_source": state_source,
                        "flags": state_flags,
                        "disposition": action_for(final_verdict, state),
                        "error_kind": error_kind,
                        "gold_verdict": case["gold"]["verdict"],
                        "gold_state": case["gold"]["state"],
                        "gold_disposition": action_for(case["gold"]["verdict"], case["gold"]["state"]),
                        "hallucinated_span_rate": hallucinated,
                        "verdict_changed_by_verifier": changed,
                        "tokens_in": tokens_in,
                        "tokens_out": len(json.dumps(raw)) // 4,
                        "cost_usd": _price(tokens_in, len(json.dumps(raw)) // 4, price_in, price_out),
                        "latency_ms": latency_ms,
                    }
                )

    return {
        "simulated": simulated,
        "repeats": repeats,
        "arms": arms,
        "perturbations": perturbations,
        "seed": seed,
        "records": records,
        "summary": _summarise(records, arms),
    }


def _summarise(records: List[Dict[str, Any]], arms: List[str]) -> Dict[str, Any]:
    summary: Dict[str, Any] = {}

    for arm in arms:
        arm_records = [r for r in records if r["arm"] == arm]
        if not arm_records:
            continue

        verdict_pairs = [(r["gold_verdict"], r["final_verdict"]) for r in arm_records]
        state_pairs = [(r["gold_state"], r["final_state"]) for r in arm_records]
        disp_pairs = [(r["gold_disposition"], r["disposition"]) for r in arm_records]
        disp_matrix = metrics.confusion(disp_pairs, ["bill_as_active"])

        by_case: Dict[str, List[Dict[str, Any]]] = {}
        for record in arm_records:
            by_case.setdefault(record["case_id"], []).append(record)

        verdict_runs = [[r["final_verdict"] for r in sorted(v, key=lambda x: x["repeat"])] for v in by_case.values()]
        disp_runs = [[r["disposition"] for r in sorted(v, key=lambda x: x["repeat"])] for v in by_case.values()]

        hallucinated = [r["hallucinated_span_rate"] for r in arm_records if r["hallucinated_span_rate"] is not None]
        costs = [r["cost_usd"] for r in arm_records if r["cost_usd"] is not None]

        summary[arm] = {
            "n": len(arm_records),
            "verdict_accuracy": metrics.accuracy(verdict_pairs),
            "state_accuracy": metrics.accuracy(state_pairs),
            "disposition_accuracy": metrics.accuracy(disp_pairs),
            "bill_as_active_precision": metrics.precision_for(disp_matrix, "bill_as_active"),
            "false_active_rate": metrics.false_positive_rate(disp_matrix, "bill_as_active"),
            "abstention_rate": sum(1 for r in arm_records if r["final_verdict"] == "INSUFFICIENT") / len(arm_records),
            "verifier_downgrade_rate": sum(1 for r in arm_records if r["verdict_changed_by_verifier"]) / len(arm_records),
            "mean_hallucinated_span_rate": (sum(hallucinated) / len(hallucinated)) if hallucinated else None,
            "schema_error_rate": sum(
                1 for r in arm_records if r.get("error_kind") == "schema"
            ) / len(arm_records),
            "provider_error_rate": sum(
                1 for r in arm_records if r.get("error_kind") == "provider"
            ) / len(arm_records),
            "mean_tokens_in": sum(r["tokens_in"] for r in arm_records) / len(arm_records),
            "mean_latency_ms": sum(r["latency_ms"] for r in arm_records) / len(arm_records),
            "mean_cost_usd": (sum(costs) / len(costs)) if costs else None,
            "verdict_agreement": metrics.agreement(verdict_runs),
            "disposition_agreement": metrics.agreement(disp_runs),
        }

    return summary


def format_report(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    header = "SIMULATED SELF-TEST (verdicts generated, tokens real)" if result["simulated"] else "LIVE MODEL RUN"
    lines.append(header)
    if result.get("model"):
        lines.append(f"Model: {result['model']}")
    if result.get("perturbations"):
        lines.append(
            "Perturbation mode: "
            + ", ".join(result["perturbations"])
            + " (repeat 0 is the baseline; agreement measures robustness, not provider nondeterminism)"
        )
    lines.append("")
    columns = (
        f"{'arm':<17}{'disp_acc':>9}{'bill_ppv':>10}{'false_act':>11}"
        f"{'abstain':>9}{'verify_dn':>11}{'tok_in':>9}{'agree%':>8}{'kappa':>7}"
    )
    lines.append(columns)
    lines.append("-" * len(columns))

    for arm in result["arms"]:
        s = result["summary"].get(arm)
        if not s:
            continue
        lines.append(
            f"{arm:<17}"
            f"{_fmt(s['disposition_accuracy']):>9}"
            f"{_fmt(s['bill_as_active_precision']):>10}"
            f"{_fmt(s['false_active_rate']):>11}"
            f"{_fmt(s['abstention_rate']):>9}"
            f"{_fmt(s['verifier_downgrade_rate']):>11}"
            f"{s['mean_tokens_in']:>9.0f}"
            f"{_fmt(s['disposition_agreement']['mean_pairwise_agreement']):>8}"
            f"{_fmt(s['disposition_agreement']['mean_pairwise_kappa']):>7}"
        )

    lines.append("")
    lines.append("Per-case disposition, full_record vs single_note")
    lines.append("")
    by_key: Dict[tuple, Dict[str, str]] = {}
    for record in result["records"]:
        if record["arm"] in ("full_record", "single_note"):
            by_key.setdefault((record["case_id"], record["gold_disposition"]), {})[record["arm"]] = record["disposition"]

    for (case_id, gold), arms_seen in sorted(by_key.items()):
        full = arms_seen.get("full_record", "-")
        single = arms_seen.get("single_note", "-")
        marker = "" if full == single else "  <- arms differ"
        lines.append(f"  {case_id:<32} gold={gold:<26} full={full:<26} single={single}{marker}")

    return "\n".join(lines)


def _fmt(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value:.2f}"
