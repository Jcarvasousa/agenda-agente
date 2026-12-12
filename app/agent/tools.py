"""Ferramentas do agente + execução com validação no código (o modelo nunca escreve direto no banco)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from .. import rules, service

TOOLS = [
    {
        "name": "add_event",
        "description": "Cria um compromisso/tarefa em um dia específico. Se houver conflito de horário NÃO cria "
                       "(retorna status=conflict); só use force=true depois que o usuário confirmar.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Título curto, ex: 'Dança'"},
                "day": {"type": "string", "description": "Data ISO YYYY-MM-DD"},
                "start_time": {"type": "string", "description": "HH:MM (24h), opcional"},
                "end_time": {"type": "string", "description": "HH:MM, opcional"},
                "emoji": {"type": "string", "description": "Um emoji que combine com o evento"},
                "period": {"type": "string", "enum": ["manha", "tarde", "noite", "qualquer"],
                           "description": "Só quando não há horário"},
                "notes": {"type": "string"},
                "force": {"type": "boolean"},
            },
            "required": ["title", "day"],
        },
    },
    {
        "name": "list_events",
        "description": "Lista eventos de um dia, ou de um intervalo (máx. 14 dias).",
        "parameters": {
            "type": "object",
            "properties": {
                "day": {"type": "string", "description": "Data ISO YYYY-MM-DD"},
                "end_day": {"type": "string", "description": "Data final ISO (opcional, intervalo)"},
            },
            "required": ["day"],
        },
    },
    {
        "name": "update_event",
        "description": "Altera um evento existente (use list_events antes para achar o id).",
        "parameters": {
            "type": "object",
            "properties": {
                "event_id": {"type": "integer"},
                "title": {"type": "string"},
                "day": {"type": "string"},
                "start_time": {"type": "string"},
                "end_time": {"type": "string"},
                "emoji": {"type": "string"},
                "period": {"type": "string", "enum": ["manha", "tarde", "noite", "qualquer"]},
                "notes": {"type": "string"},
                "clear_time": {"type": "boolean"},
            },
            "required": ["event_id"],
        },
    },
    {
        "name": "delete_event",
        "description": "Apaga um evento pelo id (use list_events antes para achar o id).",
        "parameters": {"type": "object", "properties": {"event_id": {"type": "integer"}},
                       "required": ["event_id"]},
    },
    {
        "name": "complete_event",
        "description": "Marca um evento como concluído (ou desfaz com done=false).",
        "parameters": {"type": "object",
                       "properties": {"event_id": {"type": "integer"}, "done": {"type": "boolean"}},
                       "required": ["event_id"]},
    },
    {
        "name": "find_free_slots",
        "description": "Janelas livres de um dia (08:00–22:00).",
        "parameters": {"type": "object",
                       "properties": {"day": {"type": "string"}, "min_minutes": {"type": "integer"}},
                       "required": ["day"]},
    },
]


class ToolError(Exception):
    pass


def _day(value, field="day") -> date:
    try:
        return date.fromisoformat(str(value))
    except Exception:
        raise ToolError(f"'{field}' precisa estar no formato YYYY-MM-DD, recebi {value!r}")


def _time(value, field) -> time | None:
    if value in (None, ""):
        return None
    try:
        hh, mm = str(value).split(":")[:2]
        return time(int(hh), int(mm))
    except Exception:
        raise ToolError(f"'{field}' precisa estar no formato HH:MM, recebi {value!r}")


def execute_tool(db: Session, name: str, args: dict, *, today: date, source: str = "agente") -> dict:
    """Roda uma ferramenta. Qualquer erro vira {'status':'error', 'message':...} para o modelo corrigir."""
    try:
        if name == "add_event":
            day = _day(args.get("day"))
            if day < today:
                raise ToolError(f"{day.isoformat()} já passou (hoje é {today.isoformat()}). Confirme a data com o usuário.")
            if day > today + timedelta(days=730):
                raise ToolError("data distante demais (mais de 2 anos). Confirme com o usuário.")
            return service.create_event(
                db, title=str(args.get("title", "")), day=day,
                start=_time(args.get("start_time"), "start_time"), end=_time(args.get("end_time"), "end_time"),
                emoji=args.get("emoji"), period_hint=args.get("period"), notes=args.get("notes", "") or "",
                source=source, force=bool(args.get("force", False)))
        if name == "list_events":
            first = _day(args.get("day"))
            last = _day(args["end_day"], "end_day") if args.get("end_day") else first
            if last < first or (last - first).days > 13:
                raise ToolError("intervalo inválido (máx. 14 dias)")
            out, d = [], first
            while d <= last:
                out += [service.event_dict(e) for e in service.events_of_day(db, d)]
                d += timedelta(days=1)
            return {"status": "ok", "events": out}
        if name == "update_event":
            changes = {
                "title": args.get("title"), "emoji": args.get("emoji"), "period_hint": args.get("period"),
                "notes": args.get("notes"),
                "day": _day(args["day"]) if args.get("day") else None,
                "start": _time(args.get("start_time"), "start_time"),
                "end": _time(args.get("end_time"), "end_time"),
            }
            return service.update_event(db, int(args["event_id"]), changes=changes,
                                        clear_time=bool(args.get("clear_time")))
        if name == "delete_event":
            return service.delete_event(db, int(args["event_id"]))
        if name == "complete_event":
            return service.toggle_done(db, int(args["event_id"]), args.get("done", True))
        if name == "find_free_slots":
            return {"status": "ok", "slots": service.free_slots_of_day(
                db, _day(args.get("day")), int(args.get("min_minutes") or 30))}
        raise ToolError(f"ferramenta desconhecida: {name}")
    except service.NotFound as e:
        return {"status": "error", "message": str(e)}
    except (ToolError, ValueError, KeyError, TypeError) as e:
        return {"status": "error", "message": str(e)}
