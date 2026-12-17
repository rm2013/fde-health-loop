"""Live bridge from the ablation runner to the platform model API.

The runner is synchronous and builds its own messages; this module builds the same
requests through runner.build_request, sends them in parallel through the SDK with a
strict JSON schema, and hands the results back as a replay client. Nothing about the
scoring path changes between simulated and live runs.

Provider failures are returned as records, not raised, so one refusal or truncation
does not cancel the rest of a batch. They are re-raised inside the replay client and
surfaced by the runner as SCHEMA_ERROR with error_kind="provider".
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from model_batch import run_batch
from pplx.python.sdks.llm_api import (
    Client,
    Conversation,
    FinishReason,
    Identity,
    LLMAPIClient,
    ResponseFormat,
    RoundRobinRetryPolicy,
    SamplingParams,
    StructuredOutputParams,
)

from . import perturb
from .runner import build_request, request_key

JUDGEMENT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "code": {"type": "string"},
        "code_system": {"type": "string"},
        "verdict": {
            "type": "string",
            "enum": ["SUPPORTED", "CONTRADICTED", "INSUFFICIENT", "NO_EVIDENCE"],
        },
        "longitudinal_state": {
            "type": "string",
            "enum": [
                "ACTIVE_CONFIRMED",
                "TRANSIENT_RESOLVED",
                "HISTORICAL_INACTIVE",
                "CONFLICTING",
                "INDETERMINATE",
            ],
        },
        "evidence_spans": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "source_doc_id": {"type": "string"},
                    "exact_quote": {"type": "string"},
                    "clinical_role": {
                        "type": "string",
                        "enum": ["supports", "contradicts", "context"],
                    },
                },
                "required": ["source_doc_id", "exact_quote", "clinical_role"],
            },
        },
        "meat_audit": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "monitor": {"type": "boolean"},
                "evaluate": {"type": "boolean"},
                "assess": {"type": "boolean"},
                "treat": {"type": "boolean"},
            },
            "required": ["monitor", "evaluate", "assess", "treat"],
        },
        "rationale": {"type": "string"},
        "model_confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    },
    "required": [
        "code",
        "code_system",
        "verdict",
        "longitudinal_state",
        "evidence_spans",
        "meat_audit",
        "rationale",
        "model_confidence",
    ],
}


def build_live_requests(
    cases: List[Dict[str, Any]],
    arms: List[str],
    repeats: int,
    perturbations: Optional[List[str]] = None,
    seed: int = 0,
) -> List[Dict[str, Any]]:
    perturbations = list(perturbations or [])
    requests: List[Dict[str, Any]] = []
    for case in cases:
        for arm in arms:
            for repeat in range(repeats):
                # Must match the runner's perturbation exactly, or the replayed
                # judgement would answer a different prompt than the one scored.
                case_view, _ = perturb.apply(
                    case, perturbations, seed=seed, arm=arm, repeat=repeat
                )
                request = build_request(case_view, arm)
                requests.append(
                    {
                        "id": request_key(case["case_id"], arm, repeat),
                        "messages": request["messages"],
                        "case_id": case["case_id"],
                        "arm": arm,
                        "repeat": repeat,
                    }
                )
    return requests


def _conversation(messages: List[Dict[str, str]]) -> Conversation:
    convo = Conversation()
    system_parts = [m["content"] for m in messages if m.get("role") == "system"]
    user_parts = [m["content"] for m in messages if m.get("role") != "system"]
    if system_parts:
        convo.set_system("\n\n".join(system_parts))
    convo.add_user("\n\n".join(user_parts))
    return convo


async def fetch(
    requests: List[Dict[str, Any]],
    model: str,
    concurrency: int = 8,
    max_tokens: int = 900,
    out_dir: Optional[Path] = None,
) -> Dict[str, Dict[str, Any]]:
    out_dir = Path(out_dir or "results")
    out_dir.mkdir(parents=True, exist_ok=True)
    attempts_path = out_dir / f"attempts_{model}.jsonl"
    results_path = out_dir / f"raw_{model}.jsonl"

    client = LLMAPIClient(grpc_max_retries=0)

    async def one(request: Dict[str, Any]) -> Dict[str, Any]:
        with attempts_path.open("a") as attempts:
            attempts.write(json.dumps({"id": request["id"], "model": model}) + "\n")
        try:
            response = await client.messages.create(
                model=model,
                identity=Identity(client=Client.ASI, use_case="pplx_sdk"),
                convo=_conversation(request["messages"]),
                sampling_params=SamplingParams(max_tokens=max_tokens),
                structured_output_params=StructuredOutputParams(
                    response_format=ResponseFormat(name="judgement", schema=JUDGEMENT_SCHEMA)
                ),
                retry_policy=RoundRobinRetryPolicy(rounds=1),
            )
            if response.finish_reason != FinishReason.END_TURN or not response.text.strip():
                raise ValueError(f"incomplete reply: {response.finish_reason}")
            data = json.loads(response.text)
        except Exception as exc:
            result = {
                "id": request["id"],
                "error": f"provider_error: {type(exc).__name__}: {exc}"[:400],
            }
        else:
            result = {"id": request["id"], "data": data}

        with results_path.open("a") as output:
            output.write(json.dumps(result) + "\n")
        return result

    batch = await run_batch(requests, one, concurrency=concurrency)
    return {item["id"]: item for item in batch}


class ReplayModel:
    """Serves recorded judgements to the runner and re-raises provider errors."""

    def __init__(self, table: Dict[str, Dict[str, Any]]) -> None:
        self.table = table

    def judge(self, messages: List[Dict[str, str]], ctx: Dict[str, Any]) -> Dict[str, Any]:
        key = request_key(ctx["case_id"], ctx["arm"], ctx["repeat"])
        item = self.table.get(key)
        if item is None:
            raise ValueError(f"provider_error: no recorded result for {key}")
        if "error" in item:
            raise ValueError(item["error"])
        return item["data"]


def run_live(requests: List[Dict[str, Any]], model: str, concurrency: int = 8) -> ReplayModel:
    table = asyncio.run(fetch(requests, model, concurrency=concurrency))
    return ReplayModel(table)
