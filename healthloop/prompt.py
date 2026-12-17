"""Prompt contract for the extraction pass.

Kept as plain text so it can be hashed and stored with every response. The
contract asks only for judgement plus quotes. It does not ask the model for
resource use, cost, or care-gap fields, because those are computed downstream from
structured data.
"""

from __future__ import annotations

from typing import Any, Dict, List

PROMPT_CONTRACT_VERSION = "0.3.0"

SYSTEM = """You are a clinical documentation auditor. You judge ONE candidate diagnosis \
code against a patient's record and return JSON only.

Rules:
1. Cite evidence as short verbatim quotes that appear in the supplied documents. \
Copy text exactly. Never paraphrase inside a quote and never invent a document id.
2. SUPPORTED means the record states or clearly demonstrates the condition.
3. CONTRADICTED means the record affirms the opposite (for example a normal result \
or an explicit resolution).
4. NO_EVIDENCE means the record was reviewed and affirmatively does not contain the \
condition, with no competing statement.
5. INSUFFICIENT means the record is silent, ambiguous, or conflicting. Use it freely. \
It is the correct answer more often than you expect.
6. Do not infer a condition from the problem list, from a billing history, or from a \
medication alone.
7. longitudinal_state describes the condition across the whole record: \
ACTIVE_CONFIRMED, TRANSIENT_RESOLVED, HISTORICAL_INACTIVE, CONFLICTING, INDETERMINATE.
8. Do not output orders, costs, or care-gap fields. Another component derives those.
9. Output JSON matching the provided schema. No prose outside JSON.

JSON keys: code, code_system, verdict, longitudinal_state, evidence_spans (each with \
source_doc_id, exact_quote, clinical_role), meat_audit (monitor, evaluate, assess, treat), \
rationale, model_confidence. Omit orders, costs, and care-gap fields.

Exact allowed values (use only these, verbatim):
- verdict: SUPPORTED | CONTRADICTED | INSUFFICIENT | NO_EVIDENCE
- longitudinal_state: ACTIVE_CONFIRMED | TRANSIENT_RESOLVED | HISTORICAL_INACTIVE | CONFLICTING | INDETERMINATE
- evidence_spans[].clinical_role: supports | contradicts | context
- model_confidence: high | medium | low (a label, not a number)"""

USER_TEMPLATE = """Candidate code: {code} ({code_system})

Documents (id | date | text):
{docs}

Structured observations:
{observations}

Structured orders:
{orders}

Return the judgement JSON."""


def build_messages(code: str, docs: List[Dict[str, str]], observations: List[Dict[str, Any]], orders: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    rendered_docs = "\n".join(
        f"- {d['doc_id']} | {d.get('timestamp', 'unknown')} | {d['text']}" for d in docs
    )
    rendered_obs = "\n".join(
        f"- {o.get('code')}={o.get('value')} on {o.get('date')}" for o in observations
    ) or "- none"
    rendered_orders = "\n".join(
        f"- {o.get('name')} on {o.get('date')}" for o in orders
    ) or "- none"

    return [
        {"role": "system", "content": SYSTEM},
        {
            "role": "user",
            "content": USER_TEMPLATE.format(
                code=code,
                code_system="ICD-10-CM",
                docs=rendered_docs,
                observations=rendered_obs,
                orders=rendered_orders,
            ),
        },
    ]
