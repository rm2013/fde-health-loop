"""CLI for the ablation.

    python3 run_ablation.py --repeats 3
    python3 run_ablation.py --repeats 3 --arms full_record,single_note
    python3 run_ablation.py --repeats 3 --perturb order,sentence
    python3 run_ablation.py --repeats 3 --long-context 200000
    python3 run_ablation.py --model gpt_5_4 --repeats 3
    MODEL_BASE_URL=... python3 run_ablation.py --live --repeats 3

Three modes:
* no flags: error-injection double, labelled SIMULATED.
* --model NAME: platform model API through the SDK, strict JSON schema, results
  replayed into the same scoring path.
* --live: any OpenAI-compatible endpoint via HttpModel, configured through
  MODEL_BASE_URL / MODEL_NAME / MODEL_API_KEY (environment or .env).

Token counts are computed from real payloads in every mode.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ablation.arms import ARMS
from ablation.longcontext import expand_case
from ablation.runner import format_report, load_cases, run
from ablation.simulate import SimulatedModel
from healthloop.llm import load_dotenv


def _env_float(name: str):
    value = os.environ.get(name)
    return float(value) if value else None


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
        help="pad each case with deterministic filler to roughly TOKENS per prompt",
    )
    args = parser.parse_args()

    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    perturbations = list(dict.fromkeys(m.strip() for m in args.perturb.split(",") if m.strip()))
    cases = load_cases(args.cases)
    if args.limit:
        cases = cases[: args.limit]
    if args.long_context:
        cases = [expand_case(case, args.long_context) for case in cases]
    # .env routinely provides MODEL_BASE_URL, so live mode must be explicit:
    # only --live selects the endpoint path; otherwise the run stays simulated.
    endpoint_live = args.live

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
    # --live talks to whatever MODEL_NAME points at; recording it in the result
    # file is what makes a run identifiable after the fact.
    result["model"] = args.model or getattr(client, "model", None)
    if perturbations:
        label = f"{label}_perturb"
    if args.long_context:
        result["long_context_target_tokens"] = args.long_context
        label = f"{label}_long{args.long_context // 1000}k"

    print(format_report(result))

    out = Path(args.out or f"results/ablation_{label}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
