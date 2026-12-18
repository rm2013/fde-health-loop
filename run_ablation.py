"""CLI for the ablation.

    python3 run_ablation.py --repeats 3
    python3 run_ablation.py --repeats 3 --arms full_record,single_note
    python3 run_ablation.py --repeats 3 --perturb order,sentence
    python3 run_ablation.py --repeats 3 --long-context 200000
    python3 run_ablation.py --repeats 1 --context-sizes 1000,10000,50000,200000
    python3 run_ablation.py --long-context 200000 --long-context-mode hard_negative
    python3 run_ablation.py --model gpt_5_4 --repeats 3
    MODEL_BASE_URL=... python3 run_ablation.py --live --repeats 3

Three modes:
* no flags: error-injection double, labelled SIMULATED.
* --model NAME: platform model API through the SDK, strict JSON schema, results
  replayed into the same scoring path.
* --live: any OpenAI-compatible endpoint via HttpModel, configured through
  MODEL_BASE_URL / MODEL_NAME / MODEL_API_KEY (environment or .env).

--context-sizes runs the whole ablation once per padding size and prints a
scaling table at the end. --long-context-mode selects what the padding is:
neutral filler, condition-mentioning hard negatives, or stale temporal traps.

Token counts are computed from real payloads in every mode.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from ablation.arms import ARMS
from ablation.longcontext import CONTEXT_MODES, expand_case
from ablation.runner import format_report, load_cases, run
from ablation.simulate import SimulatedModel
from healthloop.llm import load_dotenv


def _env_float(name: str) -> Optional[float]:
    value = os.environ.get(name)
    return float(value) if value else None


def parse_sizes(context_sizes: Optional[str], long_context: Optional[int]) -> List[Optional[int]]:
    """One padding size per run; [None] means the unexpanded record."""
    if context_sizes:
        sizes = sorted({int(part) for part in context_sizes.split(",") if part.strip()})
        if not sizes:
            raise ValueError("--context-sizes was empty")
        return sizes
    if long_context:
        return [long_context]
    return [None]


def _out_path(base: Optional[str], label: str, size: Optional[int], count: int) -> Path:
    if base is None:
        return Path(f"results/ablation_{label}.json")
    path = Path(base)
    if count > 1 and size:
        return path.with_name(f"{path.stem}_long{size // 1000}k{path.suffix}")
    return path


def _scaling_table(results: List[Dict[str, Any]]) -> str:
    arms = results[0]["arms"]
    lines = ["", "Scaling (disposition accuracy by prompt size)", ""]
    header = f"{'tokens':>10}" + "".join(f"{arm:>18}" for arm in arms)
    lines.append(header)
    lines.append("-" * len(header))
    for result in results:
        size = result.get("long_context_target_tokens")
        cells = []
        for arm in arms:
            summary = result["summary"].get(arm)
            value = summary["disposition_accuracy"] if summary else None
            cells.append(f"{'n/a' if value is None else f'{value:.2f}':>18}")
        lines.append(f"{size if size else 'base':>10}" + "".join(cells))
    return "\n".join(lines)


def main() -> None:
    # .env fills MODEL_BASE_URL / MODEL_NAME / MODEL_API_KEY before mode selection.
    load_dotenv()
    parser = argparse.ArgumentParser(description="Four-arm context ablation")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--arms", default=",".join(ARMS))
    parser.add_argument("--cases", default=None)
    parser.add_argument("--limit", type=int, default=None, help="use only the first N cases")
    parser.add_argument("--out", default=None)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--model", default=None, help="platform model id; enables SDK live mode")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument(
        "--perturb",
        default="",
        metavar="MODES",
        help="comma list of presentation perturbations for repeats after the first: order, sentence",
    )
    parser.add_argument("--seed", type=int, default=0, help="seed for perturbation draws")
    parser.add_argument(
        "--long-context",
        type=int,
        default=None,
        metavar="TOKENS",
        help="pad each case to roughly TOKENS per prompt",
    )
    parser.add_argument(
        "--context-sizes",
        default=None,
        metavar="TOKENS,TOKENS,...",
        help="run once per padding size and print a scaling table",
    )
    parser.add_argument(
        "--long-context-mode",
        choices=CONTEXT_MODES,
        default="filler",
        help="what the padding is: neutral filler, condition hard negatives, or temporal traps",
    )
    args = parser.parse_args()

    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    perturbations = list(dict.fromkeys(m.strip() for m in args.perturb.split(",") if m.strip()))
    sizes = parse_sizes(args.context_sizes, args.long_context)

    base_cases = load_cases(args.cases)
    if args.limit:
        base_cases = base_cases[: args.limit]
    # .env routinely provides MODEL_BASE_URL, so live mode must be explicit:
    # only --live selects the endpoint path; otherwise the run stays simulated.
    endpoint_live = args.live

    results: List[Dict[str, Any]] = []
    for size in sizes:
        cases = (
            [expand_case(case, size, args.long_context_mode) for case in base_cases]
            if size
            else base_cases
        )

        if args.model:
            from ablation.live import build_live_requests, run_live

            requests = build_live_requests(
                cases, arms, args.repeats, perturbations=perturbations, seed=args.seed
            )
            client = run_live(requests, args.model, concurrency=args.concurrency)
            simulated = False
            label = f"live_sdk_{args.model}"
        elif endpoint_live:
            from healthloop.llm import HttpModel

            client = HttpModel()
            simulated = False
            label = "live"
        else:
            client = SimulatedModel()
            simulated = True
            label = "simulated"

        result = run(
            cases,
            client,
            arms=arms,
            repeats=args.repeats,
            price_in=_env_float("PRICE_PER_1K_INPUT"),
            price_out=_env_float("PRICE_PER_1K_OUTPUT"),
            simulated=simulated,
            perturbations=perturbations,
            seed=args.seed,
        )
        # --live talks to whatever MODEL_NAME points at; recording it in the
        # result file is what makes a run identifiable after the fact.
        result["model"] = args.model or getattr(client, "model", None)
        if perturbations:
            label = f"{label}_perturb"
        if size:
            result["long_context_target_tokens"] = size
            result["long_context_mode"] = args.long_context_mode
            label = f"{label}_long{size // 1000}k"

        print(format_report(result))

        out = _out_path(args.out, label, size, len(sizes))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2))
        print(f"\nwrote {out}")
        results.append(result)

    if len(results) > 1:
        print(_scaling_table(results))


if __name__ == "__main__":
    main()
