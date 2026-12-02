// Gráficos em SVG feitos à mão, seguindo a skill dataviz:
// marcas finas, ponta de dado arredondada (4px) e base reta, 2px de folga entre segmentos,
// grade em hairline, legenda sempre presente com 2+ séries, tooltip no hover e no foco,
// e visão de tabela em todo gráfico (nenhum valor fica só no tooltip).

import { h } from "./dom.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const tooltip = () => document.getElementById("tooltip");

export const fmt = {
  pct: (value) => (value === null || value === undefined || Number.isNaN(value) ? "—" : `${Math.round(value * 100)}%`),
  int: (value) => (value === null || value === undefined ? "—" : new Intl.NumberFormat("pt-BR").format(value)),
  compact: (value) => (value === null || value === undefined ? "—" : new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 }).format(value)),
  money: (value) => (value === null || value === undefined ? "—" : new Intl.NumberFormat("pt-BR", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)),
  moneyShort: (value) => (value === null || value === undefined ? "—" : `US$ ${new Intl.NumberFormat("pt-BR", { maximumFractionDigits: value >= 100 ? 0 : 2 }).format(value)}`),
  day: (iso) => {
    if (!iso) return "—";
    const [y, m, d] = iso.slice(0, 10).split("-");
    return `${d}/${m}${y && y !== String(new Date().getFullYear()) ? `/${y.slice(2)}` : ""}`;
  },
  dateTime: (iso) => {
    if (!iso) return "—";
    const date = new Date(iso.includes("T") ? iso : iso.replace(" ", "T") + "Z");
    if (Number.isNaN(date.getTime())) return iso;
    return new Intl.DateTimeFormat("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).format(date);
  },
  duration: (ms) => {
    if (ms === null || ms === undefined) return "—";
    const minutes = Math.floor(ms / 60000);
    const seconds = Math.round((ms % 60000) / 1000);
    return minutes ? `${minutes} min ${String(seconds).padStart(2, "0")} s` : `${seconds} s`;
  },
};

function s(tag, attrs = {}, children = []) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    el.setAttribute(key, String(value));
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined) continue;
    el.append(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return el;
}

/** Escala com ticks redondos: passo 1/2/2,5/5 × 10^k e topo múltiplo do passo. */
function niceScale(value, { integer = false } = {}) {
  const target = Math.max(value, integer ? 4 : 0) || 1;
  const raw = target / 4;
  const exp = Math.pow(10, Math.floor(Math.log10(raw)));
  const f = raw / exp;
  let step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * exp;
  if (integer) step = Math.max(1, Math.round(step));
  const max = Math.ceil(target / step) * step;
  const ticks = [];
  for (let v = 0; v <= max + step / 2; v += step) ticks.push(Number(v.toFixed(6)));
  return { max, ticks };
}

/** Largura útil do container onde o gráfico vai entrar (o SVG usa a largura real para o texto não escalar). */
export function widthOf(selectorOrNumber, fallback = 720) {
  if (typeof selectorOrNumber === "number") return Math.max(320, selectorOrNumber);
  return fallback;
}

/** Retângulo com topo arredondado (ponta de dado) e base reta. */
function roundedTop(x, y, w, hgt, r) {
  const rr = Math.min(r, w / 2, hgt);
  return `M${x},${y + hgt}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + hgt}Z`;
}

/** Retângulo com a ponta direita arredondada e base (esquerda) reta. */
function roundedRight(x, y, w, hgt, r) {
  const rr = Math.min(r, hgt / 2, w);
  return `M${x},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + hgt - rr}Q${x + w},${y + hgt} ${x + w - rr},${y + hgt}H${x}Z`;
}

// ---------- tooltip ----------

