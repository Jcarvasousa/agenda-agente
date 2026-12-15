"""Laço do agente: modelo -> ferramentas -> modelo, com limite de passos e histórico por canal."""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime

from sqlalchemy.orm import Session

from .. import rules
from .llm import LLMError
from .tools import TOOLS, execute_tool

MAX_STEPS = 6
MAX_HISTORY = 30
WRITE_TOOLS = {"add_event", "update_event", "delete_event", "complete_event",
               "add_routine", "delete_routine", "complete_routine"}


def build_system(now: datetime, tz_name: str) -> str:
    d = now.date()
    return (
        "Você é o agente de organização pessoal do app Agenda. Fala português do Brasil, curto e direto, "
        "com tom simpático. Você gerencia a agenda do usuário usando as ferramentas; nunca invente eventos.\n"
        f"HOJE: {d.isoformat()} ({rules.WEEKDAYS_PT[d.weekday()]}) | AGORA: {now.strftime('%H:%M')} | FUSO: {tz_name}\n"
        "Regras:\n"
        "- Converta datas relativas (amanhã, sexta, dia 19) para YYYY-MM-DD com base em HOJE. Se a data for ambígua, pergunte.\n"
        "- Cada evento pertence a UM dia específico; para repetir em vários dias, crie um evento por dia.\n"
        "- Para apagar, alterar ou concluir: use list_events antes para achar o id. Nunca chute id.\n"
        "- Se add_event retornar status=conflict, avise o usuário do conflito e pergunte se marca mesmo assim "
        "ou em outro horário. Só use force=true depois que ele confirmar.\n"
        "- ROTINA é diferente de evento: tarefa fixa que volta todo dia (com horário opcional: passe start/end em HH:MM e o período vem do horário) (tomar banho, arrumar a cama, "
        "almoço). Use add_routine quando o usuário pedir 'todo dia', 'rotina' ou listar hábitos diários, uma chamada "
        "por tarefa, escolhendo o período (manha/tarde/noite). Para apagar ou marcar feita, use list_routines antes.\n"
        "- Escolha um emoji que combine com o evento.\n"
        "- Ao mostrar a agenda de UM dia (eventos + rotinas juntos), use SEMPRE este formato, sem texto extra antes ou depois "
        "além de uma primeira linha com o dia (ex.: 'Amanhã, terça 15/12:'):\n"
        "Manhã\n<emoji> <item>\n<emoji> <item>\n\nTarde\n<emoji> <item>\n\nNoite\n<emoji> <item>\n"
        "Um item por linha, linha em branco entre períodos, omita período vazio. Eventos com horário vão primeiro, "
        "em ordem de horário, no formato '14:00–14:45 Entrevista Blip'; depois as rotinas (sem horário) no período do campo "
        "period. Evento sem period: manhã até 11:59, tarde 12:00–17:59, noite a partir de 18:00. Dia sem nada: 'Dia livre'. "
        "Para vários dias, repita o bloco por dia. Não escreva 'você tem' nem frases corridas listando itens.\n"
        "- Responda confirmando o que foi feito (título, dia, horário). Não use listas longas."
    )


def trim_history(history: list[dict]) -> None:
    """Mantém as últimas mensagens sem quebrar pares tool_call/tool_result."""
    if len(history) <= MAX_HISTORY:
        return
    cut = len(history) - MAX_HISTORY
    while cut < len(history) and not (history[cut]["role"] == "user"):
        cut += 1
    del history[:cut]


