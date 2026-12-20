"use strict";
const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const pad = (n) => String(n).padStart(2, "0");
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parse = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parse(s); d.setDate(d.getDate() + n); return ymd(d); };
const monday = (s) => { const d = parse(s); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return ymd(d); };
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;   // quem pediu menos movimento no sistema

const S = { today: ymd(new Date()), sel: null, config: {}, token: (() => { try { return localStorage.getItem("agenda_token") || ""; } catch { return ""; } })(), editing: null, lastDay: null };

/* cache: mostra na hora o que já se sabe e atualiza por baixo */
const cache = { day: {}, week: {} };
try { Object.assign(cache.day, JSON.parse(localStorage.getItem("agenda_days") || "{}")); } catch {}
S.pending = 0;
function persistCache() {
  try {
    const keys = Object.keys(cache.day).sort().slice(-14);
    localStorage.setItem("agenda_days", JSON.stringify(Object.fromEntries(keys.map((k) => [k, cache.day[k]]))));
  } catch {}
}

async function login(t) {
  try {
    const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: t }) });
    if (!r.ok) return false;
    S.token = t; try { localStorage.setItem("agenda_token", t); } catch {}
    return true;
  } catch { return false; }
}

async function api(path, opts = {}, retry = true) {
  const headers = { "Content-Type": "application/json", ...(S.token ? { "X-App-Token": S.token } : {}) };
  const r = await fetch(path, { ...opts, headers });
  if (r.status === 401 && retry) {
    const t = prompt("Este app é privado. Digite a senha de acesso:");
    if (t) {
      const ok = await login(t);
      if (ok) return api(path, opts, false);
      toast("Senha incorreta.");
    }
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(data.detail?.message || data.detail || "erro"); e.status = r.status; e.data = data; throw e; }
  return data;
}

function toast(msg, actionLabel, action) {
  const t = $("#toast"); t.replaceChildren(el("span", null, msg));
  if (actionLabel) { const b = el("button", null, actionLabel); b.onclick = () => { t.hidden = true; action(); }; t.append(b); }
  t.hidden = false; t.classList.remove("in"); void t.offsetWidth; t.classList.add("in"); clearTimeout(toast.h); toast.h = setTimeout(() => (t.hidden = true), 4500);
}

/* ---------- folhas (chat e formulário): abrem de baixo e fecham animando; tocar de novo no meio obedece na hora ---------- */
function showSheet(w) { clearTimeout(w._t); w.classList.remove("closing"); w.hidden = false; }
function hideSheet(w) {
  if (w.hidden || w.classList.contains("closing")) return;
  if (reduce) { w.hidden = true; return; }
  w.classList.add("closing");
  w._t = setTimeout(() => { w.hidden = true; w.classList.remove("closing"); }, 180);
}

/* ---------- tela do dia ---------- */
async function load() {
  const sel = S.sel, ws = monday(sel);
  clearTimeout(S.skel);
  if (cache.day[sel]) { S.lastDay = cache.day[sel]; drawDay(cache.day[sel]); }   // instantâneo
  else S.skel = setTimeout(() => { if (S.sel === sel && !cache.day[sel]) drawSkeleton(); }, 150);   // esqueleto só se demorar (>150ms)
  if (cache.week[ws]) drawWeek(cache.week[ws]);
  const [day, week] = await Promise.all([api(`/api/days/${sel}`), api(`/api/week?start=${ws}`)]);
  cache.day[sel] = day; cache.week[ws] = week.days; persistCache();
  if (S.sel !== sel || S.pending) return;     // mudou de dia ou há toque em andamento: não atropela
  S.lastDay = day; drawWeek(week.days); drawDay(day);
}

/* desenha na hora o resultado devolvido por uma escrita (1 ida ao servidor em vez de 2) */
function applyView(view) {
  cache.day[view.day] = view; S.sel = view.day; S.lastDay = view; persistCache();
  const wk = cache.week[monday(view.day)]; if (wk) drawWeek(wk);
  drawDay(view);
  load().catch(() => {});                      // atualiza os pontinhos da semana por baixo
}

