"""Generate a self-contained HTML scorecard for demos.

One page, no external assets and no JavaScript: inline CSS, expandable
artifact JSON via <details>. It has two halves:

* the walkthrough - the three recorded fixtures run through adjudication,
  routing and both day-14 replay branches, rendered as case cards;
* the scorecard - live ablation result files (if present) as arm-by-metric
  tables, plus the long-context scaling table when sweep files are loaded.

Run:  python3 build_scorecard.py
      python3 build_scorecard.py --results results/a.json,results/b.json --out demo.html

Everything is synthetic data. The page says so; keep it that way.
"""

from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from demo import FIXTURES, run_case
from demo_engine import example_followup_event
from healthloop.ccda import clinical_document
from healthloop.replay import replay_day14
from healthloop.routing import route
from healthloop.x12 import to_278

RESERVE_AMOUNT_USD = 1200.0

# Curated defaults; missing files are skipped, so a fresh clone still renders
# the walkthrough half.
DEFAULT_RESULTS = (
    "results/ablation_live.json",
    "results/ablation_live_perturb.json",
    "results/sweep_hardneg_long1k.json",
    "results/sweep_hardneg_long10k.json",
    "results/sweep_hardneg_long50k.json",
    "results/sweep_hardneg_long200k.json",
)

METRIC_ROWS = (
    ("disposition_accuracy", "Disposition accuracy"),
    ("bill_as_active_precision", "Bill-as-active precision"),
    ("false_active_rate", "False-active rate"),
    ("abstention_rate", "Abstention rate"),
    ("verifier_downgrade_rate", "Verifier downgrade rate"),
    ("mean_hallucinated_span_rate", "Mean hallucinated span rate"),
    ("mean_tokens_in", "Mean input tokens"),
    ("mean_latency_ms", "Mean latency (ms)"),
    ("mean_cost_usd", "Mean cost (USD)"),
)

CSS = """
:root {
  --ink:#1c2430; --muted:#5b6775; --line:#dde3ea; --bg:#f6f8fa; --card:#ffffff;
  --accent:#0f6b5c; --accent-bg:#e7f4f0; --bad:#b3261e; --bad-bg:#fbeae9;
  --warn:#8a5a00; --warn-bg:#fdf3e1; --info:#334a66; --info-bg:#eef3f9;
}
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink);
  font:15px/1.55 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
main { max-width:1100px; margin:0 auto; padding:36px 20px 72px; }
h1 { font-size:27px; margin:0 0 6px; letter-spacing:-0.02em; }
h2 { font-size:20px; margin:0 0 4px; }
h3 { font-size:16px; margin:0; }
h4 { font-size:12px; text-transform:uppercase; letter-spacing:0.08em; color:var(--muted); margin:16px 0 6px; }
p { margin:6px 0; }
.sub { color:var(--muted); max-width:820px; }
.disclaimer { margin-top:10px; font-size:13px; color:var(--warn); background:var(--warn-bg);
  border:1px solid #f0dcb4; border-radius:8px; padding:8px 12px; display:inline-block; }
section { margin-top:38px; }
section > .sub { margin-bottom:14px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:18px 20px; }
.case { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:18px 20px; margin-top:14px; }
.case-head { display:flex; flex-wrap:wrap; align-items:baseline; gap:10px; }
.code { font-family:ui-monospace, SFMono-Regular, Menlo, monospace; background:var(--info-bg);
  color:var(--info); border-radius:5px; padding:1px 7px; font-size:13px; }
.gold { color:var(--muted); font-size:13px; margin-left:auto; }
.badge { display:inline-block; border-radius:999px; padding:2px 10px; font-size:12px; font-weight:600;
  border:1px solid transparent; }
.badge.ok { color:var(--accent); background:var(--accent-bg); border-color:#bfe0d8; }
.badge.bad { color:var(--bad); background:var(--bad-bg); border-color:#f0c8c5; }
.badge.warn { color:var(--warn); background:var(--warn-bg); border-color:#f0dcb4; }
.badge.info { color:var(--info); background:var(--info-bg); border-color:#cfdcec; }
.pipeline { display:grid; grid-template-columns:repeat(auto-fit, minmax(190px, 1fr)); gap:12px; margin-top:14px; }
.cell { border:1px solid var(--line); border-radius:8px; padding:10px 12px; background:#fbfcfd; }
.cell .label { display:block; font-size:11px; text-transform:uppercase; letter-spacing:0.08em;
  color:var(--muted); margin-bottom:4px; }
.cell strong { font-size:15px; }
.cell small { color:var(--muted); }
.flags { margin-top:10px; display:flex; flex-wrap:wrap; gap:6px; }
ul.spans { list-style:none; margin:0; padding:0; }
ul.spans li { border-left:3px solid var(--line); padding:4px 0 4px 10px; margin:6px 0; font-size:13px; }
ul.spans li.ok { border-left-color:#9fcfc3; }
ul.spans li.bad { border-left-color:#e5a9a4; }
ul.spans .quote { color:var(--ink); }
ul.spans .meta { color:var(--muted); }
details { border:1px solid var(--line); border-radius:7px; padding:7px 11px; margin:6px 0; background:#fbfcfd; }
details summary { cursor:pointer; font-size:13px; }
details pre { overflow-x:auto; font-size:12px; background:#f3f5f8; padding:10px; border-radius:6px; }
.reserve { margin-top:12px; font-size:13px; }
.reserve .amount { font-weight:600; }
.replays { display:grid; grid-template-columns:repeat(auto-fit, minmax(320px, 1fr)); gap:14px; }
.replay { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px 18px; }
.replay.closed { border-top:4px solid var(--accent); }
.replay.escalated { border-top:4px solid var(--warn); }
.replay ul { margin:8px 0 0; padding-left:18px; font-size:13px; }
table { width:100%; border-collapse:collapse; background:var(--card); font-size:13px; margin-top:8px; }
th, td { border:1px solid var(--line); padding:6px 9px; text-align:right; }
th:first-child, td:first-child { text-align:left; }
thead th { background:#f0f3f7; font-weight:600; }
caption { caption-side:top; text-align:left; font-size:13px; color:var(--muted); padding-bottom:6px; }
.file-note { font-size:12px; color:var(--muted); margin-top:6px; }
.cards { display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); gap:12px; }
.metric-card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; }
.metric-card .name { font-size:12px; text-transform:uppercase; letter-spacing:0.08em; color:var(--muted); }
.metric-card .values { margin-top:8px; font-size:13px; }
.metric-card .values div { display:flex; justify-content:space-between; gap:10px; padding:1px 0; }
.metric-card.muted { opacity:0.75; }
footer { margin-top:44px; font-size:13px; color:var(--muted); border-top:1px solid var(--line); padding-top:16px; }
footer ul { margin:8px 0 0; padding-left:18px; }
"""


