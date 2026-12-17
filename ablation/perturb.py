"""Deterministic presentation perturbations for stability runs.

A repeat normally re-sends an identical prompt, so any disagreement across
repeats is provider nondeterminism. With perturbations enabled, repeat r > 0
presents the same clinical content in a different form, so the agreement
metrics measure robustness to presentation instead.

Only content-preserving perturbations are implemented:

* ``order``    - shuffle the document list.
* ``sentence`` - shuffle the sentences inside each document.

Truncation is deliberately absent: it deletes evidence, so a drop in accuracy
would conflate instability with information loss. Paraphrase is absent because
it needs a model, which would make the perturbation itself a source of variance.

Repeat 0 is always the unperturbed baseline. Every draw is seeded by
(seed, case_id, arm, repeat, mode), so a run is reproducible and every arm sees
the same perturbation at the same repeat index.
"""

from __future__ import annotations

import copy
import hashlib
import random
import re
from typing import Any, Dict, List, Sequence, Tuple

MODES = ("order", "sentence")

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _rng(seed: int, case_id: str, arm: str, repeat: int, mode: str) -> random.Random:
    digest = hashlib.sha256(f"{seed}|{case_id}|{arm}|{repeat}|{mode}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _shuffle_sentences(text: str, rng: random.Random) -> str:
    sentences = [s for s in _SENTENCE.split(text.strip()) if s]
    if len(sentences) < 2:
        return text
    rng.shuffle(sentences)
    return " ".join(sentences)


def apply(
    case: Dict[str, Any],
    modes: Sequence[str],
    seed: int = 0,
    arm: str = "",
    repeat: int = 0,
) -> Tuple[Dict[str, Any], List[str]]:
    """Return ``(case_view, applied_modes)``.

    Repeat 0, or an empty mode list, returns the original case untouched. The
    input is never mutated; perturbed repeats get a deep copy.
    """
    unknown = [m for m in modes if m not in MODES]
    if unknown:
        raise ValueError(f"unknown perturbation: {unknown[0]}")
    if not modes or repeat == 0:
        return case, []

    view = copy.deepcopy(case)
    applied: List[str] = []
    for mode in modes:
        rng = _rng(seed, case["case_id"], arm, repeat, mode)
        if mode == "order":
            rng.shuffle(view["docs"])
        elif mode == "sentence":
            for doc in view["docs"]:
                doc["text"] = _shuffle_sentences(doc["text"], rng)
        applied.append(mode)
    return view, applied
