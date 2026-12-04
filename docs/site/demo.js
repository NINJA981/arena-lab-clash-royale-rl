"use strict";

const { cards, columns, rows, scenarios, tiles, fixtureScores, drawBoard } = ArenaFixture;
const arena = document.querySelector("#arena");
const scenarioSelect = document.querySelector("#scenario");
const elixir = document.querySelector("#elixir");
const elixirValue = document.querySelector("#elixir-value");
const advance = document.querySelector("#advance");
const reset = document.querySelector("#reset");
const chosen = document.querySelector("#chosen");
const reason = document.querySelector("#reason");
const heatmapStatus = document.querySelector("#heatmap-status");
const boardDescription = document.querySelector("#board-description");
const scenarioContext = document.querySelector("#scenario-context");
const scenarioTip = document.querySelector("#scenario-tip");
const tileDetail = document.querySelector("#tile-detail");
const legendText = document.querySelector("#legend-text");
const legendOverlay = document.querySelector("#legend-overlay");
const viewButtons = {
  placement: document.querySelector("#placement-view"),
  legal: document.querySelector("#legal-view")
};
let selectedSlot = null;
let overlay = "placement";
let inspected = null;
let current;

const probability = new Intl.NumberFormat("en", {
  style: "percent", maximumFractionDigits: 1
});

function choiceRow(card, slot) {
  const row = document.createElement(card ? "button" : "div");
  row.className = "choice";
  if (card) {
    row.type = "button";
    row.addEventListener("click", () => {
      selectedSlot = slot;
      updateDecision();
    });
  }
  const name = document.createElement("span");
  name.className = "choice-name";
  name.textContent = card ? card.name + " " : "Wait";
  if (card) {
    const cost = document.createElement("small");
    cost.textContent = "· " + card.cost;
    name.append(cost);
  }
  const track = document.createElement("span");
  track.className = "choice-track";
  track.setAttribute("aria-hidden", "true");
  const bar = document.createElement("i");
  track.append(bar);
  const data = document.createElement("span");
  data.className = "choice-data";
  row.append(name, track, data);
  document.querySelector("#choices").append(row);
  return { row, bar, data };
}

const waitChoice = choiceRow();
const cardChoices = cards.map(choiceRow);

function setProbability(choice, fraction) {
  choice.bar.style.width = fraction * 100 + "%";
  choice.data.textContent = probability.format(fraction);
}

function renderBoard() {
  const { scenario, heat, action, heatSlot } = current;
  drawBoard(arena, scenario, heat, action, overlay, inspected);
  if (inspected === null) {
    tileDetail.textContent = "Hover over a tile or use the arrow keys.";
    return;
  }

  const x = inspected % columns;
  const y = Math.floor(inspected / columns);
  const position = "(" + x + ", " + y + ") · ";
  if (!heat) {
    tileDetail.textContent = position + "Select a card.";
    return;
  }
  const weight = heat.weights[inspected];
  tileDetail.textContent = position + (weight
    ? probability.format(weight / heat.mass) + " · Action " + (1 + heatSlot * tiles + inspected)
    : "Masked for " + cards[heatSlot].name);
}

function updateDecision() {
  const scenario = scenarios[scenarioSelect.value];
  const available = Number(elixir.value);
  const { slots, action, total, waitWeight } = fixtureScores(scenario, available);
  const slot = action ? Math.floor((action - 1) / tiles) : null;
  const tile = action ? (action - 1) % tiles : null;
  if (selectedSlot !== null && slots[selectedSlot].mass === 0) selectedSlot = null;
  const heatSlot = selectedSlot ?? slot;
  const heat = heatSlot === null ? undefined : slots[heatSlot];
  const required = cards[scenario.required];

  elixirValue.textContent = available + " / 10";
  advance.disabled = available === 10;
  scenarioContext.textContent = scenario.threat;
  scenarioTip.textContent = available < required.cost
    ? "Raise elixir to " + required.cost + " to make " + required.name + " affordable."
    : required.name + " is affordable. Select a card to inspect its placement.";
  setProbability(waitChoice, waitWeight / total);
  cardChoices.forEach((choice, index) => {
    choice.row.disabled = slots[index].mass === 0;
    choice.row.setAttribute("aria-pressed", String(heatSlot === index));
    setProbability(choice, slots[index].mass / total);
  });

  if (slot === null) {
    chosen.textContent = "Wait";
    reason.textContent = required.name + " requires " + required.cost + " elixir.";
    boardDescription.textContent = scenario.threat + " The selected action is wait.";
  } else {
    const position = "(" + (tile % columns) + ", " + Math.floor(tile / columns) + ")";
    chosen.textContent = cards[slot].name + " " + position;
    reason.textContent = "Action " + action + " · highest-scored legal move";
    boardDescription.textContent = scenario.threat + " The highlighted action is " + cards[slot].name + " at " + position + ".";
  }

  current = { scenario, heat, action, heatSlot };
  updateOverlay();
}

function updateOverlay() {
  const { heat, heatSlot } = current;
  const legalMode = overlay === "legal";
  viewButtons.placement.setAttribute("aria-pressed", String(!legalMode));
  viewButtons.legal.setAttribute("aria-pressed", String(legalMode));
  legendText.textContent = legalMode ? "Legal tile" : "Placement";
  legendOverlay.className = legalMode ? "legend-legal" : "legend-heat";
  heatmapStatus.textContent = heat
    ? (legalMode ? "Legal tiles for " : "Placement distribution for ") + cards[heatSlot].name + "."
    : "Choose an affordable card to inspect its tiles.";
  renderBoard();
}

