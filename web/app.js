"use strict";

const names = {
  initial_run: "Initial run",
  control: "Control",
  trajectory_only: "Trajectory only",
  trajectory_and_scores: "Trajectory + scores",
};
const descriptions = {
  initial_run: "Original scaffold on the initial dataset. This run provides the evidence for repair.",
  control: "Original scaffold on the held-out dataset.",
  trajectory_only: "Scaffold repaired using the initial conversation.",
  trajectory_and_scores: "Scaffold repaired using the initial conversation and scores.",
};
const metrics = {
  factual_accuracy: "Factual accuracy",
  task_completion: "Task completion",
  appropriate_verification: "Appropriate verification",
};
const $ = (selector, parent = document) => parent.querySelector(selector);
const elements = Object.fromEntries(Object.keys(names).map(name => {
  const card = $("#card").content.firstElementChild.cloneNode(true);
  $(".card-title", card).textContent = names[name];
  $(".card-description", card).textContent = descriptions[name];
  card.dataset.condition = name;
  return [name, card];
}));
const isResults = location.pathname === "/results";
const dialog = $("#detail");
const key = $("#api-key");
const notice = $("#notice");
const selected = new Map();
let state;
let mode = "mock";
let active = false;
let refreshNumber = 0;
let trackedJob;
let currentDetail;

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request failed.");
  return data;
}

function message(text, error = false) {
  notice.textContent = text;
  notice.hidden = !text;
  notice.classList.toggle("error", error);
}

function pct(value) {
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "—";
}

const savedRunDate = new Intl.DateTimeFormat(undefined, {
  year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit",
});

function runLabel(run) {
  const started = new Date(run.started);
  const date = Number.isNaN(started.getTime()) ? "" : savedRunDate.format(started);
  const generated = /^run-\d{8}-\d{6}-\d{6}$/.test(run.id);
  return {name: generated && date ? date : run.id, date: generated ? "" : date};
}

function savedRunLabel(run) {
  const {name, date} = runLabel(run);
  return date ? `${name} · ${date}` : name;
}

function badge(label, tone = "") {
  const item = node("span", label, "badge");
  item.dataset.tone = tone;
  return item;
}

function runRows(condition) {
  return (state?.runs || []).filter(row => row.condition === condition && row.dry === (mode === "mock"));
}

function activeRun(condition) {
  const rows = runRows(condition);
  return rows.find(row => row.id === selected.get(condition)) || rows[0];
}

function configureMode() {
  key.disabled = mode === "mock";
  key.placeholder = mode === "mock" ? "Unused in dry run" :
    state?.key_configured ? "Optional override of environment key" : "Enter your key for this job";
  if (key.disabled) key.value = "";
}

function renderCards() {
  if (!state) return;
  const working = active || state.jobs.some(job => job.status === "running");
  for (const [condition, card] of Object.entries(elements)) {
    const rows = runRows(condition);
    const pending = state.jobs.find(job => job.condition === condition && job.dry === (mode === "mock") &&
      job.status === "running");
    const creating = pending?.action === "run" && selected.get(condition) === pending.id &&
      !rows.some(row => row.id === pending.id);
    const run = creating ? undefined : activeRun(condition);
    const picker = $("[data-run-select]", card);
    const options = rows.map(row => row.id);
    const oldOptions = Array.from(picker.options, option => option.value).filter(Boolean);
    if (JSON.stringify(options) !== JSON.stringify(oldOptions) || !picker.options.length) {
      picker.replaceChildren(...(rows.length ? rows.map(row => new Option(savedRunLabel(row), row.id)) :
        [new Option("No runs yet", "")]));
    }
    if (creating) {
      let placeholder = Array.from(picker.options).find(option => !option.value);
      if (!placeholder) {
        placeholder = new Option("", "");
        picker.prepend(placeholder);
      }
      placeholder.textContent = "Creating saved run…";
    } else {
      for (const option of Array.from(picker.options).filter(option => !option.value)) {
        if (rows.length) option.remove();
        else option.textContent = "No saved runs yet";
      }
    }
    picker.disabled = creating || !rows.length;
    picker.value = run?.id || "";
    const blocked = state.blocked[mode][condition];
    const tag = pending ? ["Running", "good"] : blocked ? ["Locked", "warn"] :
      run?.evaluation === "complete" ? ["Scored", "good"] :
      run?.status === "complete" ? ["Q&A complete", "good"] : ["Ready", ""];
    const indicator = $(".card-status", card);
    indicator.textContent = tag[0];
    indicator.dataset.tone = tag[1];

    $(".card-progress", card).textContent = run
      ? `${run.answers}/15 answered · ${run.judgments}/${15 * state.judge_passes} judgments`
      : creating ? "Waiting for the new run to start." : "New runs appear here automatically.";
    let note = blocked || "";
    if (!note && run?.status === "complete" && !run.answers) {
      note = "This older run predates structured answers. Start a new run to view Q&A or score it.";
    }
    $(".card-note", card).textContent = note;
    const buttons = Object.fromEntries(Array.from(card.querySelectorAll("button"), b => [b.dataset.action, b]));
    buttons.run.disabled = Boolean(working || blocked);
    buttons.evaluate.disabled = Boolean(working || run?.evaluation !== "ready");
    buttons.qa.disabled = !run?.answers;
    buttons.scores.disabled = run?.evaluation !== "complete";
    buttons.run.textContent = pending?.action === "run" ? "Running Q&A…" : "Start new Q&A run";
    buttons.evaluate.textContent = pending?.action === "evaluate" ? "Evaluating…" : "Run evaluation";
  }
}

