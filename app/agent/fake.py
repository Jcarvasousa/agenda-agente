"""LLM de demonstração: entende pedidos simples em português e usa as MESMAS ferramentas do agente real.
Serve para rodar o app e os testes sem chave de API."""
from __future__ import annotations

import json
import re
from datetime import date

from ..rules import PERIOD_LABEL
from .llm import LLMReply, ToolCall
from .ptdates import adjust_by_period, find_day, find_period, find_times, fold

ADD_VERBS = r"(adiciona|adicione|adicionar|agenda|agende|agendar|marca|marque|marcar|coloca|coloque|colocar|anota|anote|anotar|cria|crie|criar|poe|bota|me lembra|lembra)"
STOP = {"pra", "para", "mim", "no", "na", "em", "dia", "o", "a", "um", "uma", "de", "do", "da", "as", "ate", "e", "que", "meu", "minha",
        "la", "ai", "favor", "por", "vem", "ja", "tambem", "hoje", "amanha"}
EMOJI = [("danca", "💃"), ("dentista", "🦷"), ("academia", "🏋️"), ("treino", "🏋️"), ("reuniao", "👥"), ("estud", "📚"),
         ("prova", "📝"), ("mercado", "🛒"), ("igreja", "⛪"), ("culto", "⛪"), ("medico", "🩺"), ("consulta", "🩺"),
         ("trabalho", "💼"), ("aniversario", "🎂"), ("almoco", "🍽️"), ("jantar", "🍽️"), ("cafe", "☕"), ("futebol", "⚽"),
         ("corrida", "🏃"), ("filme", "🎬"), ("viagem", "✈️"), ("pagar", "💳"), ("conta", "💳"), ("mecanico", "🔧"),
         ("carro", "🚗"), ("projecao", "🎛️"), ("faculdade", "🎓"), ("fiap", "🎓"), ("remedio", "💊")]


def _today(system: str) -> date:
    m = re.search(r"HOJE:\s*(\d{4}-\d{2}-\d{2})", system)
    return date.fromisoformat(m.group(1)) if m else date.today()


def _intent(f: str) -> str:
    if re.search(r"\b(apaga|apague|remove|remova|cancela|cancele|tira|tire|exclui|exclua|deleta|delete)\b", f):
        return "delete"
    if re.search(r"\b(terminei|conclui|concluir|finalizei|como feito|como concluido|ja fiz)\b", f):
        return "complete"
    if re.search(r"\b(livre|livres|vago|vagos|disponivel|disponiveis)\b", f):
        return "free"
    if re.search(r"\b(o que|quais|mostra|mostre|minha agenda|meus compromissos|compromissos|tenho)\b", f) and not re.match(rf"\s*{ADD_VERBS}\b", f):
        return "list"
    if re.match(rf"\s*(?:\w+\s+)?{ADD_VERBS}\b", f) or re.search(ADD_VERBS + r"\b", f):
        return "add"
    return "other"


def _title(original: str, folded: str, spans: list[tuple[int, int]]) -> str:
    chars = list(original)
    for a, b in spans:
        for i in range(a, b):
            chars[i] = " "
    text = "".join(chars)
    text = re.sub(rf"^\s*{ADD_VERBS}\b", " ", text, flags=re.I) if re.match(rf"\s*{ADD_VERBS}\b", fold(text)) else text
    words = text.split()
    while words and fold(words[0].strip(",.")) in STOP:
        words.pop(0)
    while words and fold(words[-1].strip(",.")) in STOP:
        words.pop()
    out = " ".join(words).strip(" ,.-")
    return out[:1].upper() + out[1:] if out else ""


def _emoji(title: str) -> str:
    f = fold(title)
    return next((e for k, e in EMOJI if k in f), "📌")


def _hm(t: str | None) -> str:
    return t or ""


def _fmt_day(d: date) -> str:
    from ..rules import fmt_day_pt
    return fmt_day_pt(d)


