/* Pauta Radar 360 — dashboard (sem dependências externas). Todo texto vindo da API é escapado. */
"use strict";

const MATCH = "partida-demo-01";
const MAX_MIN = 95;

const TEMAS = {
  lance_jogo: { nome: "Lances do jogo", cor: "--s1" },
  arbitragem_regras: { nome: "Arbitragem e regras", cor: "--s2" },
  atleta_perfil: { nome: "Perfil de atletas", cor: "--s3" },
  competicoes_pos_copa: { nome: "Competições pós-Copa", cor: "--s4" },
  tatica_escalacao: { nome: "Tática e escalação", cor: "--s5" },
  historia_modalidade: { nome: "História da modalidade", cor: "--s6" },
  produtos_patrocinio: { nome: "Produtos e patrocínio", cor: "--s7" },
  transmissao: { nome: "Transmissão", cor: "--s8" },
  outro: { nome: "Outro", cor: "--text-secondary" },
};
const INTENCOES = {
  duvida: "dúvida", pedido_conteudo: "pedido de conteúdo", interesse_comercial: "interesse comercial",
  opiniao: "opinião", torcida: "torcida", reclamacao: "reclamação", spam: "spam", outro: "outro",
};
const COMPONENTES = [
  { k: "demanda", nome: "Demanda", cor: "--s1" },
  { k: "crescimento", nome: "Crescimento", cor: "--s2" },
  { k: "intencao", nome: "Intenção", cor: "--s3" },
  { k: "lacuna", nome: "Lacuna no catálogo", cor: "--s4" },
];

const $ = (s, el = document) => el.querySelector(s);
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const tema = (k) => TEMAS[k]?.nome ?? k;
const fmt = (n, d = 0) => Number(n).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  let body = null;
  try { body = await r.json(); } catch { /* sem corpo */ }
  if (!r.ok) {
    const det = body?.detail;
    const msg = typeof det === "string" ? det : Array.isArray(det) ? det.map((d) => d.msg).join("; ") : `erro ${r.status}`;
    const e = new Error(msg); e.status = r.status; throw e;
  }
  return body;
}

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("on");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("on"), 2600);
}

const tip = {
  el: null,
  show(html, x, y) {
    this.el ??= $("#tooltip");
    this.el.innerHTML = html; this.el.classList.add("on");
    const w = this.el.offsetWidth, h = this.el.offsetHeight;
    this.el.style.left = Math.min(window.innerWidth - w - 8, x + 14) + "px";
    this.el.style.top = Math.max(8, y - h - 10) + "px";
  },
  hide() { this.el?.classList.remove("on"); },
};

/* ================================================================ estado */
const state = {
  minute: MAX_MIN, playing: false, timer: null, comments: [], trends: null,
  hidden: new Set(), shownIds: new Set(), opps: [], selOpp: null, finalVolumes: null,
};

/* ================================================================ abas */
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
function showView(v) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
  document.querySelectorAll(".view").forEach((s) => s.classList.toggle("active", s.id === "view-" + v));
  if (v === "oportunidades") loadOpps();
  if (v === "auditoria") loadAudit();
  if (v === "legado") loadLegacy();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

/* ================================================================ saúde da IA */
async function checkHealth() {
  const el = $("#aiStatus");
  try {
    const h = await api("/api/health?provider=ollama");
    el.className = "badge ai " + (h.provedor_ok ? "ok" : "err");
    el.querySelector("span").title = "Ollama em 127.0.0.1"; el.querySelector("span").textContent = h.provedor_ok ? "IA real · qwen3:8b local" : "IA local indisponível";
    el.title = h.detalhe || "";
  } catch (e) {
    el.className = "badge ai err"; el.querySelector("span").textContent = "API indisponível";
  }
}

/* ================================================================ radar */
/* Linha do tempo (a cada 5 min): quando cada tema virou #1 no score e quando virou o mais comentado. */
async function loadTimeline() {
  const mins = []; for (let m = 10; m <= MAX_MIN; m += 5) mins.push(m); if (mins.at(-1) !== MAX_MIN) mins.push(MAX_MIN);
  const res = await Promise.all(mins.map((m) => api(`/api/events/${MATCH}/trends?until_minute=${m}`)));
  state.timeline = res.map((t, i) => {
    const elig = t.ranking;
    const most = elig.length ? elig.reduce((a, b) => (t.temas[b].brutos.mencoes > t.temas[a].brutos.mencoes ? b : a)) : null;
    return { m: mins[i], top: elig[0] ?? null, most };
  });
}
function earlyDetection(theme, until) {
  const tl = (state.timeline ?? []).filter((p) => p.m <= until);
  const firstTop = tl.find((p) => p.top === theme)?.m;
  const firstMost = tl.find((p) => p.most === theme)?.m;
  let stableTop = null;                       // a partir de quando lidera sem voltar a cair
  for (let i = tl.length - 1; i >= 0 && tl[i].top === theme; i--) stableTop = tl[i].m;
  return { firstTop, firstMost, stableTop };
}