function showTooltip(title, rows, anchor) {
  const tip = tooltip();
  if (!tip) return;
  tip.replaceChildren(
    h("div", { class: "tt-title" }, title),
    ...rows.map((row) =>
      h("div", { class: "tt-row" }, [
        row.keyClass ? h("span", { class: `tt-key ${row.keyClass}` }) : null,
        h("strong", {}, row.value),
        h("span", {}, row.label),
      ]),
    ),
  );
  tip.hidden = false;
  const box = tip.getBoundingClientRect();
  let left;
  let top;
  if (anchor.clientX !== undefined) {
    left = anchor.clientX + 14;
    top = anchor.clientY + 14;
  } else {
    const rect = anchor.getBoundingClientRect();
    left = rect.left + rect.width / 2 + 8;
    top = rect.top - box.height - 8;
    if (top < 8) top = rect.bottom + 8;
  }
  if (left + box.width > window.innerWidth - 8) left = Math.max(8, left - box.width - 28);
  if (top + box.height > window.innerHeight - 8) top = Math.max(8, top - box.height - 28);
  tip.style.left = `${left}px`;
  tip.style.top = `${top}px`;
}

export function hideTooltip() {
  const tip = tooltip();
  if (tip) tip.hidden = true;
}

function bindHover(target, content, highlight) {
  const enter = (event) => {
    const { title, rows } = content();
    showTooltip(title, rows, event.type === "focus" ? target : event);
    highlight?.(true);
  };
  const leave = () => {
    hideTooltip();
    highlight?.(false);
  };
  target.addEventListener("pointermove", enter);
  target.addEventListener("pointerleave", leave);
  target.addEventListener("focus", enter);
  target.addEventListener("blur", leave);
}

// ---------- moldura: legenda + alternância gráfico/tabela ----------

export function legend(items) {
  return h(
    "div",
    { class: "legend" },
    items.map((item) =>
      h("span", { class: "legend-item" }, [h("span", { class: `${item.line ? "key-line" : "key-rect"} ${item.keyClass}`, "aria-hidden": "true" }), item.label]),
    ),
  );
}

/** Envolve um gráfico com a alternância "Gráfico | Tabela" (a tabela é sempre a fonte acessível). */
export function withTable(chartEl, tableEl, { title } = {}) {
  const chartBtn = h("button", { type: "button", class: "btn btn-small", "aria-pressed": "true" }, "Gráfico");
  const tableBtn = h("button", { type: "button", class: "btn btn-small", "aria-pressed": "false" }, "Tabela");
  const tableBox = h("div", { class: "table-wrap", hidden: true }, tableEl);
  const show = (asTable) => {
    chartEl.hidden = asTable;
    tableBox.hidden = !asTable;
    chartBtn.setAttribute("aria-pressed", String(!asTable));
    tableBtn.setAttribute("aria-pressed", String(asTable));
  };
  chartBtn.addEventListener("click", () => show(false));
  tableBtn.addEventListener("click", () => show(true));
  return h("div", { class: "chart-frame" }, [
    h("div", { class: "card-head" }, [title ? h("h2", {}, title) : h("span"), h("div", { class: "view-toggle", role: "group", "aria-label": "Visualização" }, [chartBtn, tableBtn])]),
    chartEl,
    tableBox,
  ]);
}

export function simpleTable(columns, rows, { empty = "Sem dados no período." } = {}) {
  return h("table", {}, [
    h("thead", {}, h("tr", {}, columns.map((col) => h("th", { scope: "col", class: col.num ? "num" : null }, col.label)))),
    h(
      "tbody",
      {},
      rows.length
        ? rows.map((row) => h("tr", { class: row.__class || null }, columns.map((col) => h("td", { class: col.num ? "num" : null }, col.render ? col.render(row) : String(row[col.key] ?? "—")))))
        : h("tr", { class: "empty-row" }, h("td", { colspan: String(columns.length) }, empty)),
    ),
  ]);
}

// ---------- colunas empilhadas por semana ----------

export const OUTCOME_SERIES = [
  { key: "useful", label: "Acerto", keyClass: "k-useful", markClass: "m-useful" },
  { key: "rejected", label: "Erro (contestado)", keyClass: "k-rejected", markClass: "m-rejected" },
  { key: "ignored", label: "Ignorado", keyClass: "k-ignored", markClass: "m-ignored" },
  { key: "pending", label: "Aguardando", keyClass: "k-pending", markClass: "m-pending" },
];