def plain(text: str) -> str:
    """Tira markdown que o Telegram/app mostrariam cru (negrito, títulos, bullets com *)."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text, flags=re.S)
    text = re.sub(r"__(.+?)__", r"\1", text, flags=re.S)
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^(\s*)[*-] ", r"\1• ", text, flags=re.M)
    return text.strip()


def _quick_confirmation(call, result: dict, today) -> str | None:
    """Confirmação montada em código (sem 2ª chamada ao modelo): responde na hora em casos simples."""
    from .. import rules
    from datetime import date as _date
    ev = result.get("event") or {}
    if call.name == "add_event" and result.get("status") == "created" and not result.get("conflicts"):
        d = _date.fromisoformat(ev["day"])
        label = {0: "hoje", 1: "amanhã"}.get((d - today).days)
        when = f"{label}, {d.day:02d}/{d.month:02d}" if label else rules.fmt_day_pt(d)
        hora = f" às {ev['start']}" if ev.get("start") else ""
        return f"Pronto! Adicionei {ev.get('emoji') or '📌'} {ev['title']} para {when}{hora}."
    if call.name == "add_routine" and result.get("status") in ("created", "exists"):
        r = result["routine"]
        per = {"manha": "de manhã", "tarde": "à tarde", "noite": "à noite"}[r["period"]]
        quando = "todo dia" if r.get("every_day") else "nos dias escolhidos"
        verbo = "Adicionei à rotina" if result["status"] == "created" else "Já estava na rotina:"
        return f"Pronto! {verbo} {r['emoji']} {r['title']} ({per}, {quando})."
    if call.name == "delete_event" and result.get("status") == "deleted":
        return f"Pronto! Apaguei {ev.get('emoji') or ''} {ev.get('title', 'o evento')}.".replace("  ", " ")
    return None


def run_agent(db: Session, llm, history: list[dict], user_text: str, now: datetime, tz_name: str,
              source: str = "agente") -> tuple[str, list[dict]]:
    """Executa um turno. Retorna (resposta, ações executadas)."""
    history.append({"role": "user", "content": user_text})
    system = build_system(now, tz_name)
    actions: list[dict] = []
    for _ in range(MAX_STEPS):
        try:
            reply = llm.complete(system, history, TOOLS)
        except LLMError as e:
            history.pop() if history and history[-1]["role"] == "user" else None
            print("agente: erro do modelo:", str(e)[:300], flush=True)
            busy = any(code in str(e) for code in ("503", "429"))
            return ("O modelo está sobrecarregado agora. Tenta de novo em instantes." if busy
                    else "Não consegui falar com o modelo agora. Tenta de novo em instantes."), actions
        if not reply.tool_calls:
            text = plain(reply.text) or "Feito."
            history.append({"role": "assistant", "content": text})
            trim_history(history)
            return text, actions
        history.append({"role": "assistant", "content": reply.text,
                        "tool_calls": [{"id": c.id, "name": c.name, "args": c.args, "extra": c.extra}
                                       for c in reply.tool_calls]})
        results = []
        for c in reply.tool_calls:
            result = execute_tool(db, c.name, c.args, today=now.date(), source=source)
            results.append(result)
            actions.append({"tool": c.name, "args": c.args, "status": result.get("status"),
                            "write": c.name in WRITE_TOOLS and result.get("status") in ("created", "updated", "deleted")})
            history.append({"role": "tool", "tool_call_id": c.id, "name": c.name,
                            "content": json.dumps(result, ensure_ascii=False)})
        if len(reply.tool_calls) == 1:
            quick = _quick_confirmation(reply.tool_calls[0], results[0], now.date())
            if quick:
                history.append({"role": "assistant", "content": quick})
                trim_history(history)
                return quick, actions
    text = "Não consegui concluir isso em poucos passos. Pode reformular o pedido?"
    history.append({"role": "assistant", "content": text})
    trim_history(history)
    return text, actions


class ChatSessions:
    """Histórico em memória por canal (app, telegram). Reinicia junto com o processo."""

    def __init__(self):
        self._h: dict[str, list[dict]] = {}
        self._lock = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def history(self, channel: str) -> list[dict]:
        with self._lock:
            return self._h.setdefault(channel, [])

    def lock(self, channel: str) -> threading.Lock:
        with self._lock:
            return self._locks.setdefault(channel, threading.Lock())

    def reset(self, channel: str) -> None:
        with self._lock:
            self._h.pop(channel, None)