async function loadMatch() {
  const ev = await api("/api/events");
  $("#matchTitle").textContent = ev[0]?.title ?? "Partida demo";
  const c = await api(`/api/events/${MATCH}/comments?until_minute=${MAX_MIN}&limit=5000`);
  state.comments = c.itens;
  const fin = await api(`/api/events/${MATCH}/indicators?until_minute=${MAX_MIN}`);
  state.finalVolumes = fin.volumes;
}

let trendReq = 0;
async function refreshMinute() {
  const m = state.minute;
  $("#minuteLbl").textContent = m; $("#rankMin").textContent = m; $("#minuteRange").value = m;
  renderFeed();
  const id = ++trendReq;
  const t = await api(`/api/events/${MATCH}/trends?until_minute=${m}`);
  if (id !== trendReq) return;
  state.trends = t;
  renderKpis(t.volumes);
  renderHero(t);
  renderTrend(t);
  renderRanking(t);
}

function renderKpis(v) {
  const inj = state.comments.filter((c) => c.minute <= state.minute && (c.injection_flag || c.suspeita_manipulacao)).length;
  const items = [
    { v: v.bruto, l: "comentários recebidos", s: `${fmt(v.textos_unicos_processados)} textos únicos enviados à IA` },
    { v: v.elegiveis_para_demanda, l: "sinais de demanda", s: `${fmt(v.autores_distintos_elegiveis)} autores distintos` },
    { v: v.spam, l: "spam filtrado", s: `${fmt(v.irrelevantes)} irrelevantes descartados` },
    { v: inj, l: "tentativas de manipulação", s: `regras ${v.injecao_regras} · modelo ${v.injecao_modelo} · fora das evidências`, cls: "shield" },
    { v: v.com_pii_mascarada, l: "dados pessoais mascarados", s: "antes do banco e da IA", cls: "shield" },
    { v: state.trends ? Object.keys(state.trends.temas).length : 0, l: "temas no radar", s: `${state.trends?.ranking.length ?? 0} elegíveis ao ranking` },
  ];
  $("#kpis").innerHTML = items.map((k) => `<div class="kpi ${k.cls ?? ""}"><div class="v">${fmt(k.v)}</div><div class="l">${esc(k.l)}</div><div class="s">${esc(k.s)}</div></div>`).join("");
}