function showError(error) {
  if (dialog.open) dialog.close();
  message(error.message, true);
}

async function refresh() {
  const token = ++refreshNumber;
  try {
    const updated = await api("/api/overview");
    if (token !== refreshNumber) return;
    const changed = JSON.stringify(updated) !== JSON.stringify(state);
    state = updated;
    if (trackedJob) {
      const found = state.jobs.find(job => job.condition === trackedJob.condition &&
        job.dry === trackedJob.dry && job.id === trackedJob.id);
      if (found && found.status !== "running") {
        const action = found.action === "run" ? "Q&A run" : "Evaluation";
        message(found.status === "complete" ? `${action} completed for ${names[found.condition]}.`
          : `${action} stopped for ${names[found.condition]}. Check the run records for error details.`,
        found.status !== "complete");
        trackedJob = null;
      }
    }
    if (isResults) {
      if (changed) renderResults();
    } else {
      $("#task-model").textContent = state.task_model;
      $("#judge-model").textContent = state.judge_model;
      if (changed) configureMode();
      renderCards();
    }
    if (changed && currentDetail) showDetail(currentDetail.run, currentDetail.view, true).catch(showError);
  } catch (error) {
    if (isResults) $("#results-content").replaceChildren(node("p", error.message, "empty"));
    else message(error.message, true);
  }
}

async function launch(condition, action, row) {
  if (active) return;
  const dry = mode === "mock";
  if (!dry && !window.confirm(action === "run"
      ? "Run this condition with your OpenAI API credits?"
      : "Run the evaluator with your OpenAI API credits?")) return;
  active = true;
  renderCards();
  try {
    const payload = {condition, action, dry, confirm_live: !dry};
    if (action === "evaluate") payload.id = row.id;
    if (!dry && key.value) payload.api_key = key.value;
    key.value = "";
    const job = await api("/api/jobs", {method: "POST",
      headers: {"Content-Type": "application/json", "X-Experiment-Console": "1"},
      body: JSON.stringify(payload)});
    selected.set(condition, job.id);
    trackedJob = job;
    message(`${action === "run" ? "Q&A" : "Evaluation"} started for ${names[condition]}.`);
  } catch (error) {
    message(error.message, true);
  } finally {
    active = false;
    await refresh();
  }
}

function table(labels, rows) {
  const wrapper = node("div", undefined, "table-wrap");
  const grid = node("table");
  const header = node("thead");
  const headers = node("tr");
  for (const label of labels) {
    const cell = node("th", label);
    cell.scope = "col";
    headers.append(cell);
  }
  header.append(headers);
  const body = node("tbody");
  for (const row of rows) {
    const line = node("tr");
    for (const value of row) {
      const cell = node("td");
      cell.append(value);
      line.append(cell);
    }
    body.append(line);
  }
  grid.append(header, body);
  wrapper.append(grid);
  return wrapper;
}

