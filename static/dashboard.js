const PHASE = {
  r: "#c84d44",
  y: "#a76508",
  b: "#426fbd",
  teal: "#087d72",
  green: "#557c24",
  violet: "#7653a8",
  pale: "#607377",
  amber: "#a76508",
};

const CHARTS = [
  {
    title: "Active power",
    unit: "kW",
    fields: [
      { key: "power_total", label: "Total", color: PHASE.teal, main: true },
      { key: "power_r", label: "R", color: PHASE.r },
      { key: "power_y", label: "Y", color: PHASE.y },
      { key: "power_b", label: "B", color: PHASE.b },
    ],
  },
  {
    title: "Power factor",
    unit: "p.u.",
    fields: [
      { key: "pf_avg", label: "Average", color: PHASE.teal, main: true },
      { key: "pf_r", label: "R", color: PHASE.r },
      { key: "pf_y", label: "Y", color: PHASE.y },
      { key: "pf_b", label: "B", color: PHASE.b },
    ],
  },
  {
    title: "Apparent power",
    unit: "kVA",
    fields: [
      { key: "s_total", label: "Total", color: PHASE.teal, main: true },
      { key: "s_r", label: "R", color: PHASE.r },
      { key: "s_y", label: "Y", color: PHASE.y },
      { key: "s_b", label: "B", color: PHASE.b },
    ],
  },
  {
    title: "Line-to-line voltage",
    unit: "V",
    fields: [
      { key: "vl_avg", label: "Average", color: PHASE.teal, main: true },
      { key: "v_ry", label: "RY", color: PHASE.r },
      { key: "v_yb", label: "YB", color: PHASE.y },
      { key: "v_br", label: "BR", color: PHASE.b },
    ],
  },
  {
    title: "Line-to-neutral voltage",
    unit: "V",
    fields: [
      { key: "vln_avg", label: "Average", color: PHASE.teal, main: true },
      { key: "v_r", label: "R", color: PHASE.r },
      { key: "v_y", label: "Y", color: PHASE.y },
      { key: "v_b", label: "B", color: PHASE.b },
    ],
  },
  {
    title: "Current",
    unit: "A",
    fields: [
      { key: "i_total", label: "Total", color: PHASE.teal, main: true },
      { key: "i_r", label: "R", color: PHASE.r },
      { key: "i_y", label: "Y", color: PHASE.y },
      { key: "i_b", label: "B", color: PHASE.b },
    ],
  },
  {
    title: "Frequency",
    unit: "Hz",
    fields: [{ key: "frequency", label: "Grid", color: PHASE.violet, main: true }],
  },
  {
    title: "Energy registers",
    unit: "kWh / kVAh",
    fields: [
      { key: "energy", label: "Energy", color: PHASE.green, main: true },
      { key: "vah", label: "VAh", color: PHASE.amber },
    ],
  },
];

const RANGE_LABELS = { "15m": "15 minutes", "1h": "1 hour", "6h": "6 hours", "24h": "24 hours", "7d": "7 days" };
const SVG_NS = "http://www.w3.org/2000/svg";
const chartGrid = document.getElementById("chart-grid");
const connection = document.querySelector(".connection");
const toast = document.getElementById("toast");
let selectedRange = "1h";
let selectedMeterId = 1;
let latestRows = [];
let toastTimer;

function makeSvgElement(name, attrs = {}) {
  const element = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  return element;
}

function buildChartShells() {
  chartGrid.innerHTML = CHARTS.map((chart, index) => `
    <article class="chart-card" data-chart="${index}">
      <header class="chart-head">
        <div>
          <h3 class="chart-title">${chart.title}<span class="chart-unit">${chart.unit}</span></h3>
          <p class="chart-subtitle">${chart.fields.length} registered channel${chart.fields.length === 1 ? "" : "s"}</p>
        </div>
        <div class="chart-legend">${chart.fields.map(field => `
          <span class="legend-item"><i class="legend-swatch" style="--swatch:${field.color}"></i>${field.label}</span>
        `).join("")}</div>
      </header>
      <div class="plot-wrap">
        <div class="plot-tooltip"></div>
        <div class="empty-chart">WAITING FOR READINGS</div>
        <svg class="chart-svg" role="img" aria-label="${chart.title} history" viewBox="0 0 820 230" preserveAspectRatio="none" hidden></svg>
      </div>
      <div class="chart-stats"><span>LOW <b data-stat="low">—</b></span><span>HIGH <b data-stat="high">—</b></span><span>NOW <b data-stat="now">—</b></span></div>
    </article>
  `).join("");
}

function formatValue(value, digits = 2) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits }) : "—";
}

function formatTime(value, includeDate = false) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, includeDate
    ? { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }
    : { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(date);
}

