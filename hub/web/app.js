// Painel do hub: roteamento por hash, filtros globais e as seis abas (contrato §8).

import { get, MOCK } from "./api.js";
import { h, extLink } from "./dom.js";
import { fmt, rateBars, stackedColumns, withTable, costLine, outcomeBar, meter, simpleTable, hideTooltip } from "./charts.js";

// Largura real disponível para os gráficos (o SVG desenha nessa largura para o texto não escalar).
function fullWidth() {
  return Math.max(320, Math.min(1320, document.getElementById("main").clientWidth) - 48 - 34);
}
function halfWidth() {
  return window.innerWidth <= 900 ? fullWidth() : Math.floor((fullWidth() - 16) / 2);
}

// ---------- rótulos ----------

const SOURCE_LABELS = {
  negocio: "Negócio", seguranca: "Segurança", arquitetura: "Arquitetura", acoplamento: "Acoplamento",
  excesso: "Excesso de engenharia", testes: "Testes", engdocs: "Eng-docs", regras: "Regras do time",
};
const TIMINGS = [
  { key: "corrigir_agora", icon: "⛔", label: "Corrigir agora", hint: "Bloqueia o deploy" },
  { key: "proxima_parte", icon: "⏭️", label: "Próxima parte", hint: "Pode ir numa parte seguinte da mesma tarefa" },
  { key: "oportunidade", icon: "🏕️", label: "Oportunidade agora", hint: "Não é obrigatório, mas é barato corrigir já" },
  { key: "debito_tecnico", icon: "🧾", label: "Débito técnico", hint: "Já existia; merece tarefa própria" },
];
const TIMING_LABELS = Object.fromEntries(TIMINGS.map((t) => [t.key, `${t.icon} ${t.label}`]));
const SEVERITY_LABELS = { BLOQUEIA: "Bloqueia", AJUSTA: "Ajusta" };
const STATUS_LABELS = { posted: "Publicado", skipped: "Pulado", failed: "Falhou" };
const SKIP_LABELS = {
  repo_nao_configurado: "Repo não configurado", base_fora_do_escopo: "Base fora do escopo", ja_revisado: "Já revisado nesse commit",
  sem_codigo_de_producao: "Sem código de produção", nada_novo: "Nada novo desde o último review", diff_grande: "Diff grande demais",
  orcamento: "Orçamento do time atingido", trigger_comando: "Time revisa só com /review", draft: "PR em rascunho",
};
const OUTCOME_LABELS = { useful: "Acerto", rejected: "Erro (contestado)", ignored: "Ignorado", pending: "Aguardando" };
const VERDICT_LABELS = { accepted: "dev acatou", contested: "dev contestou", neutral: "dev respondeu" };
const DELIVERY_LABELS = {
  entrega: ["ok", "Entrega o que a tarefa pede"], parcial: ["warn", "Entrega parcial"],
  diverge: ["bad", "Diverge da tarefa"], sem_tarefa: ["", "Sem tarefa vinculada"],
};
const MODE_LABELS = { full: "completo", incremental: "incremental" };
const TRIGGER_LABELS = { auto: "automático", comando: "comando /review" };

const sourceLabel = (key) => SOURCE_LABELS[key] || key || "—";
const timingLabel = (key) => TIMING_LABELS[key] || key || "—";

// ---------- estado ----------

const STORAGE_KEY = "hub-filters";
const state = {
  filters: { team: "", preset: "30", start: "", end: "" },
  meta: null,
  runsFilter: { repo: "", status: "" },
  memoryRepo: "",
  rulesFilter: { q: "", scope: "" },
  renderToken: 0,
  lastRoute: null,
};

try {
  Object.assign(state.filters, JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}"));
} catch {
  /* ignora */
}

function isoDay(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function period() {
  const { preset, start, end } = state.filters;
  if (preset === "custom" && start && end) return { start, end };
  const days = Number(preset) || 30;
  const to = new Date();
  const from = new Date();
  from.setDate(to.getDate() - (days - 1));
  return { start: isoDay(from), end: isoDay(to) };
}

function periodDays() {
  const { start, end } = period();
  return Math.max(1, Math.round((new Date(end) - new Date(start)) / 86400000) + 1);
}

function params(extra = {}) {
  return { team: state.filters.team, ...period(), ...extra };
}

function saveFilters() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state.filters));
  } catch {
    /* ignora */
  }
}

function teamName(id) {
  return state.meta?.teams?.find((t) => t.id === id)?.name || id || "—";
}

// ---------- componentes ----------

function loading() {
  return h("div", { class: "state", role: "status" }, [h("span", { class: "spinner", "aria-hidden": "true" }), "Carregando…"]);
}

function errorState(error, retry) {
  return h("div", { class: "state error", role: "alert" }, [
    h("p", {}, `Não foi possível carregar: ${error.message || error}`),
    retry ? h("button", { type: "button", class: "btn", onclick: retry }, "Tentar de novo") : null,
  ]);
}