function drawWeek(days) {
  const box = $("#week"); box.replaceChildren();
  $("#month").textContent = cap(parse(S.sel).toLocaleDateString("pt-BR", { month: "long", year: "numeric" }).replace(" de ", " "));
  for (const d of days) {
    const b = el("button", "day" + (d.day === S.sel ? " sel" : "") + (d.day === S.today ? " today" : "") + (d.count ? " has" : ""));
    b.append(el("small", null, d.weekday), el("b", null, d.number), el("i"));
    b.onclick = () => select(d.day);
    box.append(b);
  }
  placeDayInd(box);
}

/* indicador do dia: desliza até o dia escolhido (a frente sai primeiro e o resto acompanha) */
function placeDayInd(box) {
  const sel = box.querySelector(".day.sel"); if (!sel) return;
  const ind = el("span", "dayind"); ind.setAttribute("aria-hidden", "true"); box.prepend(ind);
  const x = sel.offsetLeft, w = sel.offsetWidth, from = S.ind;
  ind.style.top = sel.offsetTop + "px"; ind.style.height = sel.offsetHeight + "px";
  ind.style.width = w + "px"; ind.style.transform = `translateX(${x}px)`;
  S.ind = { x, w };
  if (reduce || !from || !ind.animate || (from.x === x && from.w === w)) return;
  const lo = Math.min(from.x, x), span = Math.max(from.x + from.w, x + w) - lo;
  ind.animate([
    { transform: `translateX(${from.x}px)`, width: from.w + "px" },
    { offset: 0.45, transform: `translateX(${lo}px)`, width: span + "px" },
    { transform: `translateX(${x}px)`, width: w + "px" },
  ], { duration: 260, easing: "cubic-bezier(.3,.7,.3,1)" });
}

function fmtRange(e) { return e.start ? e.start + (e.end ? ` – ${e.end}` : "") : "Sem horário"; }

