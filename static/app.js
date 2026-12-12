"use strict";
const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const pad = (n) => String(n).padStart(2, "0");
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parse = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parse(s); d.setDate(d.getDate() + n); return ymd(d); };
const monday = (s) => { const d = parse(s); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return ymd(d); };
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);

const S = { today: ymd(new Date()), sel: null, config: {}, token: localStorage.getItem("agenda_token") || "", editing: null, lastDay: null };

async function api(path, opts = {}, retry = true) {
  const headers = { "Content-Type": "application/json", ...(S.token ? { "X-App-Token": S.token } : {}) };
  const r = await fetch(path, { ...opts, headers });
  if (r.status === 401 && retry) {
    const t = prompt("Este app é privado. Digite a senha de acesso:");
    if (t) { S.token = t; localStorage.setItem("agenda_token", t); return api(path, opts, false); }
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(data.detail?.message || data.detail || "erro"); e.status = r.status; e.data = data; throw e; }
  return data;
}

function toast(msg, actionLabel, action) {
  const t = $("#toast"); t.replaceChildren(el("span", null, msg));
  if (actionLabel) { const b = el("button", null, actionLabel); b.onclick = () => { t.hidden = true; action(); }; t.append(b); }
  t.hidden = false; clearTimeout(toast.h); toast.h = setTimeout(() => (t.hidden = true), 4500);
}

/* ---------- tela do dia ---------- */
async function load() {
  const ws = monday(S.sel);
  const [day, week] = await Promise.all([api(`/api/days/${S.sel}`), api(`/api/week?start=${ws}`)]);
  S.lastDay = day;
  drawWeek(week.days); drawDay(day);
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
}

function fmtRange(e) { return e.start ? e.start + (e.end ? ` – ${e.end}` : "") : "Sem horário"; }