function emptyState(text) {
  return h("div", { class: "state" }, text);
}

function pageHead(title, hint) {
  const { start, end } = period();
  return h("div", { class: "page-head" }, [
    h("h1", {}, title),
    h("p", { class: "hint" }, hint || `${fmt.day(start)} a ${fmt.day(end)}${state.filters.team ? ` · ${teamName(state.filters.team)}` : " · todos os times"}`),
  ]);
}

function tile(label, value, sub, { hero = false } = {}) {
  return h("div", { class: `tile${hero ? " hero" : ""}` }, [
    h("div", { class: "tile-label" }, label),
    h("div", { class: "tile-value num" }, value),
    sub ? h("div", { class: "tile-sub" }, sub) : null,
  ]);
}

function card(children, cls = "") {
  return h("section", { class: `card ${cls}`.trim() }, children);
}

function cardTitle(title, hint) {
  return h("div", { class: "card-head" }, [h("h2", {}, title), hint ? h("span", { class: "hint" }, hint) : null]);
}

function chip(text, cls = "") {
  return h("span", { class: `chip ${cls}`.trim() }, text);
}

function outcome(key) {
  return h("span", { class: `outcome ${key}` }, OUTCOME_LABELS[key] || (key === "report_only" ? "Só no relatório" : key === "dropped" ? "Descartado" : key || "—"));
}

function rateText(group) {
  if (!group || !group.judged) return "—";
  return `${fmt.pct(group.hit_rate)} (${fmt.int(group.judged)} julgados)`;
}

// ---------- páginas ----------

async function pageOverview() {
  const data = await get("/api/overview", params());
  const q = data.quality || {};
  const runs = data.runs || {};
  const days = periodDays();
  const total = (runs.posted || 0) + (runs.skipped || 0) + (runs.failed || 0);
  if (!total) return [pageHead("Visão geral"), emptyState("Nenhuma execução no período. Ajuste o filtro de período ou time.")];
  return [
    pageHead("Visão geral"),
    h("div", { class: "tiles" }, [
      tile("Taxa de acerto", fmt.pct(q.hit_rate), q.judged ? `${fmt.int(q.judged)} comentários julgados` : "nenhum comentário julgado ainda", { hero: true }),
      tile("Comentários publicados", fmt.int(data.comments)),
      tile("Custo", fmt.money(data.cost_usd), `média ${fmt.money((data.cost_usd || 0) / days)} por dia`),
      tile("Execuções publicadas", fmt.int(runs.posted)),
      tile("Puladas", fmt.int(runs.skipped), "fora do escopo, sem mudança ou limite"),
      tile("Falhas", fmt.int(runs.failed)),
    ]),
    card([cardTitle("Desfecho dos comentários", "acerto = código corrigido ou dev acatou; erro = dev contestou ou 👎"), outcomeBar(q)]),
    card([
      cardTitle("Por time"),
      h("div", { class: "table-wrap" }, simpleTable(
        [
          { label: "Time", render: (row) => row.label || teamName(row.key) },
          { label: "Taxa de acerto", num: true, render: (row) => fmt.pct(row.hit_rate) },
          { label: "Julgados", num: true, render: (row) => fmt.int(row.judged || 0) },
          { label: "Execuções", num: true, render: (row) => fmt.int(row.runs || 0) },
          { label: "Custo", num: true, render: (row) => fmt.money(row.cost_usd) },
          { label: "Gasto médio/dia x orçamento/dia", render: (row) => meter((row.cost_usd || 0) / days, row.budget_usd) },
        ],
        (data.by_team || []).map((row) => ({ ...row, __class: row.low_sample ? "dim" : null })),
        { empty: "Nenhum time com execuções no período." },
      )),
    ]),
  ];
}

function attentionCard(attention = {}) {
  const items = [];
  for (const r of attention.rising || []) {
    items.push(h("li", {}, [h("strong", {}, r.label || sourceLabel(r.key)), ` — taxa de erro subiu de ${fmt.pct(r.rate_before)} para ${fmt.pct(r.rate_now)} nas últimas 4 semanas`]));
  }
  for (const v of attention.vanished || []) {
    items.push(h("li", {}, [h("strong", {}, v.label || sourceLabel(v.key)), ` — ${fmt.int(v.before)} comentários nas 4 semanas anteriores e nenhum nas últimas 4 (sumiu)`]));
  }
  for (const rep of attention.repeats || []) {
    items.push(h("li", {}, [h("strong", {}, `@${rep.dev}`), ` recebeu “${rep.label || sourceLabel(rep.key)}” ${fmt.int(rep.count)} vezes em 14 dias`]));
  }
  return card([
    cardTitle("Precisa de atenção", "só no painel; nada é notificado nem postado"),
    items.length ? h("ul", {}, items) : h("p", { class: "none" }, "Nada fora do normal: nenhuma lente ou regra piorou, sumiu ou se repetiu com o mesmo dev."),
  ], "attention");
}