function drawDay(day) {
  const d = parse(S.sel);
  const label = cap(d.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" }));
  $("#dayTitle").textContent = (S.sel === S.today ? "Hoje, " : "") + (S.sel === S.today ? label.toLowerCase() : label);
  clearTimeout(S.skel);
  const box = $("#periods"); box.replaceChildren();
  for (const p of day.periods) {
    const sec = el("section", "period");
    const h = el("h2"); h.append(el("span", null, p.emoji), document.createTextNode(p.label)); sec.append(h);
    if (!p.events.length) sec.append(el("div", "empty", "Livre ✨"));
    for (const e of p.events) sec.append(card(e));
    box.append(sec);
  }
  // cascata curta (30ms por item) só quando troca de dia; atualizações por baixo não animam de novo
  if (!reduce && S.drawn !== S.sel) {
    box.style.setProperty("--dx", S.dir ? S.dir * 18 + "px" : "0px");
    box.querySelectorAll(".period h2, .period .empty, .card").forEach((n, i) => { n.style.setProperty("--n", Math.min(i, 8)); n.classList.add("enter"); });
  }
  S.drawn = S.sel;
}

function drawSkeleton() {
  const box = $("#periods"); box.replaceChildren();
  for (let i = 0; i < 2; i++) {
    const sec = el("section", "period"); sec.append(el("div", "skel h"));
    for (let j = 0; j < (i ? 1 : 2); j++) sec.append(el("div", "skel c"));
    box.append(sec);
  }
}

function card(e) {
  const c = el("div", `card c${e.id % 5}${e.done ? " done" : ""}`);
  const info = el("div", "info");
  const t = el("div", "title"); t.append(el("span", "t", e.title));
  const routine = e.kind === "routine";
  if (routine) t.append(el("span", "src", e.every_day ? "↻ todo dia" : "↻ rotina"));
  if (e.source === "agente") t.append(el("span", "src", "✦ agente"));
  if (e.source === "email") t.append(el("span", "src", "✉ e-mail"));
  if (e.source === "telegram") t.append(el("span", "src", "✈ telegram"));
  info.append(t, el("div", "when", e.start ? fmtRange(e) : routine ? "Sem horário" : fmtRange(e)));
  const ed = el("button", "edit", "✎"); ed.type = "button"; ed.setAttribute("aria-label", "Editar");
  ed.onclick = () => openForm(e);
  const ck = el("button", "check", "✓"); ck.type = "button"; ck.setAttribute("aria-label", "Concluir");
  ck.onclick = () => toggleItem(e, c);
  c.append(el("div", "bubble", e.emoji), info, ed, ck);
  return c;
}

/* marca/desmarca NA HORA; o servidor é avisado por baixo e, se falhar, volta atrás */
function toggleItem(e, node) {
  const day = S.sel, want = !e.done;
  e.done = want; node.classList.toggle("done", want);
  if (want && !reduce) { const ck = node.querySelector(".check"); ck.classList.remove("pop"); void ck.offsetWidth; ck.classList.add("pop"); }
  if (want && S.lastDay && day === S.sel) {            // fecho marcante: tudo do dia feito
    const all = S.lastDay.periods.flatMap((p) => p.events);
    if (all.length && all.every((x) => x.done)) toast("Dia completo ✨");
  }
  S.pending++;
  const url = e.kind === "routine" ? `/api/routines/${e.rid}/toggle?day=${day}&done=${want}` : `/api/events/${e.id}/toggle?done=${want}`;
  api(url, { method: "POST" }).then(() => persistCache()).catch(() => {
    e.done = !want; node.classList.toggle("done", !want); toast("Não consegui salvar. Tente de novo.");
  }).finally(() => { S.pending--; });
}

function select(day) { S.dir = S.sel && day !== S.sel ? (day > S.sel ? 1 : -1) : 0; S.sel = day; load(); }

/* ---------- formulário de evento / rotina ---------- */
function setKind(k) {
  S.kind = k; $("#fKind").dataset.on = k;
  document.querySelectorAll("#fKind button").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
  $("#fDayLabel").hidden = k === "routine";
  $("#fPeriodLabel").textContent = k === "routine" ? "Período (ou deixe o horário definir)" : "Sem horário? Período";
  $("#fTitle").placeholder = k === "routine" ? "Ex.: Tomar banho" : "Ex.: Dança";
}
document.querySelectorAll("#fKind button").forEach((b) => (b.onclick = () => setKind(b.dataset.k)));

function openForm(e) {
  S.editing = e || null;
  const isRoutine = e?.kind === "routine";
  $("#evHead").textContent = isRoutine ? "Editar rotina" : e ? "Editar compromisso" : "Novo";
  $("#fKind").hidden = !!e;                       // só escolhe o tipo ao criar
  setKind(isRoutine ? "routine" : "event");
  $("#fTitle").value = e ? e.title : "";
  $("#fDay").value = e && !isRoutine ? e.day : S.sel;
  $("#fStart").value = e?.start || ""; $("#fEnd").value = e?.end || "";
  $("#fPeriod").value = e && !e.start && e.period !== "qualquer" ? e.period : (isRoutine ? e.period : "");
  $("#fDelete").hidden = !e; $("#fDelete").textContent = "Apagar"; S.confirmDel = false; $("#fDelete").classList.remove("arm", "holding");
  $("#fForce").hidden = true; $("#fErr").hidden = true;
  showSheet($("#evWrap")); setTimeout(() => $("#fTitle").focus(), 50);
}

/* trava o botão enquanto salva (evita toque duplo criar 2 eventos) e mostra o estado */
async function saveForm(force = false) {
  const b = $("#evForm .primary"); if (b.disabled) return;
  b.disabled = true; b.classList.add("busy");
  try { await saveFormRun(force); } finally { b.disabled = false; b.classList.remove("busy"); }
}
async function saveFormRun(force = false) {
  const errBox = (m) => { const b = $("#fErr"); b.textContent = m; b.hidden = false; };
  if (S.kind === "routine") {
    const period = $("#fPeriod").value, start = $("#fStart").value || null, end = $("#fEnd").value || null;
    if (!period && !start) return errBox("Escolha o período (manhã, tarde ou noite) ou um horário.");
    const body = { title: $("#fTitle").value.trim(), period: start ? null : period, start, end };
    if (S.editing) body.clear_time = !start;
    try {
      if (S.editing) await api(`/api/routines/${S.editing.rid}`, { method: "PATCH", body: JSON.stringify(body) });
      else await api("/api/routines", { method: "POST", body: JSON.stringify(body) });
      hideSheet($("#evWrap")); load();
    } catch (err) { errBox(err.message || "Não consegui salvar."); }
    return;
  }
  if (!$("#fDay").value) return errBox("Escolha o dia.");
  const start = $("#fStart").value || null, end = $("#fEnd").value || null;
  const body = { title: $("#fTitle").value.trim(), day: $("#fDay").value, start, end, period_hint: start ? null : ($("#fPeriod").value || null) };
  try {
    let res;
    if (S.editing) res = await api(`/api/events/${S.editing.id}`, { method: "PATCH", body: JSON.stringify({ ...body, clear_time: !start }) });
    else res = await api("/api/events", { method: "POST", body: JSON.stringify({ ...body, force }) });
    hideSheet($("#evWrap"));
    if (res?.view) applyView(res.view); else { S.sel = body.day; load(); }
  } catch (err) {
    const box = $("#fErr");
    if (err.status === 409) {
      const c = err.data.detail.conflicts[0];
      box.textContent = `Conflita com ${c.emoji} ${c.title} (${c.start}${c.end ? "–" + c.end : ""}).`; $("#fForce").hidden = false;
    } else box.textContent = Array.isArray(err.data?.detail) ? "Confira os campos (o fim precisa ser depois do início)." : (err.message || "Não consegui salvar.");
    box.hidden = false;
  }
}
$("#evForm").onsubmit = (ev) => { ev.preventDefault(); saveForm(false); };
$("#fForce").onclick = () => saveForm(true);
function doDelete() {
  const e = S.editing;
  hideSheet($("#evWrap"));
  if (S.lastDay) {                                     // some da tela agora
    for (const p of S.lastDay.periods) p.events = p.events.filter((x) => x !== e && x.id !== e.id);
    drawDay(S.lastDay);
  }
  S.pending++;
  api(e.kind === "routine" ? `/api/routines/${e.rid}` : `/api/events/${e.id}`, { method: "DELETE" })
    .then(() => { if (e.kind === "routine") { for (const k in cache.day) delete cache.day[k]; } })
    .catch(() => toast("Não consegui apagar. Tente de novo."))
    .finally(() => { S.pending--; load().catch(() => {}); });
}
/* apagar rotina some de TODOS os dias: 1º toque arma, depois é preciso SEGURAR ~0,9s (soltar antes cancela).
   Teclado/leitor de tela (clique sem ponteiro) confirma direto no 2º acionamento. */
const delBtn = $("#fDelete"); let holdT = 0;
delBtn.onclick = (ev) => {
  const e = S.editing;
  if (e.kind !== "routine") return doDelete();
  if (!S.confirmDel) {          // o aviso vai ACIMA do botão (a folha cresce para cima) para o botão não sair debaixo do dedo
    S.confirmDel = true; delBtn.textContent = "Segure para apagar"; delBtn.classList.add("arm");
    const eb = $("#fErr"); eb.textContent = "Isso apaga a rotina de TODOS os dias. Segure o botão para confirmar."; eb.hidden = false; return;
  }
  if (ev.detail === 0) doDelete();
};
function holdStart() {
  if (!S.confirmDel || S.editing?.kind !== "routine") return;
  delBtn.classList.add("holding"); clearTimeout(holdT);
  holdT = setTimeout(() => { holdEnd(); doDelete(); }, 900);
}
function holdEnd() { clearTimeout(holdT); delBtn.classList.remove("holding"); }
delBtn.addEventListener("pointerdown", holdStart);
["pointerup", "pointerleave", "pointercancel"].forEach((t) => delBtn.addEventListener(t, holdEnd));
delBtn.addEventListener("contextmenu", (ev) => ev.preventDefault());

/* ---------- agente ---------- */
function bubble(cls, text) { const m = el("div", `msg ${cls}`, text); $("#log").append(m); $("#log").scrollTop = 1e9; return m; }

async function ask(text) {
  showSheet($("#chatWrap"));
  bubble("me", text);
  const wait = bubble("ai", "…"); wait.classList.add("dots");
  try {
    const r = await api("/api/agent/chat", { method: "POST", body: JSON.stringify({ message: text }) });
    wait.classList.remove("dots"); wait.textContent = r.reply;
    if (r.changed) {
      const w = r.actions.find((a) => a.write && a.args && a.args.day);
      if (w && w.args.day !== S.sel) {
        const b = el("button", "go", "Ver " + parse(w.args.day).toLocaleDateString("pt-BR", { day: "numeric", month: "short" }));
        b.onclick = () => { hideSheet($("#chatWrap")); select(w.args.day); };
        wait.append(document.createElement("br"), b);
      }
      load();
    }
  } catch (e) { wait.classList.remove("dots"); wait.textContent = "Não consegui falar com o agente agora. Tente de novo."; }
  $("#log").scrollTop = 1e9;
}

$("#agentForm").onsubmit = (ev) => { ev.preventDefault(); const i = $("#agentInput"); const t = i.value.trim(); if (!t) return; i.value = ""; ask(t); };

$("#chatForm").onsubmit = (ev) => { ev.preventDefault(); const i = $("#chatInput"); const t = i.value.trim(); if (!t) return; i.value = ""; ask(t); };

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR) {
  const mic = $("#micBtn"); mic.hidden = false; let rec = null;
  mic.title = "Falar (o navegador pode enviar o áudio a um servidor de reconhecimento de voz)";
  mic.onclick = () => {
    if (rec) { rec.stop(); return; }
    rec = new SR(); rec.lang = "pt-BR"; rec.interimResults = false;
    rec.onresult = (e) => { const t = e.results[0][0].transcript; $("#agentInput").value = ""; ask(t); };
    rec.onend = () => { mic.classList.remove("on"); rec = null; };
    rec.onerror = () => { toast("Não consegui ouvir. Tente de novo."); };
    mic.classList.add("on"); rec.start();
  };
}