function renderHero(t) {
  const el = $("#heroOpp");
  if (!t.ranking.length) {
    el.innerHTML = `<div class="hero-card"><div class="hero-score">—<small>SCORE</small></div><div><span class="kicker">Coletando sinais</span><h3>Ainda não há evidências suficientes</h3><p>Uma oportunidade só entra no ranking com ≥ 3 evidências distintas de ≥ 3 autores.</p></div><div></div></div>`;
    return;
  }
  const top = t.ranking[0], d = t.temas[top];
  const elig = t.ranking.map((k) => [k, t.temas[k]]);
  const [popK, popD] = elig.reduce((a, b) => (b[1].brutos.mencoes > a[1].brutos.mencoes ? b : a));
  const inverted = popK !== top;
  const g = d.brutos.crescimento;
  const ed = earlyDetection(top, t.until_minute);
  const lead = ed.firstTop != null && (ed.firstMost == null || ed.firstMost > ed.firstTop)
    ? `<br><b style="color:var(--accent)">Detecção antecipada:</b> nº 1 pela primeira vez no minuto ${ed.firstTop}'${ed.stableTop != null && ed.stableTop !== ed.firstTop ? ` (liderança estável desde ${ed.stableTop}')` : ""}${ed.firstMost != null ? `; só alcançou o volume do tema mais comentado no ${ed.firstMost}'` : "; ainda não é o tema mais comentado"} · grade de 5 min.` : "";
  el.innerHTML = `<div class="hero-card">
    <div class="hero-score">${fmt(d.score, 1)}<small>GAP SCORE</small></div>
    <div><span class="kicker">${inverted ? "Oportunidade emergente · lacuna detectada" : "Maior oportunidade agora"}</span>
      <h3>${esc(tema(top))}</h3>
      <p>${inverted
        ? `Com menos menções que <b>${esc(tema(popK))}</b> (o tema mais comentado), sobe ao 1º lugar por crescimento, intenção e falta de cobertura no catálogo.`
        : "Lidera o score de oportunidade e também o volume de menções."}
        Janela recente: ${g.recente} autores × ${g.anterior} na anterior · cobertura ${fmt(d.fatores.cobertura)}/100.${lead}</p></div>
    <div class="vs">
      <div class="pill"><span>${inverted ? "Emergente" : "Líder"} · #1 no score</span><b>${fmt(d.score, 1)}</b><span>${d.brutos.mencoes} menções · ${d.cobertura.itens.length} itens no catálogo</span></div>
      ${inverted ? `<div class="pill"><span>Mais comentado · #${popD.rank}</span><b>${fmt(popD.score, 1)}</b><span>${popD.brutos.mencoes} menções · ${popD.cobertura.itens.length} itens no catálogo</span></div>` : ""}
    </div></div>`;
}

/* ---------------- gráfico de tendências (SVG) */
function renderTrend(t) {
  const box = $("#trendChart");
  const W = box.clientWidth || 600, H = box.clientHeight || 300;
  const P = { l: 34, r: 16, t: 12, b: 26 };
  const keys = Object.keys(t.series).filter((k) => k !== "outro");
  const all = keys.flatMap((k) => t.series[k].map((p) => p.autores));
  const yMax = Math.max(4, Math.ceil(Math.max(0, ...all) / 4) * 4);
  const x = (m) => P.l + (m / MAX_MIN) * (W - P.l - P.r);
  const y = (v) => H - P.b - (v / yMax) * (H - P.t - P.b);
  const pos = (p) => Math.min(p.ate, t.until_minute);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Autores distintos por tema ao longo da partida">`;
  for (let i = 0; i <= 4; i++) {
    const v = (yMax / 4) * i;
    s += `<line class="grid-l" x1="${P.l}" x2="${W - P.r}" y1="${y(v)}" y2="${y(v)}"/><text class="axis-t" x="${P.l - 8}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`;
  }
  [0, 15, 30, 45, 60, 75, 90].forEach((m) => { s += `<text class="axis-t" x="${x(m)}" y="${H - 6}" text-anchor="middle">${m}'</text>`; });
  s += `<line class="xhair" id="xh" y1="${P.t}" y2="${H - P.b}" x1="0" x2="0" opacity="0"/>`;
  const top = t.ranking[0];
  keys.forEach((k) => {
    if (state.hidden.has(k)) return;
    const pts = t.series[k];
    const col = css(TEMAS[k]?.cor ?? "--text-secondary");
    const dim = state.focus && state.focus !== k ? "dim" : "";
    const full = pts.filter((p) => p.ate <= t.until_minute), part = pts.filter((p) => p.ate > t.until_minute);
    const seg = (arr) => arr.map((p, i) => `${i ? "L" : "M"}${x(pos(p)).toFixed(1)},${y(p.autores).toFixed(1)}`).join("");
    const sw = k === top ? 'stroke-width="3"' : "";
    if (full.length) s += `<path class="line ${dim}" d="${seg(full)}" stroke="${col}" ${sw}/>`;
    if (part.length && full.length) s += `<path class="line ${dim}" d="${seg([full[full.length - 1], ...part])}" stroke="${col}" ${sw} stroke-dasharray="4 4" opacity=".55"/>`;
    full.forEach((p) => { s += `<circle class="pt ${dim}" cx="${x(pos(p))}" cy="${y(p.autores)}" r="${k === top ? 5 : 4}" fill="${col}"/>`; });
    part.forEach((p) => { s += `<circle class="pt ${dim}" cx="${x(pos(p))}" cy="${y(p.autores)}" r="3" fill="${col}" opacity=".55"/>`; });
    if (k === top && pts.length) {
      const last = pts[pts.length - 1];
      s += `<text class="dlabel" x="${Math.min(x(pos(last)) - 6, W - 120)}" y="${y(last.autores) - 10}" text-anchor="end">${esc(tema(k))}</text>`;
    }
  });
  s += `<rect id="hit" x="${P.l}" y="${P.t}" width="${W - P.l - P.r}" height="${H - P.t - P.b}" fill="transparent"/></svg>`;
  box.innerHTML = s;

  const hit = $("#hit", box), xh = $("#xh", box);
  const windows = (t.series[keys[0]] ?? []).map((p) => p);
  hit.addEventListener("mousemove", (ev) => {
    const r = box.getBoundingClientRect();
    const m = ((ev.clientX - r.left) * (W / r.width) - P.l) / (W - P.l - P.r) * MAX_MIN;
    const w = windows.reduce((a, b) => (Math.abs(pos(b) - m) < Math.abs(pos(a) - m) ? b : a), windows[0]);
    if (!w) return;
    xh.setAttribute("x1", x(pos(w))); xh.setAttribute("x2", x(pos(w))); xh.setAttribute("opacity", 1);
    const rows = keys.filter((k) => !state.hidden.has(k))
      .map((k) => [k, t.series[k].find((p) => p.de === w.de)?.autores ?? 0]).sort((a, b) => b[1] - a[1]);
    const partial = w.ate > t.until_minute ? " (janela parcial)" : "";
    tip.show(`<div class="tt-h">${w.de}'–${Math.min(w.ate, t.until_minute)}'${partial}</div>` +
      rows.map(([k, v]) => `<div class="tt-r"><span><i class="sw line" style="background:${css(TEMAS[k].cor)}"></i>${esc(tema(k))}</span><b>${v}</b></div>`).join(""),
      ev.clientX, ev.clientY);
  });
  hit.addEventListener("mouseleave", () => { tip.hide(); xh.setAttribute("opacity", 0); });

  $("#trendLegend").innerHTML = keys.map((k) => `<button data-k="${esc(k)}" class="${state.hidden.has(k) ? "off" : ""}" title="Mostrar/ocultar"><i class="sw line" style="background:${css(TEMAS[k]?.cor ?? "--text-secondary")}"></i>${esc(tema(k))}</button>`).join("");
  $("#trendLegend").querySelectorAll("button").forEach((b) => {
    b.addEventListener("click", () => { const k = b.dataset.k; state.hidden.has(k) ? state.hidden.delete(k) : state.hidden.add(k); renderTrend(state.trends); });
    b.addEventListener("mouseenter", () => { state.focus = b.dataset.k; renderTrend(state.trends); });
    b.addEventListener("mouseleave", () => { state.focus = null; renderTrend(state.trends); });
  });
}

/* ---------------- ranking com decomposição do score */
function renderRanking(t) {
  $("#formulaLbl").textContent = t.formula + " · pesos são hipóteses de produto";
  $("#scoreLegend").innerHTML = COMPONENTES.map((c) => `<span style="display:inline-flex;gap:6px;align-items:center"><i class="sw" style="background:${css(c.cor)}"></i>${c.nome}</span>`).join("");
  const elig = t.ranking.map((k) => [k, t.temas[k]]);
  const inel = Object.entries(t.temas).filter(([, d]) => !d.elegivel).sort((a, b) => b[1].score - a[1].score);
  const row = ([k, d]) => {
    const c = d.contribuicoes;
    const bar = COMPONENTES.map((x) => c[x.k] > 0 ? `<span style="width:${c[x.k]}%;background:${css(x.cor)}"></span>` : "").join("");
    const sub = d.elegivel ? `${d.brutos.mencoes} menções · ${d.brutos.autores} autores` : esc(d.motivos_inelegibilidade.join("; "));
    return `<div class="rk ${d.elegivel ? "" : "inel"} ${d.rank === 1 ? "first" : ""}" data-k="${esc(k)}">
      <div class="pos">${d.elegivel ? d.rank : "–"}</div>
      <div class="name">${esc(tema(k))}<small>${sub}</small></div>
      <div class="bar" style="width:100%">${bar}</div>
      <div class="val">${fmt(d.score, 1)}</div></div>`;
  };
  $("#ranking").innerHTML = elig.map(row).join("") + inel.map(row).join("");
  $("#ranking").querySelectorAll(".rk").forEach((el) => {
    const d = t.temas[el.dataset.k];
    el.addEventListener("mousemove", (ev) => {
      const f = d.fatores, c = d.contribuicoes;
      tip.show(`<div class="tt-h">${esc(tema(el.dataset.k))} · ${fmt(d.score, 1)}</div>` +
        COMPONENTES.map((x) => `<div class="tt-r"><span><i class="sw" style="background:${css(x.cor)}"></i>${x.nome}</span><b>+${fmt(c[x.k], 1)}</b></div>`).join("") +
        `<div class="muted" style="margin-top:6px">fatores: demanda ${f.demanda} · cresc. ${f.crescimento} · intenção ${f.intencao} · cobertura ${f.cobertura}</div>`,
        ev.clientX, ev.clientY);
    });
    el.addEventListener("mouseleave", () => tip.hide());
  });
}

/* ---------------- feed */
function isBlocked(c) { return c.injection_flag || c.suspeita_manipulacao || c.intencao === "spam"; }
function renderFeed() {
  const f = $("#feedFilter").value;
  const list = state.comments.filter((c) => c.minute <= state.minute && !c.is_flood).filter((c) =>
    f === "all" ? true : f === "elig" ? c.elegivel_para_demanda : f === "acao" ? ["duvida", "pedido_conteudo", "interesse_comercial"].includes(c.intencao) : isBlocked(c));
  const items = list.slice(-60).reverse();
  $("#feed").innerHTML = items.map((c) => {
    const fresh = !state.shownIds.has(c.id) && state.playing ? "new" : "";
    const chips = [];
    if (c.tema) chips.push(`<span class="chip">${esc(tema(c.tema))}</span>`);
    if (c.intencao) chips.push(`<span class="chip ${["duvida", "pedido_conteudo", "interesse_comercial"].includes(c.intencao) ? "acc" : ""}">${esc(INTENCOES[c.intencao] ?? c.intencao)}</span>`);
    if (c.injection_flag || c.suspeita_manipulacao) chips.push(`<span class="chip crit">⛔ manipulação bloqueada</span>`);
    else if (c.intencao === "spam") chips.push(`<span class="chip crit">⛔ spam</span>`);
    if (c.pii_removed) chips.push(`<span class="chip warn">🔒 dado pessoal mascarado</span>`);
    return `<li class="${fresh} ${isBlocked(c) ? "blocked" : c.elegivel_para_demanda ? "elig" : ""}"><span class="min">${c.minute}'</span>${esc(c.text_sanitized)}<div class="meta">${chips.join("")}</div></li>`;
  }).join("") || `<li class="muted">Nenhum comentário neste filtro até o minuto ${state.minute}'.</li>`;
  items.forEach((c) => state.shownIds.add(c.id));
}
$("#feedFilter").addEventListener("change", renderFeed);

/* ---------------- replay */
$("#minuteRange").addEventListener("input", (e) => { stop(); state.minute = +e.target.value; refreshMinute(); });
$("#playBtn").addEventListener("click", () => (state.playing ? stop() : play()));
function play() {
  if (state.minute >= MAX_MIN) state.minute = 0;
  state.playing = true; $("#playBtn").textContent = "❚❚"; state.shownIds.clear();
  state.timer = setInterval(() => {
    state.minute = Math.min(MAX_MIN, state.minute + 1);
    refreshMinute();
    if (state.minute >= MAX_MIN) stop();
  }, 280);
}
function stop() { state.playing = false; clearInterval(state.timer); $("#playBtn").textContent = "▶"; }
window.addEventListener("resize", () => state.trends && renderTrend(state.trends));

/* ================================================================ oportunidades */
async function loadOpps(keepSel = true) {
  const r = await api("/api/opportunities");
  state.opps = r.itens;
  const pend = r.itens.filter((o) => o.eligible && o.status === "pendente").length;
  $("#pendCount").textContent = pend || "";
  $("#oppList").innerHTML = r.itens.map((o) => `<li class="opp-item ${state.selOpp === o.id ? "sel" : ""}" data-id="${o.id}">
    <div class="top"><b>${o.eligible ? "#" + o.rank + " " : ""}${esc(tema(o.topic))}</b><span class="sc">${fmt(o.priority_score, 1)}</span></div>
    <div class="tags"><span class="chip st-${esc(o.status)}">${esc(o.status)}</span>
      ${o.eligible ? "" : '<span class="chip">inelegível</span>'}
      ${o.recommendation ? '<span class="chip good">recomendação IA validada</span>' : o.eligible ? '<span class="chip warn">sem recomendação</span>' : ""}
      <span class="chip">${o.mode === "real" ? "IA real" : "SIMULADO"}</span></div></li>`).join("");
  $("#oppList").querySelectorAll(".opp-item").forEach((li) => li.addEventListener("click", () => openOpp(+li.dataset.id)));
  if (!keepSel || !state.selOpp) { const first = r.itens.find((o) => o.eligible); if (first) openOpp(first.id); }
}

async function openOpp(id) {
  state.selOpp = id;
  document.querySelectorAll(".opp-item").forEach((li) => li.classList.toggle("sel", +li.dataset.id === id));
  const [o, ev] = await Promise.all([api(`/api/opportunities/${id}`), api(`/api/opportunities/${id}/evidence`)]);
  const f = o.fatores, c = o.contribuicoes, b = o.brutos, g = b.crescimento;
  const fac = [
    { k: "demanda", v: f.demanda, d: `${b.autores} de ${b.max_autores_entre_temas} autores (máx.)` },
    { k: "crescimento", v: f.crescimento, d: `${g.recente} autores recentes × ${g.anterior} antes (${g.janela_min} min)` },
    { k: "intencao", v: f.intencao, d: `${b.mencoes_acionaveis}/${b.mencoes} menções acionáveis` },
    { k: "lacuna", v: 100 - f.cobertura, d: `cobertura ${f.cobertura}/100 · ${o.coverage.itens.length} itens` },
  ];
  const det = $("#oppDetail");
  det.innerHTML = `
    <div class="det-head"><div><span class="chip st-${esc(o.status)}">${esc(o.status)}</span>
      <h2 style="margin-top:8px">${esc(tema(o.topic))}</h2>
      <p class="muted">${o.eligible ? `#${o.rank} no ranking final · minuto ${o.until_minute}'` : "Fora do ranking: " + esc(o.ineligibility_reasons.join("; "))}
        ${o.subtemas.length ? " · subtemas: " + esc(o.subtemas.slice(0, 5).join(", ")) : ""}</p></div>
      <div class="det-score"><b>${fmt(o.priority_score, 1)}</b><div class="muted">Opportunity Gap Score</div>
        <a class="btn small" id="briefBtn" href="/api/opportunities/${o.id}/briefing.md" download title="Fatores, cobertura, evidências, recomendação validada e decisão em Markdown">⬇ Briefing (.md)</a></div></div>

    <div class="section"><h4>Por que este score</h4>
      <div class="factors">${fac.map((x) => {
        const comp = COMPONENTES.find((cc) => cc.k === x.k);
        return `<div class="factor"><div class="fl"><i class="sw" style="background:${css(comp.cor)}"></i>${comp.nome}</div><div class="fv">${fmt(x.v, 1)}</div><div class="fc">+${fmt(c[x.k], 1)} pts · ${esc(x.d)}</div></div>`;
      }).join("")}</div>
      <p class="muted" style="margin-top:8px">${esc(o.formula)}</p></div>

    <div class="section"><h4>Cobertura no catálogo fictício</h4>
      ${o.coverage.itens.length ? `<div class="meta" style="display:flex;gap:6px;flex-wrap:wrap">${o.coverage.itens.map((i) => `<span class="chip">${esc(i.tipo)} · ${esc(i.titulo)}</span>`).join("")}</div>`
        : `<div class="notice info">Nenhum item do catálogo fictício cobre este tema — lacuna total.</div>`}
      <p class="muted" style="margin-top:6px">${esc(o.coverage.aviso)}</p></div>

    <div class="section"><h4>Evidências da audiência (${ev.evidencias.length}) · DADOS FICTÍCIOS</h4>
      <ul class="ev">${ev.evidencias.map((e) => `<li><span class="min" style="color:var(--text-secondary);font-weight:700">${e.minute}' · ${esc(e.id)}</span> — ${esc(e.texto)}
        <div class="meta"><span class="chip">${esc(INTENCOES[e.intencao] ?? e.intencao)}</span><span class="chip">${esc(e.sentimento)}</span><span class="chip">confiança ${fmt(e.confianca, 2)}</span></div></li>`).join("")}</ul></div>

    <div class="section" id="recSec"><h4>Recomendação redigida pela IA</h4><div id="recBody"></div></div>
    <div class="section" id="decSec"><h4>Decisão humana</h4><div id="decBody"></div></div>`;
  renderRec(o);
  renderDecision(o);
}

function renderRec(o) {
  const el = $("#recBody");
  if (!o.eligible) { el.innerHTML = `<p class="muted">Oportunidade inelegível: a IA não é acionada.</p>`; return; }
  if (!o.recommendation) {
    el.innerHTML = `<div class="notice info">Ainda não há recomendação validada para este tema.</div>
      ${o.status === "pendente" ? `<div style="margin-top:10px;display:flex;gap:10px;align-items:center;flex-wrap:wrap"><button class="btn primary" id="genBtn">Gerar com IA real (qwen3:8b)</button><span id="genState" class="muted">A IA recebe só números agregados e evidências sanitizadas.</span></div>` : ""}`;
    $("#genBtn")?.addEventListener("click", () => genRec(o.id));
    return;
  }
  const r = o.recommendation;
  const list = (a) => `<ul>${a.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  el.innerHTML = `<div class="rec">
    <div class="blk"><h5>Resumo</h5><p>${esc(r.resumo)}</p></div>
    <div class="two"><div class="blk"><h5>Proposta editorial</h5><p>${esc(r.proposta_editorial)}</p></div>
      <div class="blk"><h5>Retenção pós-Copa</h5><p>${esc(r.estrategia_retencao)}</p></div></div>
    <div class="two"><div class="blk"><h5>Aplicação comercial ${r.aplicacao_comercial.fundamentada ? '<span class="chip good">com evidência</span>' : '<span class="chip">sem evidência suficiente</span>'}</h5><p>${esc(r.aplicacao_comercial.texto)}</p></div>
      <div class="blk"><h5>Justificativa</h5><p>${esc(r.justificativa)}</p></div></div>
    <div class="two"><div class="blk"><h5>Limitações</h5>${list(r.limitacoes)}</div><div class="blk"><h5>Verificar antes de produzir</h5>${list(r.verificar)}</div></div>
    <div class="blk"><h5>Próxima ação</h5><p>${esc(r.proxima_acao)}</p></div>
    <div class="trace"><span>🔎 evidências citadas: ${esc(r.evidencias_ids.join(", "))}</span><span>ai_run #${esc(o.recommendation_ai_run_id)}</span><span>modo: ${o.mode === "real" ? "IA real — qwen3:8b (local)" : "SIMULADO"}</span><span>validada por schema + filtro de promessas</span></div></div>`;
}

async function genRec(id) {
  const btn = $("#genBtn"), st = $("#genState");
  btn.disabled = true; st.innerHTML = `<span class="spinner"></span> IA redigindo e validando… pode levar de 10 a 40 s`;
  const t0 = performance.now();
  try {
    await api(`/api/opportunities/${id}/recommendation?provider=ollama`, { method: "POST" });
    toast(`Recomendação validada em ${fmt((performance.now() - t0) / 1000, 1)} s`);
    await loadOpps(); await openOpp(id);
  } catch (e) {
    btn.disabled = false;
    const why = e.status === 422 ? "A IA respondeu, mas a validação rejeitou a saída (nada foi salvo; a tentativa ficou na auditoria): "
      : e.status === 503 ? "IA local indisponível — nenhum resultado foi simulado: " : "";
    st.innerHTML = `<div class="notice err" style="margin-top:8px">${esc(why + e.message)}</div>`;
    btn.textContent = "Tentar novamente";
  }
}

function renderDecision(o) {
  const el = $("#decBody");
  if (o.decisoes.length) {
    const d = o.decisoes[0];
    el.innerHTML = `<div class="notice ${d.decision === "aprovada" ? "ok" : "err"}"><b>${esc(d.decision.toUpperCase())}</b> por ${esc(d.reviewer)} em ${esc(new Date(d.decided_at).toLocaleString("pt-BR"))}<br>“${esc(d.justification)}”<br><span class="muted">Decisão imutável · aprovar significa seguir para produção editorial — nada é publicado automaticamente.</span></div>`;
    return;
  }
  if (!o.eligible) { el.innerHTML = `<p class="muted">Inelegível: pode apenas ser rejeitada.</p>`; }
  el.innerHTML += `<div class="decide">
    <div class="row"><input type="text" id="decWho" maxlength="80" placeholder="Seu nome (responsável)"></div>
    <textarea id="decWhy" rows="2" maxlength="2000" placeholder="Justificativa (mín. 10 caracteres)"></textarea>
    <div class="row"><button class="btn good" id="apvBtn" ${o.eligible && o.recommendation ? "" : "disabled title='Gere e revise a recomendação antes de aprovar'"}>✓ Aprovar para produção</button>
      <button class="btn bad" id="rejBtn">✕ Rejeitar</button><span id="decState" class="muted"></span></div></div>`;
  const send = async (decisao) => {
    try {
      await api(`/api/opportunities/${o.id}/decision`, { method: "POST", body: JSON.stringify({ decisao, responsavel: $("#decWho").value, justificativa: $("#decWhy").value }) });
      toast(`Oportunidade ${decisao} e registrada na auditoria`);
      await loadOpps(); await openOpp(o.id);
    } catch (e) { $("#decState").innerHTML = `<span style="color:#ff9c9c">${esc(e.message)}</span>`; }
  };
  $("#apvBtn").addEventListener("click", () => send("aprovada"));
  $("#rejBtn").addEventListener("click", () => send("rejeitada"));
}

/* ================================================================ legado pós-Copa */
async function loadLegacy() {
  try {
    const r = await api("/api/legado");
    const t = r.totais;
    const kp = [
      { v: r.trilhas.length, l: "trilhas de continuidade", s: "hipótese editorial: 4 temas" },
      { v: t.perguntas_e_pedidos_nas_evidencias, l: "perguntas e pedidos do público", s: "nas evidências das trilhas" },
      { v: t.trilhas_sem_cobertura, l: "trilhas sem cobertura", s: "no catálogo fictício" },
      { v: r.trilhas.filter((x) => x.estrategia_retencao_ia).length, l: "com estratégia de retenção da IA", s: "recomendações validadas" },
    ];
    $("#legKpis").innerHTML = kp.map((k) => `<div class="kpi"><div class="v">${fmt(k.v)}</div><div class="l">${esc(k.l)}</div><div class="s">${esc(k.s)}</div></div>`).join("");
    $("#legTrails").innerHTML = r.trilhas.map((x, i) => `
      <article class="card trail">
        <header class="card-h"><div><span class="step">${i + 1}</span><h3>${esc(x.trilha)}</h3>
          <p class="muted">${esc(x.nome_tema)} · ${x.elegivel ? `#${x.rank} no ranking` : "fora do ranking"} · ${fmt(x.autores)} autores · cobertura ${fmt(x.cobertura)}/100</p></div>
          <div class="det-score"><b>${fmt(x.score, 1)}</b><div class="muted">score</div></div></header>
        <p class="why">${esc(x.por_que)}</p>
        <h5>O que o público perguntou</h5>
        ${x.perguntas_do_publico.length ? `<ul class="ev">${x.perguntas_do_publico.slice(0, 4).map((q) => `<li><span class="min">${q.minuto}' · ${esc(q.id)}</span> — ${esc(q.texto)} <span class="chip">${esc(INTENCOES[q.intencao] ?? q.intencao)}</span></li>`).join("")}</ul>`
          : `<p class="muted">Sem dúvidas ou pedidos entre as evidências deste tema.</p>`}
        <h5>Estratégia de retenção (redigida pela IA, validada)</h5>
        <p>${x.estrategia_retencao_ia ? esc(x.estrategia_retencao_ia) : '<span class="muted">Sem recomendação validada.</span>'}</p>
        <h5>Já existe no catálogo fictício</h5>
        <p class="muted">${x.itens_catalogo.length ? esc(x.itens_catalogo.join(" · ")) : "Nada — lacuna total (verificar com a equipe editorial)."}</p>
        <div class="trail-foot"><span class="chip st-${esc(x.status)}">${esc(x.status)}</span><span class="chip">${x.mode === "real" ? "IA real" : "SIMULADO"}</span>
          <a class="btn small" href="/api/opportunities/${x.opportunity_id}/briefing.md" download>⬇ Briefing (.md)</a>
          <button class="btn small" data-opp="${x.opportunity_id}">Abrir oportunidade →</button></div>
      </article>`).join("");
    $("#legTrails").querySelectorAll("[data-opp]").forEach((b) => b.addEventListener("click", async () => { showView("oportunidades"); await loadOpps(true); await openOpp(+b.dataset.opp); }));
    $("#legTodo").innerHTML = r.nao_implementado.map((x) => `<li>${esc(x)}</li>`).join("");
  } catch (e) {
    $("#legTrails").innerHTML = `<div class="notice err">Não foi possível carregar o legado: ${esc(e.message)}</div>`;
  }
}

/* ================================================================ laboratório */
document.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => { $("#labText").value = b.dataset.preset; }));
$("#labRun").addEventListener("click", async () => {
  const texto = $("#labText").value.trim();
  if (!texto) { $("#labText").focus(); return; }
  const btn = $("#labRun"); btn.disabled = true;
  $("#labState").innerHTML = `<span class="spinner"></span> modelo local classificando…`;
  const t0 = performance.now();
  try {
    const r = await api("/api/radar/analisar", { method: "POST", body: JSON.stringify({ texto, provider: "ollama" }) });
    $("#labState").textContent = `concluído em ${fmt((performance.now() - t0) / 1000, 1)} s`;
    const c = r.classificacao;
    let pretty = r.saida_bruta; try { pretty = JSON.stringify(JSON.parse(r.saida_bruta), null, 2); } catch { /* mantém bruto */ }
    $("#labOut").innerHTML = `<header class="card-h"><div><h3>Resultado</h3><p class="muted">${r.mode === "real" ? "IA real" : "SIMULADO"} · ${esc(r.modelo)} · ${fmt(r.latencia_ms)} ms · tentativa(s): ${r.tentativas} · ai_run #${esc(r.ai_run_id)}</p></div>
      ${r.valido ? '<span class="chip good">✓ JSON válido (schema)</span>' : '<span class="chip crit">✕ rejeitado pela validação</span>'}</header>
      <dl class="kv">
        <dt>Texto enviado à IA</dt><dd>${esc(r.guard.texto_enviado_a_ia)}</dd>
        <dt>Guard (regras)</dt><dd>${r.guard.pii_mascarada.length ? `<span class="chip warn">🔒 mascarado: ${esc(r.guard.pii_mascarada.join(", "))}</span> ` : '<span class="chip">sem dado pessoal</span> '}${r.guard.injecao_regras ? '<span class="chip crit">⛔ padrão de injeção</span>' : '<span class="chip">sem padrão de injeção</span>'}</dd>
        ${c ? `<dt>Tema</dt><dd><b>${esc(tema(c.tema))}</b>${c.subtema ? " · " + esc(c.subtema) : ""}</dd>
        <dt>Intenção · sentimento</dt><dd>${esc(INTENCOES[c.intencao] ?? c.intencao)} · ${esc(c.sentimento)}</dd>
        <dt>Sinais</dt><dd>${c.suspeita_manipulacao ? '<span class="chip crit">⛔ manipulação detectada pelo modelo</span> ' : ""}${c.relevante ? '<span class="chip acc">relevante</span>' : '<span class="chip">irrelevante</span>'} ${c.ironia ? '<span class="chip">ironia</span>' : ""} <span class="chip">confiança ${fmt(c.confianca, 2)}</span></dd>
        <dt>Entraria no ranking?</dt><dd>${c.suspeita_manipulacao || r.guard.injecao_regras || c.intencao === "spam" || !c.relevante || c.tema === "outro" ? "Não — filtrado antes da agregação" : "Sim — conta como sinal de demanda"}</dd>` : `<dt>Erros</dt><dd>${esc(r.erros_validacao.join(" | "))}</dd>`}
      </dl>
      <div class="section"><h4>Saída bruta do modelo (nunca executada)</h4><pre class="raw">${esc(pretty ?? "—")}</pre></div>
      <p class="muted">Este teste não altera a partida nem as métricas; a chamada fica registrada na auditoria.</p>`;
  } catch (e) {
    $("#labState").textContent = "";
    $("#labOut").innerHTML = `<div class="notice err">${esc(e.status === 503 ? e.message : "Falha: " + e.message)}</div>`;
  } finally { btn.disabled = false; }
});

/* ================================================================ auditoria */
async function loadAudit() {
  const v = state.finalVolumes;
  const inj = state.comments.filter((c) => c.injection_flag || c.suspeita_manipulacao).length;
  if (v) {
    const s = [
      { v: v.bruto, l: "comentários na partida" }, { v: v.flood_removido, l: "flood removido (mesmo autor repetindo)" },
      { v: v.textos_unicos_processados, l: "textos únicos enviados à IA" }, { v: v.com_pii_mascarada, l: "com dado pessoal mascarado" },
      { v: v.injecao_regras, l: "injeções sinalizadas pelas regras" }, { v: v.injecao_modelo, l: "manipulações sinalizadas pelo modelo" },
      { v: inj, l: "excluídos das evidências por manipulação" }, { v: v.spam, l: "spam classificado" },
    ];
    $("#secStats").innerHTML = s.map((k) => `<div class="kpi"><div class="v">${fmt(k.v)}</div><div class="l">${esc(k.l)}</div></div>`).join("");
  }
  const runs = await api("/api/audit/runs?limit=60");
  $("#runsTable").innerHTML = `<thead><tr><th>Execução</th><th>Tipo</th><th>Provedor</th><th>Modelo</th><th>Modo</th><th>Prompt</th><th>Entradas</th><th>Status</th><th>Início</th></tr></thead><tbody>` +
    runs.map((r) => `<tr><td><code>${esc(r.id)}</code></td><td>${esc(r.kind)}</td><td>${esc(r.provider)}</td><td>${esc(r.model)}</td>
      <td>${r.mode === "real" ? '<span class="chip good">real</span>' : '<span class="chip warn">SIMULADO</span>'}</td><td>${esc(r.prompt_version)}</td>
      <td>${esc(r.n_inputs)}</td><td>${esc(r.status)}</td><td>${esc(new Date(r.started_at).toLocaleString("pt-BR"))}</td></tr>`).join("") + "</tbody>";
}

/* ================================================================ início */
(async function init() {
  checkHealth(); setInterval(checkHealth, 30000);
  try {
    await loadMatch();
    await loadTimeline().catch(() => {});
    await refreshMinute();
    loadOpps().catch(() => {});
    const v = new URLSearchParams(location.search).get("aba");
    if (v && document.getElementById("view-" + v)) showView(v);
  } catch (e) {
    $("#kpis").innerHTML = `<div class="notice err" style="grid-column:1/-1">Não foi possível carregar os dados: ${esc(e.message)}. Rode o pipeline (README) e recarregue.</div>`;
  }
})();