function setConnection(state, label) {
  connection.classList.remove("stale", "offline");
  if (state !== "live") connection.classList.add(state);
  document.getElementById("connection-label").textContent = label;
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 5000);
}

function updateSummary(latest) {
  if (!latest) {
    ["hero-power", "power-r", "power-y", "power-b", "quick-apparent", "quick-pf", "quick-voltage", "quick-current", "quick-frequency", "quick-energy"].forEach(id => {
      document.getElementById(id).textContent = "—";
    });
    document.getElementById("sample-time").textContent = "NO READINGS YET";
    setConnection("offline", "NO DATA");
    return;
  }

  document.getElementById("hero-power").textContent = formatValue(latest.power_total, 2);
  document.getElementById("power-r").textContent = formatValue(latest.power_r, 2);
  document.getElementById("power-y").textContent = formatValue(latest.power_y, 2);
  document.getElementById("power-b").textContent = formatValue(latest.power_b, 2);
  document.getElementById("quick-apparent").textContent = formatValue(latest.s_total, 2);
  document.getElementById("quick-pf").textContent = formatValue(latest.pf_avg, 3);
  document.getElementById("quick-voltage").textContent = formatValue(latest.vl_avg, 1);
  document.getElementById("quick-current").textContent = formatValue(latest.i_total, 2);
  document.getElementById("quick-frequency").textContent = formatValue(latest.frequency, 2);
  document.getElementById("quick-energy").textContent = formatValue(latest.energy, 3);
  document.getElementById("sample-time").textContent = formatTime(latest.timestamp);

  const ageSeconds = Math.max(0, (Date.now() - new Date(latest.timestamp).getTime()) / 1000);
  if (ageSeconds <= 12) setConnection("live", "LIVE");
  else if (ageSeconds <= 120) setConnection("stale", "DELAYED");
  else setConnection("offline", "STALE DATA");

  const phaseValues = [latest.power_r, latest.power_y, latest.power_b].map(Number).filter(Number.isFinite);
  const peak = Math.max(0, ...phaseValues);
  ["r", "y", "b"].forEach(phase => {
    const value = Number(latest[`power_${phase}`]);
    const fill = peak > 0 && Number.isFinite(value) ? Math.max(2, value / peak * 100) : 0;
    const rail = document.querySelector(`.phase-${phase} .phase-track i`);
    if (rail) rail.style.width = `${fill}%`;
  });
}

function appendText(parent, text, attrs = {}) {
  const node = makeSvgElement("text", attrs);
  node.textContent = text;
  parent.appendChild(node);
}