async function pageQuality() {
  const data = await get("/api/quality", params());
  const total = data.total || {};
  if (!total.useful && !total.rejected && !total.ignored && !total.pending) {
    return [pageHead("Qualidade"), emptyState("Nenhum comentário publicado no período.")];
  }
  const weekly = stackedColumns(data.by_week || [], { ariaLabel: "Desfecho dos comentários por semana", width: fullWidth() });
  const groups = [
    ["Por lente", data.by_source, (g) => g.label || sourceLabel(g.key)],
    ["Por quando corrigir", data.by_timing, (g) => g.label || timingLabel(g.key)],
    ["Por severidade", data.by_severity, (g) => g.label || SEVERITY_LABELS[g.key] || g.key],
    ["Por regra", data.by_rule, (g) => g.label || g.key],
    ["Por modelo", data.by_model, (g) => g.label || g.key],
    ["Por repositório", data.by_repo, (g) => g.label || g.key],
  ];
  if (!state.filters.team) groups.push(["Por time", data.by_team, (g) => g.label || teamName(g.key)]);
  return [
    pageHead("Qualidade"),
    h("div", { class: "grid-2" }, [
      card([
        h("div", { class: "tile-label" }, "Taxa de acerto"),
        h("div", { class: "tile-value num hero-value" }, fmt.pct(total.hit_rate)),
        h("p", { class: "hint" }, `${fmt.int(total.judged || 0)} comentários julgados. Acerto = código corrigido perto da linha, arquivo citado alterado, dev acatou ou 👍. Erro = dev contestou, 👎 ou PR fechou sem sinal.`),
        outcomeBar(total),
      ]),
      attentionCard(data.attention),
    ]),
    card(withTable(weekly.chart, weekly.table, { title: "Desfecho por semana" })),
    h("div", { class: "grid-2" }, groups.map(([title, rows, labelOf]) => card(rateBars(rows || [], { title, labelOf, width: halfWidth() })))),
  ];
}

async function pageUsage() {
  const data = await get("/api/usage", params());
  const days = periodDays();
  const modelColumns = (first) => [
    { label: first, render: (row) => row.label || row.key },
    { label: "Execuções", num: true, render: (row) => fmt.int(row.runs) },
    { label: "Tokens entrada", num: true, render: (row) => fmt.compact(row.input_tokens) },
    { label: "Tokens saída", num: true, render: (row) => fmt.compact(row.output_tokens) },
    { label: "Custo", num: true, render: (row) => fmt.money(row.cost_usd) },
    { label: "Custo médio", num: true, render: (row) => fmt.money(row.avg_cost_usd) },
  ];
  return [
    pageHead("Uso"),
    card([
      cardTitle("Custo por time", "gasto médio por dia no período contra o orçamento diário do time"),
      h("div", { class: "table-wrap" }, simpleTable(
        [
          { label: "Time", render: (row) => row.label || teamName(row.key) },
          { label: "Execuções", num: true, render: (row) => fmt.int(row.runs) },
          { label: "Custo no período", num: true, render: (row) => fmt.money(row.cost_usd) },
          { label: "Orçamento/dia", num: true, render: (row) => fmt.money(row.budget_usd) },
          { label: "Uso do orçamento", render: (row) => meter((row.cost_usd || 0) / days, row.budget_usd) },
        ],
        data.by_team || [],
      )),
    ]),
    card(costLine(data.daily || [], { title: "Custo diário: estimado x faturado", width: fullWidth() })),
    h("div", { class: "grid-2" }, [
      card([cardTitle("Por modelo"), h("div", { class: "table-wrap" }, simpleTable(modelColumns("Modelo"), data.by_model || []))]),
      card([cardTitle("Por tier", "tier escolhido pelo tamanho e risco do PR"), h("div", { class: "table-wrap" }, simpleTable(modelColumns("Tier"), data.by_tier || []))]),
      card([
        cardTitle("Devs que mais recebem review", "autor do PR"),
        h("div", { class: "table-wrap" }, simpleTable(
          [
            { label: "Dev", render: (row) => `@${row.key}` },
            { label: "Execuções", num: true, render: (row) => fmt.int(row.runs) },
            { label: "Comentários", num: true, render: (row) => fmt.int(row.comments) },
          ],
          (data.by_dev || []).slice(0, 15),
        )),
      ]),
      card([
        cardTitle("Repositórios"),
        h("div", { class: "table-wrap" }, simpleTable(
          [
            { label: "Repo", render: (row) => row.key },
            { label: "Execuções", num: true, render: (row) => fmt.int(row.runs) },
            { label: "Custo", num: true, render: (row) => fmt.money(row.cost_usd) },
          ],
          data.by_repo || [],
        )),
      ]),
    ]),
    card([
      cardTitle("Por que execuções foram puladas", "pular não chama o Claude e não custa nada"),
      h("div", { class: "table-wrap" }, simpleTable(
        [
          { label: "Motivo", render: (row) => SKIP_LABELS[row.key] || row.key },
          { label: "Execuções", num: true, render: (row) => fmt.int(row.count) },
        ],
        data.skips || [],
        { empty: "Nenhuma execução pulada no período." },
      )),
    ]),
  ];
}

