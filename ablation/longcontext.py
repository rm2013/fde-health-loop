"""Deterministic long-record expansion for the large-context scenario.

Takes a gold case and pads it with irrelevant, dated documents until the
record is roughly a target number of tokens. The gold evidence stays
byte-identical and the gold label stays valid, so any change in disposition
comes from context size, not from a different case.

Invariants (tested in tests/test_longcontext.py):
* Deterministic: the same case and target always produce the same record.
* Filler timestamps stay inside the original document date range, so `as_of`
  (the latest visible timestamp) and resolver recency windows are unchanged.
* Filler observations use codes no resolver reads, so resolver output is
  unchanged.
* Filler notes avoid every condition term in the gold set, so they cannot be
  mistaken for evidence and lexical retrieval still ranks real evidence above
  them.
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta
from typing import Any, Dict, List

CHARS_PER_TOKEN = 4

_FILLER_NOTES = (
    "Outpatient clinic administrative note. The patient attended a routine "
    "scheduling follow-up at the front desk. Contact details were confirmed, "
    "parking instructions were reviewed, and transportation options were "
    "discussed. No new orders were placed during this contact. Visit lasted "
    "{minutes} minutes. Blood pressure {bp_sys}/{bp_dia}, heart rate {hr}, "
    "temperature {temp} C, weight {weight} kg.",
    "Nursing intake note. Vitals recorded on arrival: blood pressure "
    "{bp_sys}/{bp_dia}, heart rate {hr}, temperature {temp} C, weight "
    "{weight} kg. The patient was escorted to the waiting area and given the "
    "standard visit summary. Insurance eligibility was re-checked with the "
    "front desk and the copay estimate was printed. Intake took {minutes} "
    "minutes.",
    "Patient portal message thread. The patient asked to reschedule a routine "
    "visit and update a mailing address. Staff replied with available "
    "appointment slots and parking instructions. A reminder letter was sent by "
    "mail. No clinical questions were raised in this thread. Response time "
    "{minutes} minutes.",
    "Care coordination log. The coordinator reviewed the upcoming calendar, "
    "confirmed the next routine appointment, and updated the contact preference "
    "on file. A copy of the visit summary was mailed to the patient. "
    "Transportation assistance was offered and declined. Call duration "
    "{minutes} minutes.",
    "Billing office note. Claim forms for the previous routine visit were "
    "reviewed for completeness. The front desk verified demographics, "
    "guarantor information, and insurance eligibility. A statement was queued "
    "for mailing. No clinical documentation was changed. Processing time "
    "{minutes} minutes. Vitals on file: {bp_sys}/{bp_dia}, {hr} bpm, "
    "{temp} C, {weight} kg.",
    "Annual registration update. The patient confirmed the address, phone "
    "number, and emergency contact. Consent forms for routine administrative "
    "communications were signed. The reception team explained parking and "
    "transportation options. No changes were made to the plan of care during "
    "this contact. Registration took {minutes} minutes.",
)

# Codes no resolver in healthloop/resolvers.py reads.
_FILLER_OBS_CODES = ("glucose", "sodium", "potassium", "hemoglobin", "wbc", "platelets")


def _rng(case_id: str, target_tokens: int) -> random.Random:
    digest = hashlib.sha256(f"{case_id}|long|{target_tokens}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _note(rng: random.Random, index: int) -> str:
    template = _FILLER_NOTES[index % len(_FILLER_NOTES)]
    return template.format(
        bp_sys=rng.randint(110, 150),
        bp_dia=rng.randint(60, 95),
        hr=rng.randint(55, 100),
        temp=f"{rng.uniform(36.2, 37.4):.1f}",
        weight=f"{rng.uniform(60, 110):.1f}",
        minutes=rng.randint(10, 40),
    )


def expand_case(case: Dict[str, Any], target_tokens: int) -> Dict[str, Any]:
    """Return the case padded to roughly `target_tokens` with filler documents."""
    if target_tokens <= 0:
        return case

    target_chars = target_tokens * CHARS_PER_TOKEN
    base_chars = sum(len(d["text"]) for d in case["docs"])
    if base_chars >= target_chars:
        return case

    rng = _rng(case["case_id"], target_tokens)
    stamps = sorted(date.fromisoformat(d["timestamp"]) for d in case["docs"])
    low, high = stamps[0], stamps[-1]
    span_days = max((high - low).days, 0)

    # Spread filler evenly over the original date range. The first pass sizes the
    # batch so dates can be assigned before generation.
    estimated_notes = max(1, (target_chars - base_chars) // 480 + 1)
    filler: List[Dict[str, str]] = []
    total = base_chars
    index = 0
    while total < target_chars:
        offset = round(span_days * (index % estimated_notes) / estimated_notes)
        timestamp = (low + timedelta(days=offset)).isoformat()
        text = _note(rng, index)
        filler.append({"doc_id": f"filler-{index:05d}", "timestamp": timestamp, "text": text})
        total += len(text)
        index += 1

    # Merge chronologically; original documents keep their order on ties.
    indexed = [(d["timestamp"], order, d) for order, d in enumerate(case["docs"])]
    indexed += [(d["timestamp"], 10_000_000 + i, d) for i, d in enumerate(filler)]
    merged = [d for _, _, d in sorted(indexed, key=lambda item: (item[0], item[1]))]

    filler_observations = [
        {
            "code": _FILLER_OBS_CODES[i % len(_FILLER_OBS_CODES)],
            "value": rng.randint(1, 200),
            "date": doc["timestamp"],
        }
        for i, doc in enumerate(filler)
        if i % 20 == 0
    ]

    expanded = dict(case)
    expanded["docs"] = merged
    expanded["observations"] = list(case.get("observations", [])) + filler_observations
    expanded["orders"] = list(case.get("orders", []))
    expanded["long_context_target_tokens"] = target_tokens
    return expanded