function renderChart(card, chart, rows) {
  const svg = card.querySelector(".chart-svg");
  const empty = card.querySelector(".empty-chart");
  const tooltip = card.querySelector(".plot-tooltip");
  const width = 820;
  const height = 230;
  const left = 48;
  const right = 806;
  const top = 13;
  const bottom = 183;
  const plotWidth = right - left;
  const plotHeight = bottom - top;

  if (!rows.length) {
    svg.hidden = true;
    empty.hidden = false;
    card.querySelector('[data-stat="low"]').textContent = "—";
    card.querySelector('[data-stat="high"]').textContent = "—";
    card.querySelector('[data-stat="now"]').textContent = "—";
    return;
  }

  empty.hidden = true;
  svg.hidden = false;
  svg.replaceChildren();

  const values = chart.fields.flatMap(field => rows.map(row => Number(row[field.key])).filter(Number.isFinite));
  let minValue = Math.min(...values);
  let maxValue = Math.max(...values);
  if (minValue === maxValue) {
    const delta = Math.abs(minValue) * 0.06 || 1;
    minValue -= delta;
    maxValue += delta;
  } else {
    const pad = (maxValue - minValue) * 0.1;
    minValue -= pad;
    maxValue += pad;
  }

  for (let tick = 0; tick <= 4; tick++) {
    const y = top + (plotHeight / 4) * tick;
    svg.appendChild(makeSvgElement("line", { x1: left, y1: y, x2: right, y2: y, class: "grid-line" }));
    const value = maxValue - ((maxValue - minValue) / 4) * tick;
    appendText(svg, formatValue(value, chart.unit === "V" ? 0 : 2), { x: left - 8, y: y + 3, class: "axis-label", "text-anchor": "end" });
  }

  [0, Math.floor((rows.length - 1) / 2), rows.length - 1].forEach(index => {
    const x = left + (rows.length < 2 ? 0 : index / (rows.length - 1)) * plotWidth;
    appendText(svg, formatTime(rows[index].sample_time, false), {
      x,
      y: 211,
      class: "axis-label",
      "text-anchor": index === 0 ? "start" : index === rows.length - 1 ? "end" : "middle",
    });
  });

  chart.fields.forEach(field => {
    let path = "";
    let started = false;
    rows.forEach((row, index) => {
      const value = Number(row[field.key]);
      if (!Number.isFinite(value)) return;
      const x = left + (rows.length < 2 ? 0 : index / (rows.length - 1)) * plotWidth;
      const y = bottom - ((value - minValue) / (maxValue - minValue)) * plotHeight;
      path += `${started ? " L" : "M"}${x.toFixed(2)} ${y.toFixed(2)}`;
      started = true;
    });
    if (path) svg.appendChild(makeSvgElement("path", { d: path, class: `series-path${field.main ? " is-main" : ""}`, "style": `--series-color:${field.color}` }));
  });

  const cursor = makeSvgElement("line", { x1: left, y1: top, x2: left, y2: bottom, class: "cursor-line" });
  svg.appendChild(cursor);
  const allPrimary = rows.map(row => Number(row[chart.fields[0].key])).filter(Number.isFinite);
  const current = allPrimary.at(-1);
  card.querySelector('[data-stat="low"]').textContent = allPrimary.length ? `${formatValue(Math.min(...allPrimary), 2)} ${chart.unit}` : "—";
  card.querySelector('[data-stat="high"]').textContent = allPrimary.length ? `${formatValue(Math.max(...allPrimary), 2)} ${chart.unit}` : "—";
  card.querySelector('[data-stat="now"]').textContent = Number.isFinite(current) ? `${formatValue(current, 2)} ${chart.unit}` : "—";

  svg.onpointermove = event => {
    if (rows.length < 1) return;
    const rect = svg.getBoundingClientRect();
    const viewX = ((event.clientX - rect.left) / rect.width) * width;
    const fraction = Math.min(1, Math.max(0, (viewX - left) / plotWidth));
    const index = Math.round(fraction * (rows.length - 1));
    const row = rows[index];
    const x = left + (rows.length < 2 ? 0 : index / (rows.length - 1)) * plotWidth;
    cursor.setAttribute("x1", x);
    cursor.setAttribute("x2", x);
    cursor.style.opacity = "1";
    tooltip.innerHTML = "";
    const heading = document.createElement("strong");
    heading.textContent = formatTime(row.sample_time, true);
    tooltip.appendChild(heading);
    chart.fields.forEach(field => {
      const line = document.createElement("span");
      line.className = "tooltip-row";
      line.style.setProperty("--series-color", field.color);
      const name = document.createElement("span");
      name.textContent = field.label;
      const value = document.createElement("b");
      value.textContent = `${formatValue(row[field.key], 3)} ${chart.unit}`;
      line.append(name, value);
      tooltip.appendChild(line);
    });
    tooltip.style.display = "block";
  };
  svg.onpointerleave = () => {
    cursor.style.opacity = "0";
    tooltip.style.display = "none";
  };
}

function renderRows(rows) {
  latestRows = rows;
  CHARTS.forEach((chart, index) => {
    const card = chartGrid.querySelector(`[data-chart="${index}"]`);
    renderChart(card, chart, rows);
  });
}

async function refresh() {
  try {
    const params = new URLSearchParams({ range: selectedRange, meter_id: String(selectedMeterId) });
    const response = await fetch(`/api/series?${params.toString()}`, { headers: { Accept: "application/json" } });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Dashboard query failed (${response.status})`);
    }
    const payload = await response.json();
    updateSummary(payload.latest);
    renderRows(payload.rows || []);
    document.getElementById("sample-count").textContent = `${payload.sample_count.toLocaleString()} INTERVALS · ${RANGE_LABELS[selectedRange].toUpperCase()}`;
  } catch (error) {
    setConnection("offline", "DATABASE OFFLINE");
    if (!latestRows.length) {
      document.getElementById("sample-count").textContent = "WAITING FOR DATABASE";
      chartGrid.querySelectorAll(".empty-chart").forEach(node => node.textContent = "DATABASE NOT RESPONDING");
    }
    showToast(error.message || "Could not load power readings");
  }
}

buildChartShells();
document.querySelectorAll(".range-control button").forEach(button => {
  button.addEventListener("click", () => {
    document.querySelectorAll(".range-control button").forEach(item => {
      item.classList.remove("selected");
      item.setAttribute("aria-pressed", "false");
    });
    button.classList.add("selected");
    button.setAttribute("aria-pressed", "true");
    selectedRange = button.dataset.range;
    refresh();
  });
});

document.getElementById("meter-select").addEventListener("change", event => {
  selectedMeterId = Number(event.currentTarget.value);
  refresh();
});

refresh();
setInterval(refresh, 5000);