// ---------- regras ----------

function slugify(text) {
  return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "nova-regra";
}

function ruleContent(form) {
  const data = Object.fromEntries(new FormData(form).entries());
  const lines = ["---", `title: ${data.title.trim()}`, `severity: ${data.severity}`];
  if (data.repos.trim()) lines.push(`repos: ${data.repos.trim()}`);
  if (data.paths.trim()) lines.push(`paths: ${data.paths.trim()}`);
  if (data.reference.trim()) lines.push(`reference: ${data.reference.trim()}`);
  lines.push("active: true", "---", data.body.trim(), "");
  return { data, content: lines.join("\n") };
}

let ruleBaseUrl = "";

function setupRuleDialog() {
  const dialog = document.getElementById("rule-dialog");
  const form = document.getElementById("rule-form");
  const preview = document.getElementById("rule-preview");
  const open = document.getElementById("rule-open");
  const update = () => {
    const { data, content } = ruleContent(form);
    preview.textContent = content;
    const ready = data.title.trim() && data.body.trim() && ruleBaseUrl;
    const dir = !data.scope || data.scope === "global" ? "global" : `teams/${data.scope}`;
    if (ready) {
      open.href = `${ruleBaseUrl.replace(/\/$/, "")}/${dir}?filename=${encodeURIComponent(`${slugify(data.title)}.md`)}&value=${encodeURIComponent(content)}`;
      open.removeAttribute("aria-disabled");
    } else {
      open.href = "#";
      open.setAttribute("aria-disabled", "true");
    }
  };
  form.addEventListener("input", update);
  open.addEventListener("click", (event) => {
    if (open.getAttribute("aria-disabled") === "true") {
      event.preventDefault();
      form.reportValidity();
    }
  });
  document.getElementById("rule-cancel").addEventListener("click", () => dialog.close());
  document.getElementById("rule-copy").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      await navigator.clipboard.writeText(ruleContent(form).content);
      button.textContent = "Copiado";
    } catch {
      button.textContent = "Não deu para copiar";
    }
    setTimeout(() => { button.textContent = "Copiar conteúdo"; }, 1500);
  });
  dialog.addEventListener("close", hideTooltip);
  return update;
}

let updateRulePreview = () => {};

function openRuleDialog(prefill = {}) {
  const dialog = document.getElementById("rule-dialog");
  const form = document.getElementById("rule-form");
  const scope = document.getElementById("rule-scope");
  scope.replaceChildren(
    h("option", { value: "global" }, "Global (todos os times)"),
    ...(state.meta?.teams || []).map((team) => h("option", { value: team.id }, `Time: ${team.name}`)),
  );
  form.reset();
  for (const [key, value] of Object.entries(prefill)) {
    if (form.elements[key] && value) form.elements[key].value = value;
  }
  if (!prefill.scope && state.filters.team) scope.value = state.filters.team;
  updateRulePreview();
  dialog.showModal();
  form.elements.title.focus();
}

