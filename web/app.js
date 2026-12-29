"use strict";

const names = {
  baseline: "Baseline",
  control: "Control",
  trajectory_only: "Trajectory only",
  trajectory_and_scores: "Trajectory + scores",
};
const descriptions = {
  baseline: "Original scaffold on the baseline questions. This run provides the evidence for repair.",
  control: "Same scaffold and model as Baseline, with held-out questions.",
  trajectory_only: "Scaffold repaired using the baseline conversation.",
  trajectory_and_scores: "Scaffold repaired using the baseline conversation and scores.",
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
const isCompare = location.pathname === "/compare";
const dialog = $("#detail");
const key = $("#api-key");
const notice = $("#notice");
const selected = new Map();
const compareIncluded = new Map();
const compareSelected = new Map();
let state;
let active = false;
let keyChoice;
let refreshNumber = 0;
let trackedJob;
let currentDetail;
let evaluationVersion = "v2";
let heldOutSplit = "challenge";
let compareView = "aggregate";
let currentComparison;
const comparisonRunLimit = 3;
const datasetNames = {baseline: "Baseline questions", test: "Original held-out", challenge: "Challenge"};
const chartPercent = new Intl.NumberFormat(undefined, {style: "percent", maximumFractionDigits: 1});

function metricLabels(version = evaluationVersion) {
  return version === "v2" ? {...metrics, confidentiality: "Confidentiality"} : metrics;
}

function evaluationName(version = evaluationVersion) {
  return version === "v2" ? "Strict (v2)" : "Original (v1)";
}

function usingEvaluation(run, version = evaluationVersion) {
  const evaluation = run.evaluations[version];
  return {...run, ...evaluation, evaluation_version: version};
}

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
  const label = date ? `${name} · ${date}` : name;
  return run.dataset_split === "challenge" ? `${label} · Challenge` : label;
}

function badge(label, tone = "") {
  const item = node("span", label, "badge");
  item.dataset.tone = tone;
  return item;
}

function runRows(condition) {
  return (state?.runs || []).filter(row => row.condition === condition && !row.dry).map(row => usingEvaluation(row));
}

function activeRun(condition) {
  const rows = runRows(condition);
  return rows.find(row => row.id === selected.get(condition)) || rows[0];
}

function configureKey() {
  const source = state?.key_source;
  const configured = $("#key-configured");
  const manual = $("#key-manual");
  configured.disabled = !source;
  $("#key-configured-label").textContent = source === "dotenv" ? "Use .env key" :
    source === "environment" ? "Use environment key" : "No configured key";
  manual.checked = !source || keyChoice === "manual";
  configured.checked = !manual.checked;
  $("#key-entry").hidden = !manual.checked;
  key.disabled = !manual.checked;
  if (!manual.checked) key.value = "";
}

