"use strict";

const state = { items: [], selectedId: null };

const $ = (selector) => document.querySelector(selector);

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (char) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char])
  );

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

function postJson(path, body) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function statusChip(status) {
  const cls = status === "pending" ? "warn" : status === "in_review" ? "info" : "ok";
  return `<span class="badge ${cls}">${esc(status.replace("_", " "))}</span>`;
}

function renderStats() {
  const counts = {};
  for (const item of state.items) counts[item.status] = (counts[item.status] || 0) + 1;
  $("#stats").innerHTML = ["pending", "in_review", "actioned"]
    .map((status) => `<span>${esc(status.replace("_", " "))}: <strong>${counts[status] || 0}</strong></span>`)
    .join("");
}

function renderQueue() {
  const queue = $("#queue");
  if (!state.items.length) {
    queue.innerHTML = '<p class="empty">No work items.</p>';
    return;
  }
  queue.innerHTML = state.items
    .map((item) => `
      <button class="queue-item ${item.id === state.selectedId ? "selected" : ""}" data-id="${esc(item.id)}" type="button">
        <span class="queue-title">${esc(item.title)}</span>
        <span class="queue-meta">${esc(item.case_id)} &middot; ${esc(item.code)}</span>
        ${statusChip(item.status)}
      </button>`)
    .join("");
  queue.querySelectorAll(".queue-item").forEach((button) =>
    button.addEventListener("click", () => {
      state.selectedId = button.dataset.id;
      renderQueue();
      renderDetail();
    })
  );
}

function metaGrid(item) {
  const payload = item.payload || {};
  const cells = [];
  if (item.kind === "routing") {
    cells.push(
      ["verdict", payload.verdict],
      ["state", payload.state],
      ["disposition", payload.disposition],
      ["route", item.route],
      ["reserve", payload.reserve?.status],
      ["follow-up due", payload.followup?.due]
    );
  } else {
    cells.push(
      ["follow-up", payload.followup?.label],
      ["window ends", payload.followup?.due],
      ["reserve", payload.outcome?.reserve?.status || payload.reserve?.status]
    );
  }
  return `<div class="pipeline">${cells
    .map(([label, value]) =>
      `<div class="cell"><span class="label">${esc(label)}</span><strong>${esc(value ?? "n/a")}</strong></div>`)
    .join("")}</div>`;
}

function spansBlock(spans) {
  if (!spans.length) return "";
  const rows = spans
    .map((span) => {
      const ok = ["verbatim", "normalized", "case_insensitive"].includes(span.match_kind);
      return `<li class="${ok ? "ok" : "bad"}">&ldquo;${esc(span.exact_quote)}&rdquo;
        <span class="meta">- ${esc(span.source_doc_id)} @ ${esc(span.timestamp || "unknown")}
        [${esc(span.clinical_role)}, ${esc(span.match_kind)}]</span></li>`;
    })
    .join("");
  return `<h4>Evidence spans</h4><ul class="spans">${rows}</ul>`;
}

function flagsBlock(flags) {
  if (!flags.length) return "";
  return `<div class="flags">${flags
    .map((flag) => `<span class="badge info">${esc(flag)}</span>`)
    .join("")}</div>`;
}

function artifactsBlock(artifacts) {
  if (!artifacts.length) return "";
  const rows = artifacts
    .map((artifact) => `
      <details>
        <summary>${esc(artifact.resourceType)} <span class="code">${esc(artifact.id)}</span></summary>
        <pre>${esc(JSON.stringify(artifact, null, 2))}</pre>
      </details>`)
    .join("");
  return `<h4>FHIR artifacts</h4>${rows}`;
}

function interopBlock(payload) {
  const x12 = payload.x12_278;
  const transactions = x12 ? (x12.match(/ST\*278/g) || []).length : 0;
  const x12Html = x12
    ? `<details><summary>X12 278 (${esc(transactions)} transactions, request + simulated response)</summary><pre>${esc(x12)}</pre></details>`
    : '<p class="sub">X12 278: none - nothing is submitted to a payer for this route.</p>';
  const ccdaHtml = payload.ccda
    ? `<details><summary>C-CDA summary (XML)</summary><pre>${esc(payload.ccda)}</pre></details>`
    : "";
  return `<h4>Payer-facing emission</h4>${x12Html}${ccdaHtml}`;
}

function outcomeBlock(outcome) {
  if (!outcome) return "";
  const log = (outcome.log || []).map((line) => `<li>${esc(line)}</li>`).join("");
  return `<h4>Replay outcome</h4>
    <p>Reserve: <strong>${esc(outcome.reserve?.status)}</strong> &middot; Loop: <strong>${esc(outcome.loop_status)}</strong></p>
    <ul class="spans">${log}</ul>`;
}