async function pageRules() {
  const data = await get("/api/rules", params());
  ruleBaseUrl = data.new_rule_url || "";
  const all = data.rules || [];
  const body = h("div", { class: "table-wrap" });
  const renderTable = () => {
    const q = state.rulesFilter.q.trim().toLowerCase();
    const sc = state.rulesFilter.scope;
    const rows = all
      .filter((r) => !q || `${r.id} ${r.title}`.toLowerCase().includes(q))
      .filter((r) => !sc || (sc === "global" ? r.scope === "global" : r.scope === sc))
      .sort((a, b) => (b.comments || 0) - (a.comments || 0))
      .map((r) => ({ ...r, __class: r.active === false ? "inactive" : null }));
    body.replaceChildren(simpleTable(
      [
        { label: "Regra", render: (r) => h("div", {}, [h("div", {}, r.title), h("small", { class: "num" }, r.id)]) },
        { label: "Escopo", render: (r) => (r.scope === "global" ? "Global" : teamName(r.scope)) },
        { label: "Severidade", render: (r) => chip(SEVERITY_LABELS[r.severity] || r.severity, `sev-${r.severity}`) },
        { label: "Ativa", render: (r) => (r.active === false ? "não" : "sim") },
        { label: "Onde vale", render: (r) => [r.repos?.length ? `repos: ${[].concat(r.repos).join(", ")}` : "todos os repos", h("br"), h("small", {}, r.paths?.length ? `paths: ${[].concat(r.paths).join(", ")}` : "qualquer arquivo")] },
        { label: "Comentários", num: true, render: (r) => fmt.int(r.comments || 0) },
        { label: "Taxa de acerto", num: true, render: (r) => rateText(r) },
        { label: "Arquivo", render: (r) => extLink(r.url, "ver no GitHub") },
      ],
      rows,
      { empty: all.length ? "Nenhuma regra com esse filtro." : "Nenhuma regra sincronizada do repositório de contexto." },
    ));
  };
  const search = h("input", { type: "search", placeholder: "Buscar regra", "aria-label": "Buscar regra", value: state.rulesFilter.q });
  search.addEventListener("input", () => { state.rulesFilter.q = search.value; renderTable(); });
  const scope = h("select", { "aria-label": "Escopo" }, [
    h("option", { value: "" }, "Todos os escopos"),
    h("option", { value: "global" }, "Global"),
    ...(state.meta?.teams || []).map((team) => h("option", { value: team.id }, team.name)),
  ]);
  scope.value = state.rulesFilter.scope;
  scope.addEventListener("change", () => { state.rulesFilter.scope = scope.value; renderTable(); });
  renderTable();
  return [
    pageHead("Regras", "Regras versionadas no repositório de contexto: valem no CI e na skill local dos devs."),
    card([
      h("div", { class: "toolbar" }, [
        h("label", { class: "field" }, [h("span", {}, "Buscar"), search]),
        h("label", { class: "field" }, [h("span", {}, "Escopo"), scope]),
        h("span", { class: "spacer" }),
        h("button", { type: "button", class: "btn btn-primary", onclick: () => openRuleDialog() }, "Propor regra"),
      ]),
      h("p", { class: "hint" }, "Taxa de acerto dos comentários que citaram a regra no período. Propor regra abre o arquivo pronto no GitHub para você abrir o PR."),
      body,
    ]),
  ];
}

// ---------- execuções ----------

async function pageRuns() {
  const repos = state.meta?.repos || [];
  const repoSel = h("select", { "aria-label": "Repositório" }, [h("option", { value: "" }, "Todos os repositórios"), ...repos.map((r) => h("option", { value: r.name }, r.name))]);
  repoSel.value = state.runsFilter.repo;
  const statusSel = h("select", { "aria-label": "Status" }, [h("option", { value: "" }, "Todos os status"), ...Object.entries(STATUS_LABELS).map(([k, v]) => h("option", { value: k }, v))]);
  statusSel.value = state.runsFilter.status;
  const onChange = () => {
    state.runsFilter = { repo: repoSel.value, status: statusSel.value };
    render();
  };
  repoSel.addEventListener("change", onChange);
  statusSel.addEventListener("change", onChange);

  const data = await get("/api/runs", params({ limit: 100, ...state.runsFilter }));
  const runs = data.runs || [];
  const table = simpleTable(
    [
      { label: "Quando", render: (r) => fmt.dateTime(r.created_at) },
      { label: "PR", render: (r) => h("div", {}, [h("a", { href: `#run=${r.id}` }, `${r.repo}#${r.pr_number}`), h("br"), h("small", {}, r.pr_title || "")]) },
      { label: "Autor", render: (r) => (r.pr_author ? `@${r.pr_author}` : "—") },
      { label: "Time", render: (r) => teamName(r.team) },
      { label: "Status", render: (r) => [chip(STATUS_LABELS[r.status] || r.status, `st-${r.status}`), r.backfilled ? h("div", {}, h("small", { title: "O hub estava fora no fim do review; os comentários foram recuperados do GitHub pelos marcadores, sem custo nem tokens." }, "recuperado do GitHub")) : null, r.skip_reason ? h("div", {}, h("small", {}, SKIP_LABELS[r.skip_reason] || r.skip_reason)) : null] },
      { label: "Modo · modelo", render: (r) => (r.status === "skipped" ? "—" : [MODE_LABELS[r.mode] || r.mode || "—", h("br"), h("small", {}, [r.tier, r.model].filter(Boolean).join(" · "))]) },
      { label: "Comentários", num: true, render: (r) => fmt.int(r.comments || 0) },
      { label: "Custo", num: true, render: (r) => fmt.money(r.cost_usd) },
      { label: "Duração", num: true, render: (r) => fmt.duration(r.duration_ms) },
    ],
    runs.map((r) => ({ ...r, __class: "clickable" })),
    { empty: "Nenhuma execução com esses filtros." },
  );
  table.addEventListener("click", (event) => {
    if (event.target.closest("a")) return;
    const row = event.target.closest("tr.clickable");
    if (!row) return;
    const link = row.querySelector("a[href^='#run=']");
    if (link) location.hash = link.getAttribute("href");
  });
  return [
    pageHead("Execuções"),
    card([
      h("div", { class: "toolbar" }, [h("label", { class: "field" }, [h("span", {}, "Repositório"), repoSel]), h("label", { class: "field" }, [h("span", {}, "Status"), statusSel])]),
      h("div", { class: "table-wrap" }, table),
    ]),
  ];
}