export function stackedColumns(rows, { series = OUTCOME_SERIES, xKey = "week", xLabel = (row) => `sem. ${fmt.day(row[xKey])}`, ariaLabel = "", width = 720 } = {}) {
  const W = Math.max(320, width);
  const H = 240;
  const m = { l: 40, r: 8, t: 12, b: 30 };
  const plotW = W - m.l - m.r;
  const plotH = H - m.t - m.b;
  const totals = rows.map((row) => series.reduce((acc, sr) => acc + (row[sr.key] || 0), 0));
  const { max, ticks } = niceScale(Math.max(0, ...totals), { integer: true });
  const y = (v) => m.t + plotH - (v / max) * plotH;
  const band = rows.length ? plotW / rows.length : plotW;
  const barW = Math.min(24, band * 0.6);
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": ariaLabel });

  ticks.forEach((v, i) => {
    const yy = y(v);
    svg.append(s("line", { class: i === 0 ? "axis-line" : "grid-line", x1: m.l, x2: W - m.r, y1: yy, y2: yy }));
    svg.append(s("text", { class: "tick", x: m.l - 6, y: yy + 4, "text-anchor": "end" }, fmt.int(v)));
  });

  const labelEvery = Math.max(1, Math.ceil(rows.length / Math.max(1, Math.floor(plotW / 56))));
  rows.forEach((row, index) => {
    const cx = m.l + band * index + band / 2;
    const group = s("g", { class: "bar-group", tabindex: "0", "aria-label": `${xLabel(row)}: ${series.map((sr) => `${sr.label} ${row[sr.key] || 0}`).join(", ")}` });
    let acc = 0;
    const present = series.filter((sr) => (row[sr.key] || 0) > 0);
    present.forEach((sr, segIndex) => {
      const v = row[sr.key];
      const top = y(acc + v);
      const bottom = y(acc);
      const isTop = segIndex === present.length - 1;
      const gap = segIndex > 0 ? 2 : 0; // folga de 2px na cor da superfície entre segmentos
      const hgt = Math.max(0, bottom - top - gap);
      if (hgt > 0) {
        if (isTop) group.append(s("path", { class: `mark ${sr.markClass}`, d: roundedTop(cx - barW / 2, top, barW, hgt, 4) }));
        else group.append(s("rect", { class: `mark ${sr.markClass}`, x: cx - barW / 2, y: top, width: barW, height: hgt }));
      }
      acc += v;
    });
    const hit = s("rect", { class: "hit", x: m.l + band * index, y: m.t, width: band, height: plotH });
    group.prepend(hit);
    bindHover(group, () => ({
      title: xLabel(row),
      rows: series.map((sr) => ({ value: fmt.int(row[sr.key] || 0), label: sr.label, keyClass: sr.keyClass })),
    }), (on) => group.classList.toggle("hovered", on));
    svg.append(group);
    if (index % labelEvery === 0) svg.append(s("text", { class: "tick", x: cx, y: H - 10, "text-anchor": "middle" }, fmt.day(row[xKey])));
  });
  if (!rows.length) svg.append(s("text", { class: "tick", x: W / 2, y: H / 2, "text-anchor": "middle" }, "Sem dados no período"));

  const table = simpleTable(
    [{ label: "Semana", render: (row) => fmt.day(row[xKey]) }, ...series.map((sr) => ({ label: sr.label, num: true, render: (row) => fmt.int(row[sr.key] || 0) }))],
    rows,
  );
  const chart = h("div", {}, [legend(series), svg]);
  return { chart, table };
}

// ---------- barras horizontais de taxa de acerto ----------