function resetScenario() {
  elixir.value = String(scenarios[scenarioSelect.value].elixir);
  selectedSlot = null;
  inspected = null;
  overlay = "placement";
  updateDecision();
}

scenarioSelect.addEventListener("change", resetScenario);
elixir.addEventListener("input", updateDecision);
advance.addEventListener("click", () => {
  elixir.stepUp();
  updateDecision();
});
reset.addEventListener("click", resetScenario);
for (const [view, button] of Object.entries(viewButtons)) {
  button.addEventListener("click", () => {
    overlay = view;
    updateOverlay();
  });
}

arena.addEventListener("pointermove", event => {
  const bounds = arena.getBoundingClientRect();
  const x = Math.min(columns - 1, Math.max(0, Math.floor((event.clientX - bounds.left) / bounds.width * columns)));
  const y = Math.min(rows - 1, Math.max(0, Math.floor((event.clientY - bounds.top) / bounds.height * rows)));
  const tile = y * columns + x;
  if (tile === inspected) return;
  tileDetail.setAttribute("aria-live", "off");
  inspected = tile;
  renderBoard();
});
arena.addEventListener("pointerleave", () => {
  inspected = null;
  renderBoard();
});
arena.addEventListener("keydown", event => {
  const directions = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
  const shift = directions[event.key];
  if (!shift) return;
  event.preventDefault();
  tileDetail.setAttribute("aria-live", "polite");
  const origin = inspected ?? (current.action ? (current.action - 1) % tiles : 19 * columns + 8);
  const x = Math.min(columns - 1, Math.max(0, origin % columns + shift[0]));
  const y = Math.min(rows - 1, Math.max(0, Math.floor(origin / columns) + shift[1]));
  inspected = y * columns + x;
  renderBoard();
});
updateDecision();

const chart = document.querySelector("#progress-chart");
const caption = document.querySelector("#chart-caption");
const seriesButtons = {
  scripted: document.querySelector("#scripted-series"),
  random: document.querySelector("#random-series"),
  loss: document.querySelector("#loss-series"),
  return: document.querySelector("#return-series")
};
const checkpoints = ["Init", "BC 1", "BC 4", "PPO 20", "Final"];
const series = {
  scripted: {
    labels: checkpoints, values: [11, 23, 38, 54, 65],
    ticks: [0, 25, 50, 75, 100], format: value => value + "%"
  },
  random: {
    labels: checkpoints, values: [36, 51, 68, 82, 89],
    ticks: [0, 25, 50, 75, 100], format: value => value + "%"
  },
  loss: {
    labels: ["Epoch 1", "Epoch 2", "Epoch 3", "Epoch 4", "Epoch 5"],
    values: [4.2, 3.6, 3.1, 2.8, 2.6], ticks: [0, 1, 2, 3, 4, 5],
    format: value => String(value)
  },
  return: {
    labels: ["Update 1", "Update 5", "Update 10", "Update 20", "Final"],
    values: [-4.6, -2.5, -.8, 1.8, 3.3], ticks: [-6, -3, 0, 3, 6],
    format: value => String(value)
  }
};
let chartSeries = "scripted";

function drawChart() {
  const ctx = chart.getContext("2d");
  if (!ctx) return;
  const width = chart.clientWidth;
  const height = chart.clientHeight;
  if (width === 0 || height === 0) return;
  const scale = Math.min(2, window.devicePixelRatio || 1);
  chart.width = width * scale;
  chart.height = height * scale;
  ctx.setTransform(scale, 0, 0, scale, 0, 0);

  const left = 42;
  const right = width - 30;
  const bottom = height - 31;
  const top = 24;
  const { labels, values, ticks, format } = series[chartSeries];
  const lower = ticks[0];
  const upper = ticks[ticks.length - 1];
  const yAt = value => bottom - (bottom - top) * (value - lower) / (upper - lower);
  const colors = { grid: "#e6dbcb", text: "#584f43", line: "#965128" };
  ctx.font = "12px Segoe UI, sans-serif";
  ctx.textBaseline = "middle";
  for (const tick of ticks) {
    const y = yAt(tick);
    ctx.strokeStyle = colors.grid;
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(right, y);
    ctx.stroke();
    ctx.fillStyle = colors.text;
    ctx.textAlign = "right";
    ctx.fillText(format(tick), left - 5, y);
  }

  const points = values.map((value, index) => [
    left + (right - left) * index / (values.length - 1), yAt(value)
  ]);
  ctx.strokeStyle = colors.line;
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  points.forEach(([x, y], index) => {
    if (index === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.textAlign = "center";
  points.forEach(([x, y], index) => {
    ctx.beginPath();
    ctx.arc(x, y, 4, 0, Math.PI * 2);
    ctx.fillStyle = colors.line;
    ctx.fill();
    ctx.fillText(format(values[index]), x, y - 11);
    ctx.fillStyle = colors.text;
    ctx.fillText(labels[index], x, height - 12);
  });
}

function showSeries(name) {
  chartSeries = name;
  for (const [key, button] of Object.entries(seriesButtons)) {
    button.setAttribute("aria-pressed", String(key === name));
  }
  const { labels, values, format } = series[name];
  const title = seriesButtons[name].textContent;
  const summary = labels.map((label, index) => label + " " + format(values[index]));
  chart.setAttribute("aria-label", "Synthetic " + title.toLowerCase() + " progression");
  caption.textContent = title + " fixture. " + summary.join(", ") + ".";
  drawChart();
}
for (const [name, button] of Object.entries(seriesButtons)) {
  button.addEventListener("click", () => showSeries(name));
}
new ResizeObserver(drawChart).observe(chart);
showSeries("scripted");