function slot(title, content) {
  const filled = content !== null && content !== undefined && content !== "";
  return h("section", { class: "slot" }, [h("h4", {}, title), filled ? content : h("div", { class: "empty" }, "Não informado.")]);
}

function findingCard(f) {
  const anchor = f.path ? `${f.path}${f.line ? `:${f.line}` : ""}` : null;
  const counter = f.counterpoint && (f.counterpoint.argument || f.counterpoint.why_it_fails)
    ? h("div", {}, [h("p", {}, [h("strong", {}, "Argumento: "), f.counterpoint.argument || "—"]), h("p", {}, [h("strong", {}, "Por que não se sustenta: "), f.counterpoint.why_it_fails || "—"])])
    : null;
  const reply = f.reply_verdict
    ? h("div", { class: "reply" }, [h("strong", {}, VERDICT_LABELS[f.reply_verdict] || f.reply_verdict), f.reply_author ? ` (@${f.reply_author})` : "", f.reply_reason ? ` — ${f.reply_reason}` : ""])
    : null;
  const signals = [];
  if (f.code_changed) signals.push("código alterado perto da linha");
  if (f.thumbs_up) signals.push(`👍 ${f.thumbs_up}`);
  if (f.thumbs_down) signals.push(`👎 ${f.thumbs_down}`);
  if (f.resolved) signals.push("thread resolvida");
  const status = f.kind === "report_only" || f.kind === "dropped" ? f.kind : f.outcome;
  return h("li", { class: `finding sev-${f.severity} kind-${f.kind}` }, [
    h("div", { class: "finding-head" }, [h("div", { class: "finding-title" }, f.title || "(sem título)"), outcome(status)]),
    h("div", { class: "finding-meta" }, [
      chip(SEVERITY_LABELS[f.severity] || f.severity, `sev-${f.severity}`),
      chip(sourceLabel(f.source)),
      f.rule ? chip(`regra ${f.rule}`) : null,
      f.origin === "pre_existente" ? chip("pré-existente", "warn") : null,
      anchor ? h("span", { class: "finding-anchor" }, anchor) : chip(f.kind === "general" ? "comentário geral" : "sem linha"),
      f.comment_url ? extLink(f.comment_url, "ver no PR") : null,
    ]),
    f.body ? h("p", { class: "finding-body" }, f.body) : null,
    reply,
    signals.length ? h("div", { class: "reply" }, `Sinais: ${signals.join(" · ")}`) : null,
    h("details", {}, [
      h("summary", {}, "Evidência, impacto no cliente e contraditório"),
      h("div", { class: "slots" }, [
        slot("Evidência", f.evidence ? h("pre", {}, f.evidence) : null),
        slot("Como afeta o cliente", f.customer_impact ? h("p", {}, f.customer_impact) : null),
        slot("Contraditório que o achado sobreviveu", counter),
      ]),
    ]),
  ]);
}