function actionsBlock(item) {
  const actions = item.allowed_actions || [];
  if (!actions.length) {
    return '<div class="actions"><p class="sub">No further actions for this item.</p></div>';
  }
  const buttons = actions
    .map((action) => {
      const isReplay = item.kind === "day14";
      const attr = isReplay
        ? `data-outcome="${esc(action.id.replace("followup_", ""))}"`
        : `data-action="${esc(action.id)}"`;
      const cls = action.id === "hold" ? "secondary" : action.id === "followup_missed" ? "warn" : "";
      return `<button type="button" class="${cls}" ${attr}>${esc(action.label)}</button>`;
    })
    .join("");
  return `<div class="actions">
    <h4>Record a decision</h4>
    <div class="fields">
      <input id="reviewer" placeholder="Reviewer name" value="${esc(localStorage.getItem("hitl-reviewer") || "")}">
      <textarea id="note" placeholder="Note (optional)"></textarea>
    </div>
    <div class="buttons">${buttons}</div>
  </div>`;
}

function historyBlock(history) {
  if (!history.length) return "";
  const rows = history
    .map((entry) => {
      const detail = entry.detail || {};
      const extra = detail.log
        ? `<ul>${detail.log.map((line) => `<li>${esc(line)}</li>`).join("")}</ul>`
        : "";
      return `<li><strong>${esc(entry.label)}</strong>
        <div class="when">${esc(entry.at)} &middot; ${esc(entry.reviewer || "unnamed reviewer")}</div>
        ${entry.note ? `<div>${esc(entry.note)}</div>` : ""}${extra}</li>`;
    })
    .join("");
  return `<div class="history"><h4>Ledger</h4><ol>${rows}</ol></div>`;
}

function renderDetail() {
  const panel = $("#detail");
  const item = state.items.find((candidate) => candidate.id === state.selectedId);
  if (!item) {
    panel.innerHTML = '<p class="empty">Select a work item.</p>';
    return;
  }
  const payload = item.payload || {};
  panel.innerHTML = `
    <div class="detail-head">
      <div>
        <h2>${esc(item.title)}</h2>
        <p class="sub">${esc(item.case_id)} &middot; <span class="code">${esc(item.code)}</span> ${esc(item.code_display)}</p>
      </div>
      ${statusChip(item.status)}
    </div>
    ${metaGrid(item)}
    ${flagsBlock(payload.flags || [])}
    ${spansBlock(payload.spans || [])}
    ${artifactsBlock(payload.artifacts || [])}
    ${interopBlock(payload)}
    ${outcomeBlock(payload.outcome)}
    ${actionsBlock(item)}
    ${historyBlock(item.history || [])}`;
  bindActions(panel, item);
}

function bindActions(panel, item) {
  panel.querySelectorAll("[data-action]").forEach((button) =>
    button.addEventListener("click", () => submitAction(item, button.dataset.action)));
  panel.querySelectorAll("[data-outcome]").forEach((button) =>
    button.addEventListener("click", () => submitReplay(item, button.dataset.outcome)));
}

function decisionInputs() {
  return {
    reviewer: $("#reviewer")?.value?.trim() || "",
    note: $("#note")?.value?.trim() || "",
  };
}

async function submitAction(item, action) {
  const { reviewer, note } = decisionInputs();
  try {
    await postJson(`/api/items/${encodeURIComponent(item.id)}/action`, { action, reviewer, note });
    localStorage.setItem("hitl-reviewer", reviewer);
    await loadQueue();
  } catch (error) {
    alert(error.message);
  }
}

async function submitReplay(item, outcome) {
  const { reviewer, note } = decisionInputs();
  try {
    await postJson(`/api/items/${encodeURIComponent(item.id)}/replay`, { outcome, reviewer, note });
    localStorage.setItem("hitl-reviewer", reviewer);
    await loadQueue();
  } catch (error) {
    alert(error.message);
  }
}

async function loadQueue() {
  const data = await api("/api/queue");
  state.items = data.items;
  if (!state.items.some((item) => item.id === state.selectedId)) {
    state.selectedId = state.items[0]?.id || null;
  }
  renderStats();
  renderQueue();
  renderDetail();
}

document.addEventListener("DOMContentLoaded", () => {
  $("#refresh").addEventListener("click", () =>
    loadQueue().catch((error) => alert(error.message)));
  loadQueue().catch((error) => alert(error.message));
});