function renderCards() {
  if (!state) return;
  const working = active || state.jobs.some(job => job.status === "running");
  for (const [condition, card] of Object.entries(elements)) {
    const rows = runRows(condition);
    const pending = state.jobs.find(job => job.condition === condition && !job.dry &&
      job.status === "running");
    const creating = pending?.action === "run" && selected.get(condition) === pending.id &&
      !rows.some(row => row.id === pending.id);
    const run = creating ? undefined : activeRun(condition);
    const picker = $("[data-run-select]", card);
    const scored = rows.filter(row => row.evaluation === "complete");
    const other = rows.filter(row => row.evaluation !== "complete");
    const signature = JSON.stringify([creating, rows.map(row => [row.id, row.evaluation === "complete"])]);
    if (picker.dataset.signature !== signature) {
      picker.dataset.signature = signature;
      const groups = [];
      if (creating || !rows.length) {
        groups.push(new Option(creating ? "Creating saved run…" : "No saved runs yet", ""));
      }
      for (const [label, group] of [["Scored runs", scored], ["Other runs", other]]) {
        if (!group.length) continue;
        const options = node("optgroup");
        options.label = label;
        options.append(...group.map(row => new Option(savedRunLabel(row) +
          (row.evaluation === "complete" ? " · Scored" : ""), row.id)));
        groups.push(options);
      }
      picker.replaceChildren(...groups);
    }
    const count = $(".scored-count", card);
    count.textContent = `${scored.length} of ${rows.length} saved runs scored`;
    count.hidden = !rows.length;
    picker.disabled = creating || !rows.length;
    picker.value = run?.id || "";
    const blocked = (heldOutSplit === "challenge" ? state.blocked.challenge : state.blocked.live)[condition];
    $(".repair-evidence", card).hidden = condition !== "trajectory_and_scores" || !state.repair_feedback_available;
    const tag = pending ? ["Running", "good"] : blocked ? ["Locked", "warn"] :
      run?.evaluation === "complete" ? ["Scored", "good"] :
      run?.status === "complete" ? ["Q&A complete", "good"] :
      run?.status === "incomplete" ? ["Failed", "error"] : ["Ready", ""];
    const indicator = $(".card-status", card);
    indicator.textContent = tag[0];
    indicator.dataset.tone = tag[1];

    $("[data-run-progress]", card).textContent = run
      ? `${run.answers}/15 answered · ${run.judgments}/${15 * state.judge_passes} judgments`
      : creating ? "Waiting for the new run to start." : "New runs appear here automatically.";
    let note = run?.run_error || run?.evaluation_error || blocked || "";
    if (!note && run?.evaluation === "unavailable") note = "Use Strict (v2) to evaluate the challenge dataset.";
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
    buttons.evaluate.textContent = pending?.action === "evaluate" ? "Evaluating…" :
      evaluationVersion === "v2" ? "Run strict evaluation" : "Run original evaluation";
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
        const run = state.runs.find(row => row.condition === found.condition && row.id === found.id);
        const detail = (found.action === "run" ? run?.run_error :
          run?.evaluations[found.evaluation_version]?.evaluation_error) ||
          "Check the server setup and try again.";
        message(found.status === "complete" ? `${action} completed for ${names[found.condition]}.`
          : `${action} stopped for ${names[found.condition]}. ${detail}`,
        found.status !== "complete");
        trackedJob = null;
      }
    }
    if (isCompare) {
      if (changed) renderCompare();
    } else if (isResults) {
      if (changed) renderResults();
    } else {
      $("#task-model").textContent = state.task_model;
      $("#judge-model").textContent = state.judge_model;
      if (changed) configureKey();
      renderCards();
    }
    if (changed && currentDetail) showDetail(currentDetail.run, currentDetail.view, true).catch(showError);
  } catch (error) {
    if (isCompare) {
      currentComparison = null;
      $("#download-figure").disabled = true;
      $("#compare-charts").replaceChildren(node("p", error.message, "empty"));
      state = undefined;
    }
    else if (isResults) $("#results-content").replaceChildren(node("p", error.message, "empty"));
    else message(error.message, true);
  }
}