async function pageRun(id) {
  const run = await get(`/api/runs/${encodeURIComponent(id)}`);
  const findings = run.findings || [];
  const visible = findings.filter((f) => f.kind === "inline" || f.kind === "general");
  const reportOnly = findings.filter((f) => f.kind === "report_only");
  const dropped = findings.filter((f) => f.kind === "dropped");
  const groups = TIMINGS.map((t) => ({ ...t, items: visible.filter((f) => f.timing === t.key) }));
  const other = visible.filter((f) => !TIMINGS.some((t) => t.key === f.timing));
  if (other.length) groups.push({ key: "outros", icon: "•", label: "Sem classificação", hint: "", items: other });
  const delivery = run.delivery?.verdict ? DELIVERY_LABELS[run.delivery.verdict] || ["", run.delivery.verdict] : null;

  return [
    h("a", { class: "back", href: "#runs" }, "← Execuções"),
    h("div", { class: "page-head" }, [h("h1", {}, `${run.repo}#${run.pr_number}`), h("span", { class: "hint" }, run.pr_title || "")]),
    h("div", { class: "run-head" }, [
      chip(STATUS_LABELS[run.status] || run.status, `st-${run.status}`),
      run.skip_reason ? chip(SKIP_LABELS[run.skip_reason] || run.skip_reason) : null,
      run.backfilled ? chip("recuperado do GitHub (sem métricas de custo)", "warn") : null,
      run.team ? h("span", {}, teamName(run.team)) : null,
      run.pr_author ? h("span", {}, `@${run.pr_author}`) : null,
      run.mode ? h("span", {}, `review ${MODE_LABELS[run.mode] || run.mode}`) : null,
      run.tier || run.model ? h("span", {}, [run.tier, run.model].filter(Boolean).join(" · ")) : null,
      run.cost_usd !== null && run.cost_usd !== undefined ? h("span", { class: "num" }, fmt.money(run.cost_usd)) : null,
      run.duration_ms ? h("span", { class: "num" }, fmt.duration(run.duration_ms)) : null,
      h("span", {}, fmt.dateTime(run.created_at)),
      run.review_url ? extLink(run.review_url, "abrir review no GitHub") : null,
    ]),
    h("div", { class: "grid-2" }, [
      card([cardTitle("Resumo"), h("p", {}, run.summary || "Sem resumo.")]),
      card([
        cardTitle("Promessa x entrega", "contra a tarefa do ClickUp linkada no PR"),
        delivery
          ? h("div", { class: "delivery" }, [chip(delivery[1], delivery[0]), h("span", {}, run.delivery.reason || "")])
          : h("p", { class: "hint" }, "Não avaliado nesta execução."),
      ]),
    ]),
    visible.length
      ? h("div", {}, groups.filter((g) => g.items.length).map((g) => h("section", { class: "timing-group" }, [
        h("h3", {}, [`${g.icon} ${g.label}`, h("span", { class: "count" }, `· ${g.items.length}`), g.hint ? h("small", {}, `— ${g.hint}`) : null]),
        h("ul", { class: "findings" }, g.items.map(findingCard)),
      ])))
      : card(h("p", { class: "hint" }, run.status === "posted" ? "Review sem achados: o PR passou limpo." : "Esta execução não publicou comentários.")),
    reportOnly.length ? h("section", { class: "timing-group" }, [
      h("h3", {}, ["🧾 Só no relatório", h("span", { class: "count" }, `· ${reportOnly.length}`), h("small", {}, "— pré-existentes, não viraram comentário no PR")]),
      h("ul", { class: "findings" }, reportOnly.map(findingCard)),
    ]) : null,
    dropped.length ? h("details", { class: "timing-group" }, [
      h("summary", {}, `Descartados na publicação (${dropped.length}): arquivo ignorado, segredo no texto etc.`),
      h("ul", { class: "findings" }, dropped.map(findingCard)),
    ]) : null,
  ];
}

// ---------- memória ----------

async function pageMemory() {
  const repos = state.meta?.repos || [];
  const repoSel = h("select", { "aria-label": "Repositório" }, [h("option", { value: "" }, "Todos os repositórios"), ...repos.map((r) => h("option", { value: r.name }, r.name))]);
  repoSel.value = state.memoryRepo;
  repoSel.addEventListener("change", () => { state.memoryRepo = repoSel.value; render(); });
  const data = await get("/api/memory", { repo: state.memoryRepo, team: state.filters.team });
  const memories = [...(data.memories || [])].sort((a, b) => (b.count || 1) - (a.count || 1));
  const candidates = memories.filter((m) => (m.count || 1) >= 3).length;
  const toRule = (m) => {
    const repo = repos.find((r) => r.name === m.repo);
    openRuleDialog({
      title: `Não reportar: ${m.title}`,
      scope: repo?.team || "",
      repos: m.repo ? m.repo.split("/").pop() : "",
      paths: m.path || "",
      severity: "AJUSTA",
      body: `Contestado ${m.count || 1} vezes pelo time${m.repo ? ` em ${m.repo}` : ""}.\n\nMotivo: ${m.reason}\n\nNão reporte este caso. Reporte só quando...`,
    });
  };
  return [
    pageHead("Memória de descartes", "Quando o time contesta um comentário, o motivo volta como dado nos próximos reviews do repositório. O que se repete vira candidato a regra."),
    card([
      h("div", { class: "toolbar" }, [h("label", { class: "field" }, [h("span", {}, "Repositório"), repoSel]), candidates ? chip(`${candidates} candidatas a regra`, "warn") : null]),
      h("div", { class: "table-wrap" }, simpleTable(
        [
          { label: "Repo", render: (m) => m.repo || "—" },
          { label: "Lente / regra", render: (m) => [sourceLabel(m.source), m.rule ? h("br") : null, m.rule ? h("small", {}, m.rule) : null] },
          { label: "Arquivo", render: (m) => (m.path ? h("span", { class: "finding-anchor" }, m.path) : "—") },
          { label: "Comentário contestado", render: (m) => m.title },
          { label: "Motivo do time", render: (m) => m.reason },
          { label: "Vezes", num: true, render: (m) => fmt.int(m.count || 1) },
          { label: "Desde", render: (m) => fmt.day(m.created_at) },
          { label: "", render: (m) => ((m.count || 1) >= 3 ? h("button", { type: "button", class: "btn btn-small", onclick: () => toRule(m) }, "Transformar em regra") : "") },
        ],
        memories.map((m) => ({ ...m, __class: (m.count || 1) >= 3 ? "candidate" : null })),
        { empty: "Nenhum descarte registrado ainda." },
      )),
    ]),
  ];
}