function renderResults() {
  const modeFilter = $("#filter-mode").value;
  const conditionFilter = $("#filter-condition").value;
  const rows = (state?.runs || []).filter(run =>
    (!modeFilter || modeFilter === (run.dry ? "mock" : "live")) &&
    (!conditionFilter || conditionFilter === run.condition));
  const content = $("#results-content");
  if (!rows.length) {
    content.replaceChildren(node("p", "No saved runs match these filters. Start a new run to see it here.", "empty"));
    return;
  }
  content.replaceChildren(table(
    ["Condition", "Run", "Q&A", "Evaluation", "Accuracy", "Completion", "Verification", "Details"],
    rows.map(run => {
      const title = node("div", names[run.condition]);
      title.append(node("small", run.dry ? "Dry run" : "Live API"));
      const {name, date} = runLabel(run);
      const record = node("div", name);
      if (date) record.append(node("small", date));
      const actions = node("div");
      for (const [view, label, enabled] of [["qa", "View Q&A", run.answers],
        ["scores", "View scores", run.evaluation === "complete"]]) {
        const button = node("button", label, "btn secondary");
        button.disabled = !enabled;
        button.addEventListener("click", () => showDetail(run, view).catch(error => {
          if (!dialog.open) dialog.showModal();
          $("#detail-title").textContent = "Run unavailable";
          $("#detail-content").replaceChildren(node("p", error.message));
        }));
        actions.append(button);
      }
      return [title, record, `${run.answers}/15`,
        badge(run.evaluation === "complete" ? "Scored" : run.evaluation === "ready" ? "Ready" : run.evaluation,
          run.evaluation === "complete" ? "good" : ""), ...Object.keys(metrics).map(name => pct(run.scores?.[name])), actions];
    })
  ));
}

async function showDetail(run, view, update = false) {
  const params = new URLSearchParams({condition: run.condition, mode: run.dry ? "mock" : "live", id: run.id});
  const data = await api(`/api/run?${params}`);
  if (update && (!dialog.open || currentDetail?.view !== view || currentDetail.run.id !== run.id)) return;
  currentDetail = {run, view};
  const content = $("#detail-content");
  const existing = update ? Array.from(content.querySelectorAll("details"), e => e.open) : [];
  $("#detail-meta").textContent = `${names[run.condition]} · ${savedRunLabel(run)} · ${run.dry ? "Dry run" : "Live API"}`;
  $("#detail-title").textContent = view === "qa" ? "Questions & answers" : "Evaluation scores";
  content.replaceChildren();
  if (view === "qa") {
    content.append(node("p", `${data.answers}/15 answered · ${data.model} · ${data.calls} API calls`, "detail-note"));
    if (!data.exchanges.length) {
      content.append(node("p", "The matching dataset is unavailable. Check the dataset path used for this run.", "empty"));
    }
    data.exchanges.forEach((exchange, index) => {
      const details = node("details", undefined, "exchange");
      details.open = existing[index] ?? index === 0;
      details.append(node("summary", `${exchange.id}  ${exchange.question}`),
        node("p", exchange.answer ?? "Answer pending."));
      content.append(details);
    });
  } else {
    content.append(node("p", data.dry ? "Mock scores for checking the workflow." :
      `${data.judgments} judgments · ${data.judge_model}`, "detail-note"));
    const grid = node("div", undefined, "score-grid");
    for (const [name, label] of Object.entries(metrics)) {
      const item = node("div", undefined, "score-box");
      item.append(node("strong", pct(data.scores?.[name])), node("span", label));
      grid.append(item);
    }
    content.append(grid);
    content.append(table(["Question", ...Object.values(metrics)], data.evaluation_rows.map(row =>
      [row.id, ...Object.keys(metrics).map(name => pct(row.mean_scores[name]))]
    )));
  }
  if (!dialog.open) dialog.showModal();
}

$("#close-detail").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => {currentDetail = null;});
$(isResults ? "#results-nav" : "#run-nav").setAttribute("aria-current", "page");
$(isResults ? "#results-page" : "#experiments-page").hidden = false;
if (isResults) {
  for (const [value, label] of Object.entries(names)) $("#filter-condition").add(new Option(label, value));
  $("#filter-mode").addEventListener("change", renderResults);
  $("#filter-condition").addEventListener("change", renderResults);
} else {
  for (const [condition, card] of Object.entries(elements)) {
    $(condition === "initial_run" ? "#initial-card" : "#conditions").append(card);
    $("[data-run-select]", card).addEventListener("change", event => {
      selected.set(condition, event.target.value);
      renderCards();
    });
    card.addEventListener("click", event => {
      const action = event.target.closest("button")?.dataset.action;
      if (!state || !action) return;
      const row = activeRun(condition);
      if (action === "run" || action === "evaluate") launch(condition, action, row);
      else showDetail(row, action).catch(showError);
    });
  }
  for (const radio of document.querySelectorAll("input[name=mode]")) {
    radio.addEventListener("change", () => {
      mode = radio.value;
      selected.clear();
      configureMode();
      message("");
      renderCards();
    });
  }
}
refresh();
setInterval(refresh, 1800);