/* ---------- navegação ---------- */
$("#prevWeek").onclick = () => select(addDays(S.sel, -7));
$("#nextWeek").onclick = () => select(addDays(S.sel, 7));
$("#goToday").onclick = () => select(S.today);
$("#addBtn").onclick = () => openForm();
document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => { hideSheet($("#chatWrap")); hideSheet($("#evWrap")); }));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { hideSheet($("#chatWrap")); hideSheet($("#evWrap")); } });
let sx = 0, sy = 0;
$("#main").addEventListener("touchstart", (e) => { sx = e.touches[0].clientX; sy = e.touches[0].clientY; }, { passive: true });
$("#main").addEventListener("touchend", (e) => {
  const dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
  if (Math.abs(dx) > 70 && Math.abs(dy) < 45) select(addDays(S.sel, dx < 0 ? 1 : -1));
}, { passive: true });
document.addEventListener("visibilitychange", () => { if (!document.hidden) load().catch(() => {}); });
setInterval(() => { if (!document.hidden && $("#evWrap").hidden) load().catch(() => {}); }, 60000);

(async function init() {
  S.sel = S.today;                                    // data do aparelho; corrigida abaixo se o servidor discordar
  if (S.token) fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: S.token }) }).catch(() => {});
  const first = load().catch(() => {});               // já pinta o cache enquanto a rede responde
  try { S.config = await fetch("/api/config").then((r) => r.json()); if (S.config.today) S.today = S.config.today; } catch {}
  if (S.sel !== S.today) { S.sel = S.today; load().catch(() => {}); }
  $("#modeTag").textContent = (S.config.demo ? "modo demo · IA simulada" : "IA conectada") + (S.config.telegram ? " · Telegram ligado" : "");
  bubble("ai", "Oi! Eu cuido da sua agenda. Peça coisas como:\n“adiciona dança dia 19 às 19h”\n“o que tenho amanhã?”\n“apaga o dentista de sexta”");
  await first;
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();
