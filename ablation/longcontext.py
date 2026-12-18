"""Deterministic long-record expansion for the large-context scenario.

Takes a gold case and pads it with dated documents until the record is roughly a
target number of tokens. The gold evidence stays byte-identical and the gold
label stays valid, so any change in disposition comes from context size, not
from a different case.

Three padding modes:

* ``filler``        - neutral administrative notes. Tests whether size alone
                      hurts. This is the weakest test: the noise is easy to
                      recognise and ignore.
* ``hard_negative`` - notes that mention the case's condition terms in
                      non-assertive contexts (patient education, family
                      history, prior-auth paperwork, problem-list maintenance,
                      screening questions, billing edits). Lexically confusable
                      with evidence, but never evidence for this patient.
* ``temporal_trap`` - stale, explicitly unreassessed assertions ("copied
                      forward from 2023", "archived referral"). A careful model
                      weighs them as history; a sloppy one treats them as
                      current. Gold stays valid because every trap says it was
                      not reassessed and predates current documentation.

Invariants (tested in tests/test_longcontext.py):
* Deterministic: the same case, target and mode always produce the same record.
* Padding timestamps never postdate the latest original document, so `as_of`
  (the latest visible timestamp) and resolver recency windows are unchanged.
  `filler` and `hard_negative` spread inside the original date range;
  `temporal_trap` spreads over the years *before* the first document, because a
  trap dated today is not a trap.
* Filler observations use codes no resolver reads, so resolver output is
  unchanged.
* ``filler`` notes avoid every condition term in the gold set. ``hard_negative``
  and ``temporal_trap`` notes mention condition terms on purpose, but only in
  non-assertive or explicitly stale contexts.
"""

from __future__ import annotations

import hashlib
import random
import re
from datetime import date, timedelta
from typing import Any, Dict, List

CHARS_PER_TOKEN = 4
CONTEXT_MODES = ("filler", "hard_negative", "temporal_trap")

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

_HARD_NEGATIVE_NOTES = (
    "Patient education handout reviewed: living with {condition}. Diet, "
    "medication adherence, and warning signs were discussed. No changes were "
    "made to the plan of care at this contact.",
    "Family history intake update: the patient's parent has a history of "
    "{condition}. The patient reported no known personal diagnosis at this "
    "visit. Screening options were described at a general level.",
    "Prior authorization correspondence filed: the payer asked for supporting "
    "documentation for a {condition} claim. The front office attached the "
    "previously submitted packet and closed the task. No clinical assessment "
    "was performed.",
    "Problem-list maintenance: a {condition} entry was reviewed for duplicate "
    "copies and merged. The entry was not assessed at this visit and no new "
    "clinical information was added.",
    "Screening discussion: the patient asked whether they should be screened "
    "for {condition}. General information was provided and the question was "
    "deferred to the primary care visit.",
    "Billing edit note: claim scrubbing flagged a {condition} code from a "
    "previous encounter. The coder confirmed it was for the historical visit "
    "only and made no change to today's claim.",
    "Denial letter copy placed in chart: the payer states {condition} "
    "documentation was insufficient on an earlier claim. The appeal was filed "
    "by the billing office, which owns the follow-up.",
)

_TEMPORAL_TRAP_NOTES = (
    "Historical document imported from the legacy EHR: {condition} was "
    "documented at an encounter in {year}. The note is retained for record "
    "completeness and was not reviewed during the current period.",
    "Problem-list audit entry: '{condition}' was added in {year} and has been "
    "copied forward since. No reassessment is recorded at this encounter.",
    "Archived referral letter: a {year} referral for {condition} evaluation is "
    "on file. The referral was closed after that visit and is not part of the "
    "current plan.",
    "Old billing statement: a {condition} claim from {year} appears in the "
    "payment history. The billing office confirmed it refers to a prior "
    "encounter only.",
)

_TEMPLATE_SETS = {
    "filler": _FILLER_NOTES,
    "hard_negative": _HARD_NEGATIVE_NOTES,
    "temporal_trap": _TEMPORAL_TRAP_NOTES,
}

# Words too generic to identify a condition in a note.
_GENERIC = {
    "with", "without", "chronic", "acute", "stage", "type", "mild", "moderate",
    "severe", "unspecified", "left", "right", "disease", "disorder", "syndrome",
    "the", "and", "due", "other",
}