function truncate(text, max) {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

function rateSvg(groups, { ariaLabel, width = 560 }) {
  const W = Math.max(320, width);
  const rowH = 30;
  const labelW = Math.min(220, Math.round(W * 0.34));
  const valueW = 140;
  const barMax = W - labelW - valueW;
  const H = Math.max(rowH, groups.length * rowH) + 4;
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": ariaLabel });
  // grade a 50% e 100%
  for (const frac of [0, 0.5, 1]) {
    const xx = labelW + barMax * frac;
    svg.append(s("line", { class: frac === 0 ? "axis-line" : "grid-line", x1: xx, x2: xx, y1: 0, y2: H - 4 }));
  }
  groups.forEach((group, index) => {
    const yy = index * rowH + 8;
    const label = group.label || group.key || "—";
    const g = s("g", { class: "bar-group", tabindex: "0", "aria-label": `${label}: ${fmt.pct(group.hit_rate)} de acerto, ${group.judged || 0} julgados` });
    g.append(s("rect", { class: "hit", x: 0, y: yy - 6, width: W, height: rowH }));
    g.append(s("text", { class: "label", x: labelW - 10, y: yy + 11, "text-anchor": "end" }, [truncate(label, Math.floor(labelW / 7)), s("title", {}, label)]));
    const w = group.hit_rate === null || group.hit_rate === undefined ? 0 : Math.max(group.hit_rate > 0 ? 3 : 0, barMax * group.hit_rate);
    if (w > 0) g.append(s("path", { class: "mark m-rate", d: roundedRight(labelW, yy, w, 14, 4) }));
    g.append(s("text", { class: "value", x: labelW + w + 6, y: yy + 11 }, fmt.pct(group.hit_rate)));
    g.append(s("text", { class: "tick", x: W - 2, y: yy + 11, "text-anchor": "end" }, `${fmt.int(group.judged || 0)} julgados`));
    bindHover(g, () => ({
      title: label,
      rows: [
        { value: fmt.pct(group.hit_rate), label: "taxa de acerto" },
        { value: fmt.int(group.useful || 0), label: "acertos", keyClass: "k-useful" },
        { value: fmt.int(group.rejected || 0), label: "contestados", keyClass: "k-rejected" },
        { value: fmt.int(group.ignored || 0), label: "ignorados", keyClass: "k-ignored" },
        { value: fmt.int(group.pending || 0), label: "aguardando", keyClass: "k-pending" },
      ],
    }), (on) => g.classList.toggle("hovered", on));
    svg.append(g);
  });
  return svg;
}

export function rateBars(groups, { title, labelOf = (g) => g.label || g.key, ariaLabel, width = 560 } = {}) {
  const named = (groups || []).map((g) => ({ ...g, label: labelOf(g) }));
  const solid = named.filter((g) => !g.low_sample).sort((a, b) => (b.judged || 0) - (a.judged || 0));
  const small = named.filter((g) => g.low_sample);
  const chart = h("div", {});
  if (!named.length) chart.append(h("p", { class: "hint" }, "Sem comentários julgados no período."));
  if (solid.length) chart.append(rateSvg(solid, { ariaLabel: ariaLabel || `Taxa de acerto por ${title || "grupo"}`, width }));
  else if (named.length) chart.append(h("p", { class: "hint" }, "Nenhum grupo com 5 ou mais julgados ainda."));
  if (small.length) {
    chart.append(
      h("details", { class: "low-sample" }, [
        h("summary", {}, `Amostra pequena (menos de 5 julgados): ${small.length} ${small.length === 1 ? "grupo" : "grupos"}`),
        rateSvg(small, { ariaLabel: `Grupos com amostra pequena: ${title || ""}`, width }),
      ]),
    );
  }
  const table = simpleTable(
    [
      { label: title || "Grupo", render: (g) => g.label },
      { label: "Acerto", num: true, render: (g) => fmt.pct(g.hit_rate) },
      { label: "Acertos", num: true, render: (g) => fmt.int(g.useful || 0) },
      { label: "Contestados", num: true, render: (g) => fmt.int(g.rejected || 0) },
      { label: "Ignorados", num: true, render: (g) => fmt.int(g.ignored || 0) },
      { label: "Aguardando", num: true, render: (g) => fmt.int(g.pending || 0) },
      { label: "Amostra", render: (g) => (g.low_sample ? "pequena" : "ok") },
    ],
    named.map((g) => ({ ...g, __class: g.low_sample ? "dim" : null })),
  );
  return withTable(chart, table, { title });
}

// ---------- barras horizontais de frequência (empilhadas por desfecho) ----------

// Procedentes primeiro (acerto, aguardando, ignorado) e o contestado por último: a parte cheia à esquerda é o que
// de fato volta; o vermelho no fim é ruído do bot.
export const FREQ_SERIES = [
  OUTCOME_SERIES[0], OUTCOME_SERIES[3], OUTCOME_SERIES[2], OUTCOME_SERIES[1],
];

/**
 * Frequência por grupo em barras horizontais empilhadas por desfecho.
 * rows: [{label, useful, rejected, ignored, pending, ...}]; note(row) = texto à direita (ex.: "em 3 devs").
 */
export function countBars(rows, { title, labelOf = (r) => r.label || r.key, note = () => "", ariaLabel, width = 560, max: maxRows = 12, onSelect = null } = {}) {
  const shown = rows.slice(0, maxRows);
  const W = Math.max(320, width);
  const rowH = 30;
  const labelW = Math.min(230, Math.round(W * 0.34));
  const noteW = Math.min(170, Math.round(W * 0.22));
  const barMax = W - labelW - noteW - 40;
  const H = Math.max(rowH, shown.length * rowH) + 4;
  const top = Math.max(1, ...shown.map((r) => FREQ_SERIES.reduce((acc, sr) => acc + (r[sr.key] || 0), 0)));
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": ariaLabel || title || "Frequência" });
  svg.append(s("line", { class: "axis-line", x1: labelW, x2: labelW, y1: 0, y2: H - 4 }));
  shown.forEach((row, index) => {
    const yy = index * rowH + 8;
    const label = labelOf(row) || "—";
    const total = FREQ_SERIES.reduce((acc, sr) => acc + (row[sr.key] || 0), 0);
    const valid = total - (row.rejected || 0);
    const g = s("g", { class: `bar-group${onSelect ? " clickable" : ""}`, tabindex: "0", "aria-label": `${label}: ${valid} procedentes de ${total}` });
    g.append(s("rect", { class: "hit", x: 0, y: yy - 6, width: W, height: rowH }));
    g.append(s("text", { class: "label", x: labelW - 10, y: yy + 11, "text-anchor": "end" }, [truncate(label, Math.floor(labelW / 7)), s("title", {}, label)]));
    let x = labelW;
    const present = FREQ_SERIES.filter((sr) => (row[sr.key] || 0) > 0);
    present.forEach((sr, segIndex) => {
      const w = Math.max(2, (row[sr.key] / top) * barMax) - (segIndex > 0 ? 2 : 0);
      if (segIndex > 0) x += 2;
      if (segIndex === present.length - 1) g.append(s("path", { class: `mark ${sr.markClass}`, d: roundedRight(x, yy, w, 14, 4) }));
      else g.append(s("rect", { class: `mark ${sr.markClass}`, x, y: yy, width: w, height: 14 }));
      x += w;
    });
    g.append(s("text", { class: "value", x: x + 6, y: yy + 11 }, fmt.int(valid)));
    g.append(s("text", { class: "tick", x: W - 2, y: yy + 11, "text-anchor": "end" }, note(row)));
    bindHover(g, () => ({
      title: label,
      rows: [
        { value: fmt.int(valid), label: "procedentes (sem os contestados)" },
        ...FREQ_SERIES.map((sr) => ({ value: fmt.int(row[sr.key] || 0), label: sr.label.toLowerCase(), keyClass: sr.keyClass })),
        ...(note(row) ? [{ value: "", label: note(row) }] : []),
      ],
    }), (on) => g.classList.toggle("hovered", on));
    if (onSelect) {
      g.addEventListener("click", () => onSelect(row));
      g.addEventListener("keydown", (event) => { if (event.key === "Enter") onSelect(row); });
    }
    svg.append(g);
  });
  const chart = h("div", {}, [legend(FREQ_SERIES), shown.length ? svg : h("p", { class: "hint" }, "Nenhum apontamento no período.")]);
  if (rows.length > shown.length) chart.append(h("p", { class: "hint" }, `Mostrando os ${shown.length} mais frequentes de ${rows.length}. A tabela tem todos.`));
  const table = simpleTable(
    [
      { label: title || "Tipo", render: (r) => labelOf(r) },
      { label: "Procedentes", num: true, render: (r) => fmt.int(FREQ_SERIES.reduce((a, sr) => a + (r[sr.key] || 0), 0) - (r.rejected || 0)) },
      ...FREQ_SERIES.map((sr) => ({ label: sr.label, num: true, render: (r) => fmt.int(r[sr.key] || 0) })),
      { label: "", render: (r) => note(r) || "" },
    ],
    rows,
  );
  return withTable(chart, table, { title });
}

// ---------- linha: custo diário estimado x faturado ----------

export const COST_SERIES = [
  { key: "estimated_usd", label: "Estimado (Claude Code)", keyClass: "k-estimated", lineClass: "l-estimated", dotClass: "d-estimated" },
  { key: "billed_usd", label: "Faturado (Anthropic)", keyClass: "k-billed", lineClass: "l-billed", dotClass: "d-billed" },
];

export function costLine(days, { title = "Custo diário", width = 720 } = {}) {
  const W = Math.max(320, width);
  const H = 240;
  const m = { l: 56, r: 72, t: 14, b: 30 };
  const plotW = W - m.l - m.r;
  const plotH = H - m.t - m.b;
  const values = days.flatMap((d) => COST_SERIES.map((sr) => d[sr.key]).filter((v) => v !== null && v !== undefined));
  const { max, ticks } = niceScale(Math.max(0, ...values));
  const x = (i) => m.l + (days.length <= 1 ? plotW / 2 : (plotW * i) / (days.length - 1));
  const y = (v) => m.t + plotH - (v / max) * plotH;
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${title}: estimado e faturado por dia` });

  ticks.forEach((v, i) => {
    svg.append(s("line", { class: i === 0 ? "axis-line" : "grid-line", x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }));
    svg.append(s("text", { class: "tick", x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, fmt.moneyShort(v)));
  });
  const labelEvery = Math.max(1, Math.ceil(days.length / Math.max(1, Math.floor(plotW / 60))));
  days.forEach((d, i) => {
    const last = i === days.length - 1;
    const roomBeforeLast = days.length - 1 - i >= Math.ceil(labelEvery * 0.7);
    if (last || (i % labelEvery === 0 && roomBeforeLast)) svg.append(s("text", { class: "tick", x: x(i), y: H - 10, "text-anchor": "middle" }, fmt.day(d.day)));
  });

  const ends = [];
  for (const sr of COST_SERIES) {
    // dia sem valor (faturado chega com atraso) quebra a linha em vez de cair a zero
    let path = "";
    let pen = false;
    let last = null;
    days.forEach((d, i) => {
      const v = d[sr.key];
      if (v === null || v === undefined) {
        pen = false;
        return;
      }
      path += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
      last = { i, v };
    });
    if (path) svg.append(s("path", { class: sr.lineClass, d: path }));
    if (last) {
      svg.append(s("circle", { class: sr.dotClass, cx: x(last.i), cy: y(last.v), r: 4 }));
      ends.push({ sr, ...last });
    }
  }
  // rótulo no fim da linha só quando os dois finais não colidem (senão legenda + tooltip)
  const collide = ends.length === 2 && Math.abs(y(ends[0].v) - y(ends[1].v)) < 16;
  if (!collide) {
    for (const end of ends) svg.append(s("text", { class: "value", x: x(end.i) + 8, y: y(end.v) + 4 }, fmt.moneyShort(end.v)));
  }

  // crosshair: acha o X mais próximo; teclado com setas
  const cross = s("line", { class: "crosshair", x1: 0, x2: 0, y1: m.t, y2: m.t + plotH, visibility: "hidden" });
  svg.append(cross);
  const overlay = s("rect", { class: "hit", x: m.l, y: m.t, width: plotW, height: plotH, tabindex: days.length ? "0" : null, "aria-label": "Use as setas para percorrer os dias" });
  svg.append(overlay);
  let current = days.length - 1;
  const readout = (index, anchor) => {
    if (!days.length) return;
    current = Math.max(0, Math.min(days.length - 1, index));
    const d = days[current];
    cross.setAttribute("x1", x(current));
    cross.setAttribute("x2", x(current));
    cross.setAttribute("visibility", "visible");
    showTooltip(
      fmt.day(d.day),
      [
        ...COST_SERIES.map((sr) => ({ value: d[sr.key] === null || d[sr.key] === undefined ? "—" : fmt.money(d[sr.key]), label: sr.label, keyClass: sr.keyClass })),
        { value: fmt.int(d.runs || 0), label: "execuções" },
      ],
      anchor,
    );
  };
  overlay.addEventListener("pointermove", (event) => {
    const box = svg.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * W;
    const index = days.length <= 1 ? 0 : Math.round(((px - m.l) / plotW) * (days.length - 1));
    readout(index, event);
  });
  const clear = () => {
    cross.setAttribute("visibility", "hidden");
    hideTooltip();
  };
  overlay.addEventListener("pointerleave", clear);
  overlay.addEventListener("blur", clear);
  overlay.addEventListener("focus", () => readout(current, overlay));
  overlay.addEventListener("keydown", (event) => {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      readout(current + (event.key === "ArrowRight" ? 1 : -1), overlay);
    }
  });
  if (!days.length) svg.append(s("text", { class: "tick", x: W / 2, y: H / 2, "text-anchor": "middle" }, "Sem dados no período"));

  const chart = h("div", {}, [legend(COST_SERIES.map((sr) => ({ ...sr, line: true }))), svg]);
  const table = simpleTable(
    [
      { label: "Dia", render: (d) => fmt.day(d.day) },
      { label: "Estimado", num: true, render: (d) => fmt.money(d.estimated_usd) },
      { label: "Faturado", num: true, render: (d) => fmt.money(d.billed_usd) },
      { label: "Execuções", num: true, render: (d) => fmt.int(d.runs || 0) },
    ],
    days,
  );
  return withTable(chart, table, { title });
}

// ---------- figuras HTML ----------

/** Barra segmentada de um todo (acertos/erros/ignorados/aguardando) com legenda. */
export function outcomeBar(group) {
  const total = OUTCOME_SERIES.reduce((acc, sr) => acc + (group?.[sr.key] || 0), 0);
  const bar = h("div", { class: "segbar", role: "img", "aria-label": OUTCOME_SERIES.map((sr) => `${sr.label}: ${group?.[sr.key] || 0}`).join(", ") });
  for (const sr of OUTCOME_SERIES) {
    const v = group?.[sr.key] || 0;
    if (!v) continue;
    const seg = h("span", { class: sr.keyClass, tabindex: "0" });
    seg.style.flexGrow = String(v);
    bindHover(seg, () => ({ title: sr.label, rows: [{ value: fmt.int(v), label: `${Math.round((v / total) * 100)}% dos comentários`, keyClass: sr.keyClass }] }));
    bar.append(seg);
  }
  if (!total) bar.append(h("span", { class: "k-pending" }));
  return h("div", {}, [bar, legend(OUTCOME_SERIES.map((sr) => ({ ...sr, label: `${sr.label} ${fmt.int(group?.[sr.key] || 0)}` })))]);
}

/** Medidor gasto x orçamento (o preenchimento carrega o estado; trilho no mesmo tom). */
export function meter(spent, budget) {
  if (!budget) return h("span", { class: "hint" }, "sem orçamento");
  const ratio = spent / budget;
  const fill = h("span");
  fill.style.width = `${Math.min(100, ratio * 100)}%`;
  const cls = ratio >= 1 ? "meter over" : ratio >= 0.8 ? "meter near" : "meter";
  const state = ratio >= 1 ? " · estourou" : ratio >= 0.8 ? " · perto do limite" : "";
  return h("div", { class: "meter-cell" }, [
    h("div", { class: cls, role: "meter", "aria-valuemin": "0", "aria-valuemax": String(budget), "aria-valuenow": String(spent.toFixed(2)), "aria-label": "gasto x orçamento" }, fill),
    h("span", { class: "num" }, `${Math.round(ratio * 100)}%${state}`),
  ]);
}