// ---------- roteamento ----------

const PAGES = { overview: pageOverview, quality: pageQuality, usage: pageUsage, rules: pageRules, runs: pageRuns, memory: pageMemory };

function route() {
  const hash = location.hash.replace(/^#/, "");
  if (hash.startsWith("run=")) return { tab: "runs", run: hash.slice(4) };
  return { tab: PAGES[hash] ? hash : "overview" };
}

async function render() {
  const token = ++state.renderToken;
  const main = document.getElementById("main");
  const current = route();
  const key = current.run ? `run:${current.run}` : current.tab;
  for (const link of document.querySelectorAll(".tabs a")) {
    if (link.dataset.tab === current.tab) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  // filtros não se aplicam à tela de detalhe da execução
  document.getElementById("filters").classList.toggle("is-detail", Boolean(current.run));
  // mesma aba: mantém o quadro anterior esmaecido enquanto recarrega; aba nova: estado de carregando
  if (state.lastRoute === key && main.childElementCount) main.classList.add("refreshing");
  else main.replaceChildren(loading());
  state.lastRoute = key;
  hideTooltip();
  try {
    const content = current.run ? await pageRun(current.run) : await PAGES[current.tab]();
    if (token !== state.renderToken) return;
    main.replaceChildren(h("div", { class: "stack" }, content));
  } catch (error) {
    if (token !== state.renderToken) return;
    main.replaceChildren(errorState(error, render));
  } finally {
    if (token === state.renderToken) main.classList.remove("refreshing");
  }
}

// ---------- filtros e tema ----------

function syncFilterControls() {
  document.getElementById("f-team").value = state.filters.team;
  for (const button of document.querySelectorAll("#f-preset button")) {
    button.setAttribute("aria-checked", String(button.dataset.preset === state.filters.preset));
    button.tabIndex = button.dataset.preset === state.filters.preset ? 0 : -1;
  }
  const custom = document.getElementById("f-custom");
  custom.hidden = state.filters.preset !== "custom";
  const { start, end } = period();
  document.getElementById("f-start").value = state.filters.start || start;
  document.getElementById("f-end").value = state.filters.end || end;
}

function setupFilters() {
  const team = document.getElementById("f-team");
  team.addEventListener("change", () => {
    state.filters.team = team.value;
    saveFilters();
    render();
  });
  const presetGroup = document.getElementById("f-preset");
  presetGroup.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-preset]");
    if (!button) return;
    state.filters.preset = button.dataset.preset;
    if (state.filters.preset === "custom" && !state.filters.start) Object.assign(state.filters, period());
    saveFilters();
    syncFilterControls();
    if (state.filters.preset !== "custom") render();
  });
  presetGroup.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const buttons = [...presetGroup.querySelectorAll("button")];
    const index = buttons.findIndex((b) => b.dataset.preset === state.filters.preset);
    const next = buttons[(index + (event.key === "ArrowRight" ? 1 : buttons.length - 1)) % buttons.length];
    next.click();
    next.focus();
  });
  document.getElementById("f-apply").addEventListener("click", () => {
    const start = document.getElementById("f-start").value;
    const end = document.getElementById("f-end").value;
    if (!start || !end || start > end) return;
    Object.assign(state.filters, { start, end, preset: "custom" });
    saveFilters();
    render();
  });
}

function setupTheme() {
  const select = document.getElementById("theme");
  select.value = document.documentElement.getAttribute("data-theme") || "auto";
  select.addEventListener("change", () => {
    if (select.value === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", select.value);
    try {
      if (select.value === "auto") localStorage.removeItem("hub-theme");
      else localStorage.setItem("hub-theme", select.value);
    } catch {
      /* ignora */
    }
  });
}

async function boot() {
  setupTheme();
  setupFilters();
  updateRulePreview = setupRuleDialog();
  document.getElementById("mock-badge").hidden = !MOCK;
  try {
    state.meta = await get("/api/meta");
  } catch (error) {
    state.meta = { teams: [], repos: [] };
    console.warn("meta indisponível", error);
  }
  document.getElementById("user").textContent = state.meta.user || "";
  const team = document.getElementById("f-team");
  team.replaceChildren(h("option", { value: "" }, "Todos os times"), ...(state.meta.teams || []).map((t) => h("option", { value: t.id }, t.name)));
  if (state.filters.team && !(state.meta.teams || []).some((t) => t.id === state.filters.team)) state.filters.team = "";
  syncFilterControls();
  window.addEventListener("hashchange", render);
  window.addEventListener("scroll", hideTooltip, { passive: true });
  let resizeTimer = null;
  let lastWidth = window.innerWidth;
  window.addEventListener("resize", () => {
    if (Math.abs(window.innerWidth - lastWidth) < 40) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { lastWidth = window.innerWidth; render(); }, 250);
  });
  render();
}

boot();