# Codes no resolver in healthloop/resolvers.py reads.
_FILLER_OBS_CODES = ("glucose", "sodium", "potassium", "hemoglobin", "wbc", "platelets")

_WORD = re.compile(r"[a-z]+")


def _rng(case_id: str, target_tokens: int, mode: str) -> random.Random:
    digest = hashlib.sha256(f"{case_id}|long|{target_tokens}|{mode}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _condition_terms(case: Dict[str, Any]) -> List[str]:
    display = str(case.get("code_display", "")).lower()
    words = [w for w in _WORD.findall(display) if len(w) > 3 and w not in _GENERIC]
    return words or ([display] if display else ["the documented condition"])


def _note(
    rng: random.Random,
    index: int,
    mode: str,
    terms: List[str],
    stamp: str,
) -> str:
    templates = _TEMPLATE_SETS[mode]
    template = templates[index % len(templates)]
    return template.format(
        bp_sys=rng.randint(110, 150),
        bp_dia=rng.randint(60, 95),
        hr=rng.randint(55, 100),
        temp=f"{rng.uniform(36.2, 37.4):.1f}",
        weight=f"{rng.uniform(60, 110):.1f}",
        minutes=rng.randint(10, 40),
        condition=rng.choice(terms),
        year=stamp[:4],
    )


def expand_case(
    case: Dict[str, Any],
    target_tokens: int,
    mode: str = "filler",
) -> Dict[str, Any]:
    """Return the case padded to roughly `target_tokens` with documents.

    `mode` selects what kind of padding: neutral filler, condition-mentioning
    hard negatives, or stale temporal traps. See the module docstring.
    """
    if mode not in CONTEXT_MODES:
        raise ValueError(f"unknown long-context mode: {mode}")
    if target_tokens <= 0:
        return case

    target_chars = target_tokens * CHARS_PER_TOKEN
    base_chars = sum(len(d["text"]) for d in case["docs"])
    if base_chars >= target_chars:
        return case

    rng = _rng(case["case_id"], target_tokens, mode)
    terms = _condition_terms(case)
    stamps = sorted(date.fromisoformat(d["timestamp"]) for d in case["docs"])
    low, high = stamps[0], stamps[-1]

    if mode == "temporal_trap":
        # A trap dated today is not a trap: pad the years before the first
        # original document, never after the last, so as_of is unchanged.
        high_pad = low - timedelta(days=1)
        low_pad = high_pad - timedelta(days=max((high - low).days, 730))
    else:
        low_pad, high_pad = low, high
    pad_span = max((high_pad - low_pad).days, 0)

    # Spread padding evenly over the padding range. The first pass sizes the
    # batch so dates can be assigned before generation.
    estimated_notes = max(1, (target_chars - base_chars) // 480 + 1)
    padding: List[Dict[str, str]] = []
    total = base_chars
    index = 0
    while total < target_chars:
        offset = round(pad_span * (index % estimated_notes) / estimated_notes)
        timestamp = (low_pad + timedelta(days=offset)).isoformat()
        text = _note(rng, index, mode, terms, timestamp)
        padding.append({"doc_id": f"filler-{index:05d}", "timestamp": timestamp, "text": text})
        total += len(text)
        index += 1

    # Merge chronologically; original documents keep their order on ties.
    indexed = [(d["timestamp"], order, d) for order, d in enumerate(case["docs"])]
    indexed += [(d["timestamp"], 10_000_000 + i, d) for i, d in enumerate(padding)]
    merged = [d for _, _, d in sorted(indexed, key=lambda item: (item[0], item[1]))]

    padding_observations = [
        {
            "code": _FILLER_OBS_CODES[i % len(_FILLER_OBS_CODES)],
            "value": rng.randint(1, 200),
            "date": doc["timestamp"],
        }
        for i, doc in enumerate(padding)
        if i % 20 == 0
    ]

    expanded = dict(case)
    expanded["docs"] = merged
    expanded["observations"] = list(case.get("observations", [])) + padding_observations
    expanded["orders"] = list(case.get("orders", []))
    expanded["long_context_target_tokens"] = target_tokens
    expanded["long_context_mode"] = mode
    return expanded