function drawDay(day) {
  const d = parse(S.sel);
  const label = cap(d.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" }));
  $("#dayTitle").textContent = (S.sel === S.today ? "Hoje, " : "") + (S.sel === S.today ? label.toLowerCase() : label);
  const { total, done } = day.summary;
  let text;
  if (!total) text = "Dia livre por enquanto. Me diga o que colocar aqui.";
  else {
    text = `${total} ${total === 1 ? "compromisso" : "compromissos"}${done ? ` · ${done} concluído${done > 1 ? "s" : ""}` : ""}.`;
    if (S.sel === S.today) {
      const now = `${pad(new Date().getHours())}:${pad(new Date().getMinutes())}`;
      const next = day.periods.flatMap((p) => p.events).find((e) => !e.done && e.start && e.start >= now);
      if (next) text += ` Próximo: ${next.emoji} ${next.title} às ${next.start}.`;
    }
  }
  $("#agentText").textContent = text;
  $("#progressBar").style.width = total ? `${Math.round((done / total) * 100)}%` : "0%";
  const ref = S.sel === S.today ? "hoje" : `dia ${d.getDate()}`;
  const chips = $("#chips"); chips.replaceChildren();
  for (const [t, f] of [[`O que tenho ${ref}?`, () => ask(`O que tenho ${ref}?`)], [`Quando estou livre ${ref}?`, () => ask(`Quando estou livre ${ref}?`)], ["＋ Neste dia", () => openForm()]]) {
    const c = el("button", "chip", t); c.type = "button"; c.onclick = f; chips.append(c);
  }
  const box = $("#periods"); box.replaceChildren();
  for (const p of day.periods) {
    const sec = el("section", "period");
    const h = el("h2"); h.append(el("span", null, p.emoji), document.createTextNode(p.label)); sec.append(h);
    if (!p.events.length) sec.append(el("div", "empty", "Livre ✨"));
    for (const e of p.events) sec.append(card(e));
    box.append(sec);
  }
}

function card(e) {
  const c = el("div", `card c${e.id % 5}${e.done ? " done" : ""}`);
  c.setAttribute("role", "button"); c.tabIndex = 0;
  const info = el("div", "info");
  const t = el("div", "title"); t.append(el("span", "t", e.title));
  if (e.source === "agente") t.append(el("span", "src", "✦ agente"));
  if (e.source === "telegram") t.append(el("span", "src", "✈ telegram"));
  info.append(t, el("div", "when", fmtRange(e)));
  const ck = el("button", "check", "✓"); ck.setAttribute("aria-label", "Concluir");
  ck.onclick = async (ev) => { ev.stopPropagation(); await api(`/api/events/${e.id}/toggle`, { method: "POST" }); load(); };
  c.append(el("div", "bubble", e.emoji), info, ck);
  c.onclick = () => openForm(e);
  c.onkeydown = (ev) => { if (ev.key === "Enter") openForm(e); };
  return c;
}

function select(day) { S.sel = day; load(); }

/* ---------- formulário de evento ---------- */
function openForm(e) {
  S.editing = e || null;
  $("#evHead").textContent = e ? "Editar compromisso" : "Novo compromisso";
  $("#fTitle").value = e ? e.title : "";
  $("#fDay").value = e ? e.day : S.sel;
  $("#fStart").value = e?.start || ""; $("#fEnd").value = e?.end || "";
  $("#fPeriod").value = e && !e.start && e.period !== "qualquer" ? e.period : "";
  $("#fDelete").hidden = !e; $("#fForce").hidden = true; $("#fErr").hidden = true;
  $("#evWrap").hidden = false; setTimeout(() => $("#fTitle").focus(), 50);
}

async function saveForm(force = false) {
  const start = $("#fStart").value || null, end = $("#fEnd").value || null;
  const body = { title: $("#fTitle").value.trim(), day: $("#fDay").value, start, end, period_hint: start ? null : ($("#fPeriod").value || null) };
  try {
    if (S.editing) await api(`/api/events/${S.editing.id}`, { method: "PATCH", body: JSON.stringify({ ...body, clear_time: !start }) });
    else await api("/api/events", { method: "POST", body: JSON.stringify({ ...body, force }) });
    $("#evWrap").hidden = true; S.sel = body.day; load();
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
$("#fDelete").onclick = async () => { await api(`/api/events/${S.editing.id}`, { method: "DELETE" }); $("#evWrap").hidden = true; load(); };

/* ---------- agente ---------- */
function bubble(cls, text) { const m = el("div", `msg ${cls}`, text); $("#log").append(m); $("#log").scrollTop = 1e9; return m; }

async function ask(text) {
  $("#chatWrap").hidden = false;
  bubble("me", text);
  const wait = bubble("ai", "…"); wait.classList.add("dots");
  try {
    const r = await api("/api/agent/chat", { method: "POST", body: JSON.stringify({ message: text }) });
    wait.classList.remove("dots"); wait.textContent = r.reply;
    if (r.changed) {
      const w = r.actions.find((a) => a.write && a.args && a.args.day);
      if (w && w.args.day !== S.sel) {
        const b = el("button", "go", "Ver " + parse(w.args.day).toLocaleDateString("pt-BR", { day: "numeric", month: "short" }));
        b.onclick = () => { $("#chatWrap").hidden = true; select(w.args.day); };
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
document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => { $("#chatWrap").hidden = true; $("#evWrap").hidden = true; }));
let sx = 0, sy = 0;
$("#main").addEventListener("touchstart", (e) => { sx = e.touches[0].clientX; sy = e.touches[0].clientY; }, { passive: true });
$("#main").addEventListener("touchend", (e) => {
  const dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
  if (Math.abs(dx) > 70 && Math.abs(dy) < 45) select(addDays(S.sel, dx < 0 ? 1 : -1));
}, { passive: true });
document.addEventListener("visibilitychange", () => { if (!document.hidden) load().catch(() => {}); });
setInterval(() => { if (!document.hidden && $("#evWrap").hidden) load().catch(() => {}); }, 60000);

(async function init() {
  try { S.config = await fetch("/api/config").then((r) => r.json()); S.today = S.config.today; } catch {}
  S.sel = S.today;
  $("#modeTag").textContent = (S.config.demo ? "modo demo · IA simulada" : "IA conectada") + (S.config.telegram ? " · Telegram ligado" : "");
  bubble("ai", "Oi! Eu cuido da sua agenda. Peça coisas como:\n“adiciona dança dia 19 às 19h”\n“o que tenho amanhã?”\n“apaga o dentista de sexta”");
  await load();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();