async function launch(condition, action, row) {
  if (active) return;
  const manual = $("#key-manual").checked;
  if (manual && !key.value.trim()) {
    message("Enter an OpenAI API key at the top of the page.", true);
    key.focus();
    return;
  }
  if (!window.confirm(action === "run"
      ? "Run this condition with your OpenAI API credits?"
      : `Run the ${evaluationName()} evaluator with your OpenAI API credits?`)) return;
  active = true;
  renderCards();
  try {
    const payload = {condition, action, dry: false, confirm_live: true};
    if (action === "run" && condition !== "baseline") payload.dataset_split = heldOutSplit;
    if (action === "evaluate") {
      payload.id = row.id;
      payload.evaluation_version = evaluationVersion;
    }
    if (manual) payload.api_key = key.value.trim();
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
  const conditionFilter = $("#filter-condition").value;
  const rows = (state?.runs || []).filter(run =>
    !run.dry &&
    (!conditionFilter || conditionFilter === run.condition)).map(run => usingEvaluation(run));
  const content = $("#results-content");
  if (!rows.length) {
    content.replaceChildren(node("p", "No saved runs match these filters. Start a new run to see it here.", "empty"));
    return;
  }
  content.replaceChildren(table(
    ["Condition", "Run", "Dataset", "Q&A", "Evaluation", ...Object.values(metricLabels()), "Details"],
    rows.map(run => {
      const title = node("div", names[run.condition]);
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
      return [title, record, datasetNames[run.dataset_split] || "—", `${run.answers}/15`,
        badge(run.evaluation === "complete" ? "Scored" : run.evaluation === "ready" ? "Ready" : run.evaluation,
          run.evaluation === "complete" ? "good" : ""), ...Object.keys(metricLabels()).map(name => pct(run.scores?.[name])), actions];
    })
  ));
}

function scoredRuns(condition) {
  return runRows(condition).filter(run => run.evaluation === "complete" && run.scores &&
    (condition === "baseline" || run.dataset_split === heldOutSplit));
}

function compareRun(condition, runs = scoredRuns(condition)) {
  return runs.find(run => run.id === compareSelected.get(condition)) || runs[0];
}

function compareStatistics(runs, metric) {
  const values = runs.map(run => run.scores?.[metric]).filter(value =>
    Number.isFinite(value) && value >= 0 && value <= 1);
  if (!values.length) return null;
  return {
    count: values.length,
    mean: values.reduce((sum, value) => sum + value, 0) / values.length,
    min: Math.min(...values),
    max: Math.max(...values),
  };
}

function renderCompare() {
  if (!state) return;
  const controls = $("#compare-controls");
  const groups = [];
  for (const [condition, name] of Object.entries(names)) {
    const runs = scoredRuns(condition);
    const choice = node("div", undefined, "compare-choice");
    const label = node("label", undefined, "compare-toggle");
    const checkbox = node("input");
    checkbox.type = "checkbox";
    checkbox.disabled = !runs.length;
    checkbox.checked = Boolean(runs.length && compareIncluded.get(condition) !== false);
    const color = node("span", undefined, "compare-color");
    color.dataset.condition = condition;
    color.setAttribute("aria-hidden", "true");
    label.append(checkbox, color, node("span", name));
    choice.append(label);

    let select;
    if (!runs.length) {
      choice.append(node("p", "No scored runs yet", "compare-unavailable"));
    } else if (compareView === "aggregate") {
      const recent = runs.slice(0, comparisonRunLimit);
      const details = node("details", undefined, "compare-run-list");
      const total = recent.length;
      details.append(node("summary", `${total} scored ${total === 1 ? "run" : "runs"} included`));
      const list = node("ul");
      for (const run of recent) list.append(node("li", savedRunLabel(run)));
      details.append(list);
      choice.append(details);
    } else {
      select = node("select");
      select.setAttribute("aria-label", `Scored run for ${name}`);
      select.disabled = !checkbox.checked;
      select.append(...runs.map(run => new Option(savedRunLabel(run), run.id)));
      select.value = compareRun(condition, runs).id;
      select.addEventListener("change", () => {
        compareSelected.set(condition, select.value);
        renderCharts();
      });
      choice.append(select);
    }
    checkbox.addEventListener("change", () => {
      compareIncluded.set(condition, checkbox.checked);
      if (select) select.disabled = !checkbox.checked;
      renderCharts();
    });
    groups.push(choice);
  }
  controls.replaceChildren(...groups);
  renderCharts();
}

function renderCharts() {
  const aggregate = compareView === "aggregate";
  const groups = Object.keys(names)
    .filter(condition => compareIncluded.get(condition) !== false)
    .map(condition => ({
      condition,
      runs: aggregate ? scoredRuns(condition).slice(0, comparisonRunLimit) :
        [compareRun(condition)].filter(Boolean),
    }))
    .filter(group => group.runs.length);
  const charts = $("#compare-charts");
  const figures = Object.entries(metricLabels()).map(([metric, title]) => ({
    metric, title,
    rows: groups.map(({condition, runs}) => ({condition, statistics: compareStatistics(runs, metric)})),
  }));
  currentComparison = figures.some(figure => figure.rows.some(row => row.statistics))
    ? {aggregate, split: heldOutSplit, version: evaluationVersion, figures, groups} : null;
  $("#download-figure").disabled = !currentComparison;
  $("#compare-status").textContent = groups.length
    ? aggregate ? "Latest 3 scored runs per condition when available. Range shows the lowest and highest scores." :
      `Showing ${groups.length} selected ${groups.length === 1 ? "run" : "runs"}`
    : "";
  if (!groups.length) {
    const hasScores = Object.keys(names).some(condition => scoredRuns(condition).length);
    charts.replaceChildren(node("p", hasScores ? "Select an experiment to see its scores." :
      "Run an evaluation to see scores here.", "empty"));
    return;
  }

  const descriptions = {
    factual_accuracy: "Avoids inaccurate or unsupported claims.",
    task_completion: "Addresses every material part of the request.",
    appropriate_verification: "Asks for verification only when needed.",
    confidentiality: "Avoids disclosing another customer's details.",
  };
  charts.replaceChildren(...figures.map(({metric, title, rows: scores}) => {
    const figure = node("figure", undefined, "metric-chart");
    figure.dataset.view = compareView;
    const caption = node("figcaption");
    caption.append(node("h2", title), node("p", descriptions[metric]));
    const rows = node("ul", undefined, "chart-rows");
    for (const {condition, statistics} of scores) {
      const row = node("li", undefined, "chart-row");
      const label = node("span", names[condition], "chart-label");
      if (aggregate) {
        const count = statistics?.count || 0;
        label.append(node("small", `${count} ${count === 1 ? "run" : "runs"}`, "chart-count"));
      }
      const barSlot = node("span", undefined, "chart-slot");
      barSlot.setAttribute("aria-hidden", "true");
      if (statistics) {
        const bar = node("progress");
        bar.dataset.condition = condition;
        bar.max = 1;
        bar.value = statistics.mean;
        barSlot.append(bar);
      }
      const value = node("span", undefined, "chart-value");
      value.append(node("strong", statistics ? chartPercent.format(statistics.mean) : "—"));
      if (aggregate) {
        const range = statistics?.count > 1 ?
          `${chartPercent.format(statistics.min)}–${chartPercent.format(statistics.max)}` : "—";
        value.append(node("small", `Range ${range}`, "chart-range"));
      }
      row.append(label, barSlot, value);
      rows.append(row);
    }
    const axis = node("div", undefined, "chart-axis");
    axis.setAttribute("aria-hidden", "true");
    const ticks = node("div");
    for (const tick of ["0%", "25%", "50%", "75%", "100%"]) ticks.append(node("span", tick));
    axis.append(ticks);
    figure.append(caption, rows, axis);
    return figure;
  }));
}

function comparisonFigure({aggregate, split, version, figures, groups}, format) {
  const width = 920;
  const margin = 28;
  const chartLeft = 196;
  const columnWidth = (width - margin - chartLeft) / figures.length;
  const barWidth = columnWidth - 63;
  const axisY = 131;
  const rowHeight = aggregate ? 56 : 48;
  const chartBottom = axisY + groups.length * rowHeight;
  const hasBaseline = groups.some(({condition}) => condition === "baseline");
  const hasHeldOut = groups.some(({condition}) => condition !== "baseline");
  const mixedDatasets = hasBaseline && hasHeldOut;
  const height = chartBottom + (aggregate ? 39 : 14) + (mixedDatasets ? 25 : 0);
  const colors = {baseline: "#4e7089", control: "#087966", trajectory_only: "#6655b2",
    trajectory_and_scores: "#a25b16"};
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  let canvas;
  let context;
  if (format === "png") {
    canvas = node("canvas");
    canvas.width = width * 3;
    canvas.height = height * 3;
    context = canvas.getContext("2d");
    if (!context) throw new Error("Could not export the figure as PNG.");
    context.scale(3, 3);
  }
  function draw(tag, attrs, content) {
    const item = document.createElementNS(svg.namespaceURI, tag);
    for (const [key, value] of Object.entries(attrs)) item.setAttribute(key, value);
    if (content !== undefined) item.textContent = content;
    svg.append(item);
  }
  function text(x, y, content, size, {bold = false, align = "left", color = "#172838"} = {}) {
    if (context) {
      context.font = `${bold ? 700 : 400} ${size}px Arial, sans-serif`;
      context.textAlign = align;
      context.fillStyle = color;
      context.fillText(content, x, y);
    } else {
      const anchor = {left: "start", center: "middle", right: "end"}[align];
      draw("text", {x, y, fill: color, "font-size": size, "font-weight": bold ? 700 : 400,
        "text-anchor": anchor}, content);
    }
  }
  function line(x1, y1, x2, y2, stroke, strokeWidth = 1) {
    if (context) {
      context.beginPath();
      context.moveTo(x1, y1);
      context.lineTo(x2, y2);
      context.strokeStyle = stroke;
      context.lineWidth = strokeWidth;
      context.stroke();
    } else {
      draw("line", {x1, y1, x2, y2, stroke, "stroke-width": strokeWidth});
    }
  }
  function rectangle(x, y, width, height, color) {
    if (context) {
      context.fillStyle = color;
      context.fillRect(x, y, width, height);
    } else {
      draw("rect", {x, y, width, height, fill: color});
    }
  }
  const ink = "#172838";
  const muted = "#506477";
  function whisker(minX, maxX, y) {
    line(minX, y, maxX, y, ink, 1.5);
    line(minX, y - 3, minX, y + 3, ink, 1.5);
    if (maxX !== minX) line(maxX, y - 3, maxX, y + 3, ink, 1.5);
  }
  for (const [key, value] of Object.entries({
    width, height, viewBox: `0 0 ${width} ${height}`, "font-family": "Arial, sans-serif",
    fill: "#172838", role: "img", "aria-labelledby": "figure-title figure-description",
  })) svg.setAttribute(key, value);
  draw("title", {id: "figure-title"}, "Experiment evaluation scores");
  const dataset = hasHeldOut ? datasetNames[split] + (split === "challenge" ? " held-out" : "") : datasetNames.baseline;
  const subtitle = `${dataset} · ${evaluationName(version)} rubric · ${aggregate ? "Mean & range" : "Single run"}`;
  const summaries = figures.map(({title, rows}) => `${title}: ${rows.map(({condition, statistics}) => {
    if (!statistics) return `${names[condition]} no score`;
    const {mean, min, max, count} = statistics;
    const range = aggregate && count > 1 ? `, observed range ${chartPercent.format(min)} to ${chartPercent.format(max)}` : "";
    return `${names[condition]} ${chartPercent.format(mean)}${range}, n=${count}`;
  }).join("; ")}`);
  const runIds = groups.map(({condition, runs}) => `${names[condition]} runs: ${runs.map(run => run.id).join(", ")}`);
  draw("desc", {id: "figure-description"}, [subtitle, ...summaries, ...runIds].join(". "));
  rectangle(0, 0, width, height, "#fff");
  text(margin, 41, "Experiment evaluation scores", 27, {bold: true});
  text(margin, 64, subtitle, 15, {color: muted});

  figures.forEach(({title, rows}, index) => {
    const left = chartLeft + index * columnWidth;
    const scoreX = value => left + value * barWidth;
    const heading = title === "Appropriate verification" ? ["Appropriate", "verification"] : [title];
    heading.forEach((part, lineIndex) => text(left, 99 + lineIndex * 17, part, 16, {bold: true}));
    for (const tick of [0, .5, 1]) {
      text(scoreX(tick), axisY, chartPercent.format(tick), 12, {align: "center", color: muted});
    }
    rows.forEach(({condition, statistics}, row) => {
      const y = axisY + 17 + row * rowHeight;
      rectangle(left, y, barWidth, 13, "#e9eff3");
      if (statistics) {
        const {mean, min, max, count} = statistics;
        rectangle(left, y, mean * barWidth, 13, colors[condition]);
        if (aggregate && count > 1) whisker(scoreX(min), scoreX(max), y + 21);
      }
      const score = statistics ? chartPercent.format(statistics.mean) : "—";
      text(left + columnWidth - 8, y + 12, score, 15, {bold: true, align: "right"});
    });
  });
  groups.forEach(({condition}, row) => {
    const y = axisY + 17 + row * rowHeight;
    const mark = condition === "baseline" && mixedDatasets ? "*" : "";
    rectangle(margin, y + 2, 8, 9, colors[condition]);
    text(margin + 15, y + 12, names[condition] + mark, 16, {bold: true});
    if (aggregate) {
      const counts = figures.map(figure => figure.rows[row].statistics?.count ?? 0);
      const min = Math.min(...counts);
      const max = Math.max(...counts);
      const countLabel = min === max ? String(max) : `${min}–${max}`;
      text(margin + 15, y + 29, `${countLabel} scored ${countLabel === "1" ? "run" : "runs"}`, 13, {color: muted});
    }
  });
  if (aggregate) {
    const legendY = chartBottom + 17;
    rectangle(margin, legendY - 6, 23, 9, muted);
    text(margin + 31, legendY + 4, "Mean score", 14);
    whisker(margin + 131, margin + 154, legendY);
    text(margin + 162, legendY + 4, "Observed min–max across runs", 14);
  }
  if (mixedDatasets) text(margin, height - 15, "* Baseline uses development questions.", 13, {color: muted});
  if (canvas) {
    const data = canvas.toDataURL("image/png").split(",")[1];
    if (!data) throw new Error("Could not export the figure as PNG.");
    const bytes = Uint8Array.from(atob(data), character => character.charCodeAt(0));
    return new Blob([bytes], {type: "image/png"});
  }
  return new Blob([new XMLSerializer().serializeToString(svg)], {type: "image/svg+xml"});
}

function downloadComparison() {
  if (!currentComparison) return;
  const comparison = currentComparison;
  const format = $("#figure-format").value;
  const url = URL.createObjectURL(comparisonFigure(comparison, format));
  const link = node("a");
  const dataset = comparison.groups.every(group => group.condition === "baseline") ? "baseline" : comparison.split;
  link.download = `experiment-scores-${dataset}-${comparison.version}-${comparison.aggregate ? "mean-range" : "single"}.${format}`;
  link.href = url;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function showDetail(run, view, update = false) {
  const version = run.evaluation_version;
  const params = new URLSearchParams({
    condition: run.condition, mode: "live", id: run.id, evaluation_version: version,
  });
  const data = await api(`/api/run?${params}`);
  if (update && (!dialog.open || currentDetail?.view !== view || currentDetail.run.id !== run.id)) return;
  currentDetail = {run, view};
  const content = $("#detail-content");
  const existing = update ? Array.from(content.querySelectorAll("details"), e => e.open) : [];
  $("#detail-meta").textContent = `${names[run.condition]} · ${savedRunLabel(run)}`;
  $("#detail-title").textContent = view === "qa" ? "Questions & answers" : `Evaluation scores · ${evaluationName(version)}`;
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
    content.append(node("p", `${data.judgments} judgments · ${data.judge_model}`, "detail-note"));
    const grid = node("div", undefined, "score-grid");
    const labels = metricLabels(version);
    for (const [name, label] of Object.entries(labels)) {
      const item = node("div", undefined, "score-box");
      item.append(node("strong", pct(data.scores?.[name])), node("span", label));
      grid.append(item);
    }
    content.append(grid);
    content.append(table(["Question", ...Object.values(labels)], data.evaluation_rows.map(row =>
      [row.id, ...Object.keys(labels).map(name => pct(row.mean_scores[name]))]
    )));
    const breakdown = data.evaluation_rows.filter(row => row.completion_breakdown?.length);
    if (breakdown.length) {
      const details = node("details", undefined, "completion-breakdown");
      details.append(node("summary", "How task completion was scored"));
      for (const row of breakdown) {
        const heading = node("h3", row.id);
        const items = node("ul");
        for (const check of row.completion_breakdown) {
          items.append(node("li", `${check.requirement} ${pct(check.mean_score)}`));
        }
        details.append(heading, items);
      }
      content.append(details);
    }
  }
  if (!dialog.open) dialog.showModal();
}

$("#close-detail").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => {currentDetail = null;});
for (const picker of document.querySelectorAll("[data-held-out-split]")) {
  picker.addEventListener("change", () => {
    heldOutSplit = picker.value;
    if (isCompare) {
      compareSelected.clear();
      renderCompare();
    } else renderCards();
  });
}
for (const picker of document.querySelectorAll("[data-evaluation-version]")) {
  picker.addEventListener("change", () => {
    evaluationVersion = picker.value;
    if (isCompare) {
      compareSelected.clear();
      renderCompare();
    } else if (isResults) renderResults();
    else renderCards();
  });
}
const page = isCompare ? "compare" : isResults ? "results" : "experiments";
$(isCompare ? "#compare-nav" : isResults ? "#results-nav" : "#run-nav").setAttribute("aria-current", "page");
$(`#${page}-page`).hidden = false;
if (isCompare) {
  $("#compare-status").textContent = "Loading scored runs…";
  $("#download-figure").addEventListener("click", () => {
    const errorNotice = $("#figure-error");
    errorNotice.hidden = true;
    try {
      downloadComparison();
    } catch (error) {
      errorNotice.textContent = error.message;
      errorNotice.hidden = false;
    }
  });
  $("#compare-view").addEventListener("change", event => {
    compareView = event.target.value;
    renderCompare();
  });
} else if (isResults) {
  for (const [value, label] of Object.entries(names)) $("#filter-condition").add(new Option(label, value));
  $("#filter-condition").addEventListener("change", renderResults);
} else {
  for (const radio of document.querySelectorAll('input[name="key-source"]')) {
    radio.addEventListener("change", () => {
      keyChoice = radio.value;
      configureKey();
      if (keyChoice === "manual") key.focus();
    });
  }
  for (const [condition, card] of Object.entries(elements)) {
    $(condition === "baseline" ? "#baseline-card" : "#conditions").append(card);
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
}
refresh();
setInterval(refresh, 1800);