class FakeLLM:
    def complete(self, system, messages, tools) -> LLMReply:
        today = _today(system)
        last = messages[-1]
        if last["role"] == "tool":
            return self._after_tool(messages, today)
        return self._first(messages, last["content"], today)

    # ---- primeiro passo: entende o pedido e chama uma ferramenta ----
    def _first(self, messages, text: str, today: date) -> LLMReply:
        f = fold(text)
        if re.search(r"\b(mesmo assim|pode marcar|marca mesmo|confirmo|forca)\b", f):
            prev = self._pending_conflict(messages)
            if prev:
                return self._call("add_event", {**prev, "force": True})
        kind = _intent(f)
        found = find_day(f, today)
        day = found[0] if found else None
        if kind == "add":
            if day is None:
                return LLMReply(text="Para qual dia? Pode dizer 'amanhã', 'sexta' ou 'dia 19'.")
            spans = [found[1]]
            period = find_period(f)
            if period:
                spans.append(period[1])
            times = find_times(f)
            for _t, (a, b) in times:
                a2 = a
                m = re.search(r"(?:\b(?:das|de|as|a|ate)\s+)$", f[:a])
                if m:
                    a2 = m.start()
                spans.append((a2, b))
            title = _title(text, f, spans)
            if not title:
                return LLMReply(text="O que devo adicionar nesse dia?")
            args = {"title": title, "day": day.isoformat(), "emoji": _emoji(title)}
            pkey = period[0] if period else None
            if times:
                args["start_time"] = adjust_by_period(times[0][0], pkey).strftime("%H:%M")
                if len(times) > 1:
                    args["end_time"] = adjust_by_period(times[1][0], pkey).strftime("%H:%M")
            elif pkey:
                args["period"] = pkey
            return self._call("add_event", args)
        if kind in ("delete", "complete"):
            if day is None:
                return LLMReply(text="De qual dia? Diga a data para eu achar o evento certo.")
            return self._call("list_events", {"day": day.isoformat()})
        if kind == "free":
            return self._call("find_free_slots", {"day": (day or today).isoformat()})
        if kind == "list" or (day is not None and kind == "other"):
            return self._call("list_events", {"day": (day or today).isoformat()})
        return LLMReply(text="Posso adicionar, listar, apagar ou concluir compromissos. Ex.: 'adiciona dança dia 19 às 19h'.")

    # ---- depois da ferramenta: escreve a resposta ----
    def _after_tool(self, messages, today: date) -> LLMReply:
        tool_msg = messages[-1]
        result = json.loads(tool_msg["content"])
        name = tool_msg["name"]
        user_text = next(m["content"] for m in reversed(messages) if m["role"] == "user" and isinstance(m.get("content"), str))
        kind = _intent(fold(user_text))
        st = result.get("status")
        if st == "error":
            return LLMReply(text=f"Não deu certo: {result.get('message')}")
        if name == "add_event":
            if st == "conflict":
                c = result["conflicts"][0]
                hora = f"{c['start']}" + (f"–{c['end']}" if c["end"] else "")
                return LLMReply(text=f"Esse horário bate com {c['emoji']} {c['title']} ({hora}). "
                                     "Quer que eu marque mesmo assim ou prefere outro horário?")
            ev = result["event"]
            quando = _fmt_day(date.fromisoformat(ev["day"]))
            hora = f" às {ev['start']}" if ev["start"] else (f" ({PERIOD_LABEL[ev['period']].lower()})" if ev["period"] != "qualquer" else "")
            extra = " Atenção: sobrepõe outro compromisso." if result.get("conflicts") else ""
            return LLMReply(text=f"Pronto! {ev['emoji']} {ev['title']} agendado para {quando}{hora}.{extra}")
        if name == "list_events":
            evs = result["events"]
            if kind in ("delete", "complete"):
                return self._act_on_match(evs, user_text, kind)
            if not evs:
                return LLMReply(text="Nada marcado nesse dia. Dia livre! 🎉")
            lines = [f"• {(e['start'] or 'sem hora')} {e['emoji']} {e['title']}{' ✓' if e['done'] else ''}" for e in evs]
            return LLMReply(text=f"Você tem {len(evs)} compromisso(s):\n" + "\n".join(lines))
        if name == "delete_event":
            return LLMReply(text=f"Apaguei {result['event']['emoji']} {result['event']['title']}.")
        if name == "complete_event":
            e = result["event"]
            return LLMReply(text=f"{'Concluído' if e['done'] else 'Reaberto'}: {e['emoji']} {e['title']} ✅")
        if name == "find_free_slots":
            s = result["slots"]
            if not s:
                return LLMReply(text="Sem janelas livres nesse dia.")
            return LLMReply(text="Horários livres: " + ", ".join(f"{x['start']}–{x['end']}" for x in s))
        return LLMReply(text="Feito.")

    def _act_on_match(self, evs, user_text: str, kind: str) -> LLMReply:
        words = {w for w in re.findall(r"[a-z0-9]+", fold(user_text)) if len(w) >= 3 and w not in STOP}
        scored = []
        for e in evs:
            tw = {w for w in re.findall(r"[a-z0-9]+", fold(e["title"])) if len(w) >= 3}
            scored.append((len(tw & words), e))
        best = max((s for s, _ in scored), default=0)
        top = [e for s, e in scored if s == best and s > 0]
        if len(top) == 1:
            return self._call("delete_event" if kind == "delete" else "complete_event", {"event_id": top[0]["id"]})
        if not evs:
            return LLMReply(text="Não achei nada nesse dia.")
        opts = ", ".join(f"{e['emoji']} {e['title']}" for e in evs)
        return LLMReply(text=f"Qual deles? {opts}")

    @staticmethod
    def _pending_conflict(messages) -> dict | None:
        for i in range(len(messages) - 1, -1, -1):
            m = messages[i]
            if m["role"] == "tool" and m.get("name") == "add_event" and '"conflict"' in m["content"]:
                for j in range(i - 1, -1, -1):
                    if messages[j]["role"] == "assistant" and messages[j].get("tool_calls"):
                        for c in messages[j]["tool_calls"]:
                            if c["name"] == "add_event":
                                return dict(c["args"])
                return None
        return None

    @staticmethod
    def _call(name: str, args: dict) -> LLMReply:
        return LLMReply(tool_calls=[ToolCall("call_" + name, name, args)])