def _fmt(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return "n/a"
    if digits == 0:
        return f"{value:,.0f}"
    return f"{value:.{digits}f}"


def _verdict_badge(verdict: str) -> str:
    klass = {
        "SUPPORTED": "ok",
        "INSUFFICIENT": "warn",
        "CONTRADICTED": "bad",
        "NO_EVIDENCE": "bad",
        "SCHEMA_ERROR": "bad",
    }.get(verdict, "info")
    return f'<span class="badge {klass}">{escape(verdict)}</span>'


def _artifact_details(artifact: Dict[str, Any]) -> str:
    kind = artifact.get("resourceType", "Resource")
    ident = artifact.get("id", "")
    hints: List[str] = []
    if kind == "ClaimResponse":
        hints.append(f"use={artifact.get('use', '?')}")
        hints.append(f"preAuthRef={artifact.get('preAuthRef', '?')}")
        tags = [t.get("code") for t in artifact.get("meta", {}).get("tag", [])]
        if tags:
            hints.append("tag=" + ",".join(tags))
    elif kind == "Task":
        code = artifact.get("code", {}).get("coding", [{}])[0].get("code", "")
        hints.append(f"code={code}")
        hints.append(f"owner={artifact.get('owner', {}).get('display', '?')}")
        status = artifact.get("businessStatus", {}).get("text")
        if status:
            hints.append(f"status={status}")
    elif kind in ("ServiceRequest", "CarePlan"):
        text = artifact.get("code", {}).get("text")
        if not text:
            activity = artifact.get("activity", [{}])[0].get("detail", {})
            text = activity.get("code", {}).get("text")
        if text:
            hints.append(f"code={text}")
    hint_text = f" - {escape('; '.join(hints))}" if hints else ""
    payload = escape(json.dumps(artifact, indent=2))
    return (
        f"<details><summary>{escape(kind)} <code>{escape(ident)}</code>{hint_text}</summary>"
        f"<pre>{payload}</pre></details>"
    )


def _case_card(
    case: Dict[str, Any],
    adjudication: Dict[str, Any],
    decision: Any,
) -> str:
    gold = case.get("gold")
    gold_text = (
        f"gold: {gold['verdict']} / {gold['state']}"
        if gold
        else "recorded fixture (no gold label)"
    )
    flags = "".join(f'<span class="badge info">{escape(f)}</span>' for f in adjudication["flags"]) or '<span class="badge ok">no flags</span>'

    spans = []
    for span in adjudication.get("spans", []):
        verified = span.get("match_kind") in ("verbatim", "normalized", "case_insensitive")
        klass = "ok" if verified else "bad"
        quote = span.get("exact_quote", "")
        if len(quote) > 160:
            quote = quote[:157] + "..."
        spans.append(
            f'<li class="{klass}"><span class="quote">&ldquo;{escape(quote)}&rdquo;</span> '
            f'<span class="meta">- {escape(span.get("source_doc_id", "?"))}'
            f' @ {escape(str(span.get("timestamp") or "unknown"))}'
            f' [{escape(span.get("clinical_role", "context"))}, {escape(span.get("match_kind", "?"))}]</span></li>'
        )
    spans_html = "<ul class=\"spans\">" + "".join(spans) + "</ul>" if spans else '<p class="sub">No evidence spans.</p>'

    artifacts = "".join(_artifact_details(a) for a in decision.artifacts)

    x12_text = to_278(decision)
    ccda_text = clinical_document(decision)
    if x12_text:
        x12_html = (
            f"<details><summary>X12 278 - {x12_text.count('ST*278')} transaction(s), "
            "request + simulated response</summary>"
            f"<pre>{escape(x12_text)}</pre></details>"
        )
    else:
        x12_html = '<p class="sub">X12 278: none - nothing is submitted to a payer for this route.</p>'
    interop_html = (
        "<h4>Payer-facing emission (same IR, other formats)</h4>"
        + x12_html
        + f"<details><summary>C-CDA summary (XML)</summary><pre>{escape(ccda_text)}</pre></details>"
    )
    reserve = decision.reserve
    amount = (
        f'<span class="amount">${reserve["amount_usd"]:,.2f}</span>'
        if reserve.get("amount_usd") is not None
        else ""
    )
    caveat = (
        f' <span class="meta">- {escape(reserve["caveat"])}</span>'
        if reserve["status"] != "not_applicable"
        else ""
    )
    reserve_line = (
        f'<p class="reserve">Reserve: <strong>{escape(reserve["status"])}</strong> {amount}{caveat}</p>'
    )
    notes = "".join(f"<p class=\"sub\">{escape(n)}</p>" for n in decision.notes)
    due_html = (
        f'<br><small>follow-up due {escape(decision.followup["due"])}</small>'
        if decision.route == "active_billable"
        else ""
    )

    return f"""
<article class="case">
  <div class="case-head">
    <h3>{escape(case["case_id"])}</h3>
    <span class="code">{escape(case["candidate_code"])}</span>
    <span class="sub">{escape(case.get("code_display", ""))}</span>
    <span class="gold">{escape(gold_text)}</span>
  </div>
  <div class="pipeline">
    <div class="cell"><span class="label">verified verdict</span>{_verdict_badge(adjudication["final_verdict"])}</div>
    <div class="cell"><span class="label">longitudinal state</span><strong>{escape(adjudication["final_state"])}</strong><br><small>source: {escape(adjudication["state_source"])}</small></div>
    <div class="cell"><span class="label">disposition</span><strong>{escape(decision.disposition)}</strong></div>
    <div class="cell"><span class="label">route</span><strong>{escape(decision.route)}</strong>{due_html}</div>
  </div>
  <div class="flags">{flags}</div>
  <h4>Evidence spans (checked against the named documents)</h4>
  {spans_html}
  <h4>Routed artifacts</h4>
  {artifacts}
  {interop_html}
  {reserve_line}
  {notes}
</article>"""


def _replay_panel(outcome: Any) -> str:
    data = outcome.to_dict()
    klass = "closed" if data["loop_status"] == "closed" else "escalated"
    title = "Follow-up completed" if klass == "closed" else "Follow-up missed"
    log = "".join(f"<li>{escape(line)}</li>" for line in data["log"])
    tasks = "".join(
        f'<p class="sub">Task <code>{escape(a.get("id", ""))}</code>: '
        f'{escape(a.get("businessStatus", {}).get("text", ""))}</p>'
        for a in data["artifacts"]
    )
    return f"""
<div class="replay {klass}">
  <h3>{escape(title)}</h3>
  <p>Reserve: <strong>{escape(data["reserve"]["status"])}</strong> - loop: <strong>{escape(data["loop_status"])}</strong></p>
  <ul>{log}</ul>
  {tasks}
</div>"""


def _result_table(result: Dict[str, Any], path: Path) -> str:
    arms = result["arms"]
    mode_bits = []
    if result.get("model"):
        mode_bits.append(f"model {result['model']}")
    if result.get("long_context_target_tokens"):
        mode_bits.append(f"padding {result['long_context_target_tokens']:,} tokens")
    if result.get("long_context_mode"):
        mode_bits.append(f"mode {result['long_context_mode']}")
    if result.get("perturbations"):
        mode_bits.append("perturbations " + ",".join(result["perturbations"]))
    simulated = result.get("simulated")
    label = "SIMULATED" if simulated else "LIVE"
    header = " | ".join([label] + mode_bits + [f"repeats {result.get('repeats')}"])

    head = "".join(f"<th>{escape(arm)}</th>" for arm in arms)
    rows = []
    for key, name in METRIC_ROWS:
        cells = []
        for arm in arms:
            summary = result.get("summary", {}).get(arm, {})
            value = summary.get(key)
            digits = 0 if key == "mean_tokens_in" else 2
            cells.append(f"<td>{_fmt(value, digits)}</td>")
        rows.append(f"<tr><td>{escape(name)}</td>{''.join(cells)}</tr>")

    agree_cells = []
    kappa_cells = []
    for arm in arms:
        agreement = result.get("summary", {}).get(arm, {}).get("disposition_agreement", {}) or {}
        agree_cells.append(f"<td>{_fmt(agreement.get('mean_pairwise_agreement'))}</td>")
        kappa_cells.append(f"<td>{_fmt(agreement.get('mean_pairwise_kappa'))}</td>")
    rows.append(f"<tr><td>Disposition agreement</td>{''.join(agree_cells)}</tr>")
    rows.append(f"<tr><td>Disposition kappa</td>{''.join(kappa_cells)}</tr>")

    return f"""
<h3 style="margin-top:22px">{escape(path.name)}</h3>
<p class="file-note">{escape(header)} - {len(result.get("records", []))} records</p>
<table>
  <thead><tr><th>metric</th>{head}</tr></thead>
  <tbody>{''.join(rows)}</tbody>
</table>"""


def _proof_cards(result: Dict[str, Any]) -> str:
    arms = result["arms"]

    def per_arm(key: str) -> str:
        rows = []
        for arm in arms:
            value = result.get("summary", {}).get(arm, {}).get(key)
            digits = 0 if key == "mean_tokens_in" else 2
            rows.append(f"<div><span>{escape(arm)}</span><span>{_fmt(value, digits)}</span></div>")
        return "".join(rows)

    cards = [
        ("Disposition accuracy", per_arm("disposition_accuracy")),
        ("Bill-as-active precision", per_arm("bill_as_active_precision")),
        ("Abstention rate", per_arm("abstention_rate")),
        ("Mean input tokens", per_arm("mean_tokens_in")),
    ]
    html = "".join(
        f'<div class="metric-card"><div class="name">{escape(name)}</div>'
        f'<div class="values">{values}</div></div>'
        for name, values in cards
    )
    html += (
        '<div class="metric-card muted"><div class="name">Clinical accompaniment</div>'
        '<div class="values"><div><span>status</span><span>not computed</span></div>'
        '<div><span>note</span><span>engine-side KPI, planned</span></div></div></div>'
    )
    return f'<div class="cards">{html}</div>'


def _scaling_table(results: Sequence[Dict[str, Any]]) -> str:
    sized = [r for r in results if r.get("long_context_target_tokens")]
    if len(sized) < 2:
        return ""
    arms: List[str] = []
    for result in sized:
        for arm in result["arms"]:
            if arm not in arms:
                arms.append(arm)
    head = "".join(f"<th>{escape(arm)}</th>" for arm in arms)
    rows = []
    for result in sorted(sized, key=lambda r: r["long_context_target_tokens"]):
        cells = []
        for arm in arms:
            summary = result.get("summary", {}).get(arm)
            if not summary:
                cells.append("<td>n/a</td>")
                continue
            acc = _fmt(summary.get("disposition_accuracy"))
            tokens = _fmt(summary.get("mean_tokens_in"), 0)
            cells.append(f"<td>{acc}<br><small>{tokens} tok</small></td>")
        rows.append(f"<tr><td>{result['long_context_target_tokens']:,}</td>{''.join(cells)}</tr>")
    return f"""
<table>
  <caption>Disposition accuracy by prompt size (padding mode: {escape(sized[0].get("long_context_mode", "filler"))}); second line is mean input tokens.</caption>
  <thead><tr><th>target tokens</th>{head}</tr></thead>
  <tbody>{''.join(rows)}</tbody>
</table>"""


def render(results: Sequence[Dict[str, Any]], result_paths: Sequence[Path]) -> str:
    cases = [json.loads(path.read_text()) for path in sorted(FIXTURES.glob("case_*.json"))]
    cards = []
    replay_panels = ""
    for case in cases:
        adjudication = run_case(case)
        decision = route(case, adjudication, claim_amount_usd=RESERVE_AMOUNT_USD)
        cards.append(_case_card(case, adjudication, decision))
        if decision.route == "active_billable":
            event = example_followup_event(decision.to_dict())
            closed = replay_day14(decision, [event])
            escalated = replay_day14(decision, [])
            replay_panels = (
                '<div class="replays">'
                + _replay_panel(closed)
                + _replay_panel(escalated)
                + "</div>"
            )

    if results:
        proof = _proof_cards(results[0])
        tables = "".join(_result_table(result, path) for result, path in zip(results, result_paths))
        scaling = _scaling_table(results)
    else:
        proof = '<p class="sub">No ablation result files found. Pass --results to include live metrics.</p>'
        tables = ""
        scaling = ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Health-loop adjudication scorecard</title>
<style>{CSS}</style>
</head>
<body>
<main>
  <h1>Health-loop adjudication scorecard</h1>
  <p class="sub">Per-code clinical support adjudication over a patient's longitudinal record:
  the model proposes a verdict and quotes, spans are verified against the named documents,
  deterministic resolvers recompute state, a fixed engine chooses the disposition and routes
  it into FHIR artifacts, and day 14 replays the loop.</p>
  <p class="disclaimer">Synthetic charts only. Nine hand-written cases, one labeler. No accuracy claim.
  Resolver and follow-up thresholds are illustrative placeholders, not clinical guidance.</p>

  <section>
    <h2>Case walkthrough</h2>
    <p class="sub">The three recorded fixtures through the full pipeline, including the restraint
    gate (INSUFFICIENT routes to a CDI question, never a downcode) and the transient-CKD case
    where the resolver overrides the model's state.</p>
    {''.join(cards)}
  </section>

  <section>
    <h2>Day-14 replay</h2>
    <p class="sub">The billable-active case, replayed when the follow-up window closes. A matching
    event releases the reserve and closes the loop; a miss escalates to care navigation with no
    clawback and no patient billing. The reserve is a policy proposal, not payment withholding.</p>
    {replay_panels}
  </section>

  <section>
    <h2>Ablation scorecard</h2>
    <p class="sub">Four context arms on the same cases: full record, retrieval window, single note,
    and a length-matched distractor. Disposition, not verdict, is the scored unit.</p>
    {proof}
    {tables}
    {scaling}
  </section>

  <footer>
    What this does not show:
    <ul>
      <li>No accuracy claim: nine synthetic cases, one labeler, no dual adjudication, no confidence intervals.</li>
      <li>No real payer integration: the ClaimResponse is a tagged simulation and no money moves.</li>
      <li>No clinical outcome: the health loop measures follow-up, not patient health.</li>
      <li>No real data: no PHI, no customer records, and no model credential is included in this page.</li>
    </ul>
  </footer>
</main>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the demo scorecard HTML")
    parser.add_argument(
        "--results",
        default=None,
        help="comma-separated result JSON files (default: curated results/ files if present)",
    )
    parser.add_argument("--out", default="scorecard.html")
    args = parser.parse_args()

    candidates = (
        [Path(p.strip()) for p in args.results.split(",") if p.strip()]
        if args.results
        else [Path(p) for p in DEFAULT_RESULTS]
    )
    loaded: List[Dict[str, Any]] = []
    paths: List[Path] = []
    for path in candidates:
        if not path.is_file():
            continue
        loaded.append(json.loads(path.read_text()))
        paths.append(path)

    html = render(loaded, paths)
    out = Path(args.out)
    out.write_text(html)
    print(f"wrote {out} ({len(html):,} chars, {len(loaded)} result file(s))")


if __name__ == "__main__":
    main()
