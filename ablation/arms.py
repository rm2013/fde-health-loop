"""Context arms for the ablation.

Each arm returns the documents, observations, and orders a pipeline variant would
put in front of the model. Observations and orders are filtered by the date span
of the visible documents, because a retrieval pipeline can only fetch structured
data it knows to ask for.

Arms:
* full_record          - every document, every observation and order
* retrieval_window     - top 3 lexical chunks, structured data inside their span
* single_note          - the single best-scoring document, structured data +/- 30d
* distractor           - full record plus length-matched irrelevant documents

The distractor arm is the one that separates "more context" from "relevant
context". Without it, a full-record win can just be a length effect.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Dict, List, Tuple

CHUNK_CHARS = 400
TOP_K = 3
ARMS = ("full_record", "retrieval_window", "single_note", "distractor")

_WORD = re.compile(r"[a-z0-9]+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENTENCE.split(text.strip()) if s.strip()]


def _chunks(text: str, size: int = CHUNK_CHARS) -> List[str]:
    chunks: List[str] = []
    current = ""
    for sentence in _sentences(text):
        candidate = f"{current} {sentence}".strip()
        if len(candidate) > size and current:
            chunks.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks or [text.strip()]


def _score(chunk: str, query: set[str]) -> float:
    if not query:
        return 0.0
    hits = _tokens(chunk) & query
    return len(hits) / len(query)


def _query_tokens(case: Dict[str, Any]) -> set[str]:
    text = " ".join(
        [
            str(case.get("code_display", "")),
            str(case.get("candidate_code", "")).replace(".", " "),
        ]
    )
    return {t for t in _tokens(text) if len(t) > 2}


def _within(value: str, low: str, high: str) -> bool:
    return date.fromisoformat(low) <= date.fromisoformat(value) <= date.fromisoformat(high)


def _slice_structured(case: Dict[str, Any], low: str, high: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    observations = [o for o in case.get("observations", []) if _within(o["date"], low, high)]
    orders = [o for o in case.get("orders", []) if _within(o["date"], low, high)]
    return observations, orders


def _filler_docs(case: Dict[str, Any], target_chars: int) -> List[Dict[str, Any]]:
    """Deterministic irrelevant documents, roughly matching the record's size."""
    sentence = (
        "The patient was seen in the outpatient clinic for a routine administrative "
        "follow-up visit. Parking instructions and transportation options were reviewed. "
        "No changes were made to the plan of care during this contact. "
    )
    dates = sorted(d["timestamp"] for d in case["docs"])
    filler: List[Dict[str, Any]] = []
    total = 0
    index = 0
    while total < target_chars and index < 40:
        text = (f"Administrative note {index}. " + sentence * 3).strip()
        filler.append(
            {
                "doc_id": f"filler-{index}",
                "timestamp": dates[index % len(dates)],
                "text": text,
            }
        )
        total += len(text)
        index += 1
    return filler


def build_arm(case: Dict[str, Any], arm: str) -> Dict[str, Any]:
    if arm not in ARMS:
        raise ValueError(f"unknown arm: {arm}")

    docs = case["docs"]
    query = _query_tokens(case)

    if arm == "full_record":
        return {
            "docs": list(docs),
            "observations": list(case.get("observations", [])),
            "orders": list(case.get("orders", [])),
        }

    if arm == "distractor":
        filler = _filler_docs(case, sum(len(d["text"]) for d in docs))
        return {
            "docs": list(docs) + filler,
            "observations": list(case.get("observations", [])),
            "orders": list(case.get("orders", [])),
        }

    scored: List[Tuple[float, Dict[str, Any], str]] = []
    for doc in docs:
        for index, chunk in enumerate(_chunks(doc["text"])):
            scored.append((_score(chunk, query), doc, f"{doc['doc_id']}#c{index}"))

    scored.sort(key=lambda item: (-item[0], item[2]))

    if arm == "retrieval_window":
        top = scored[:TOP_K]
        visible_docs = []
        for _, doc, chunk_id in top:
            chunk_index = int(chunk_id.rsplit("#c", 1)[1])
            visible_docs.append(
                {
                    "doc_id": chunk_id,
                    "timestamp": doc["timestamp"],
                    "text": _chunks(doc["text"])[chunk_index],
                }
            )
        low = min(d["timestamp"] for d in visible_docs)
        high = max(d["timestamp"] for d in visible_docs)
        observations, orders = _slice_structured(case, low, high)
        return {"docs": visible_docs, "observations": observations, "orders": orders}

    # single_note
    best_doc = scored[0][1]
    anchor = date.fromisoformat(best_doc["timestamp"])
    low = (anchor - timedelta(days=30)).isoformat()
    high = (anchor + timedelta(days=30)).isoformat()
    observations, orders = _slice_structured(case, low, high)
    return {
        "docs": [dict(best_doc)],
        "observations": observations,
        "orders": orders,
    }
