"""Proatividade: decide O QUE avisar e QUANDO. Funções puras + um tick que envia e registra."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from . import rules, service
from .config import Settings
from .models import NotificationLog


@dataclass
class Notification:
    key: str
    text: str


def in_quiet_hours(t: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= t < end
    return t >= start or t < end  # janela que cruza a meia-noite (ex.: 22:00–07:00)


def format_day_text(db: Session, day: date, today: date | None = None) -> str:
    evs = service.events_of_day(db, day)
    head = rules.fmt_day_pt(day)
    if not evs:
        return f"{head}: nada marcado. Dia livre! 🎉"
    lines = []
    for p in rules.PERIODS:
        group = [e for e in evs if rules.period_of(e.start, e.period_hint) == p]
        if not group:
            continue
        lines.append(f"{rules.PERIOD_EMOJI[p]} {rules.PERIOD_LABEL[p]}")
        for e in group:
            hora = e.start.strftime("%H:%M") + (f"–{e.end.strftime('%H:%M')}" if e.end else "") if e.start else "sem hora"
            lines.append(f"  {'✅' if e.done else '•'} {hora} {e.emoji} {e.title}")
    return f"{head}\n" + "\n".join(lines)


def _conflict_pairs(evs):
    out = []
    timed = [e for e in evs if e.start and not e.done]
    for i, a in enumerate(timed):
        for b in timed[i + 1:]:
            if rules.overlaps((a.start, a.end), (b.start, b.end)):
                out.append((a, b))
    return out


def briefing_text(db: Session, day: date) -> str:
    evs = service.events_of_day(db, day)
    pending = [e for e in evs if not e.done]
    text = "☀️ Bom dia! " + format_day_text(db, day)
    pairs = _conflict_pairs(evs)
    if pairs:
        a, b = pairs[0]
        slots = rules.free_slots(evs, min_minutes=60)
        sug = f" Sugestão: {slots[0][0].strftime('%H:%M')}–{slots[0][1].strftime('%H:%M')} está livre." if slots else ""
        text += f"\n\n⚠️ {a.title} e {b.title} se sobrepõem.{sug} Quer que eu remarque? É só me responder aqui."
    elif pending:
        text += "\n\nQualquer ajuste, é só me mandar aqui."
    return text


def plan_notifications(db: Session, now: datetime, cfg: Settings) -> list[Notification]:
    """Lista o que deveria ser enviado agora (já descontando quiet hours). Não olha o log de enviados."""
    t, today = now.time().replace(second=0, microsecond=0), now.date()
    if in_quiet_hours(t, cfg.quiet_start, cfg.quiet_end):
        return []
    out: list[Notification] = []
    # 1) lembretes de eventos próximos
    for ev in service.events_of_day(db, today):
        if ev.start is None or ev.done:
            continue
        mins = rules.minutes_until(today, ev.start, now)
        if -5 <= mins <= cfg.reminder_minutes:
            hora = ev.start.strftime("%H:%M")
            quando = "agora" if mins <= 1 else f"em {int(round(mins))} min"
            out.append(Notification(f"rem:{ev.id}:{today}:{hora}", f"⏰ {ev.emoji} {ev.title} {quando} ({hora})."))
    # 2) resumo da manhã (uma vez por dia, até o meio-dia)
    if cfg.briefing_time <= t < time(12, 0):
        out.append(Notification(f"brief:{today}", briefing_text(db, today)))
    # 3) prévia de amanhã (uma vez por dia, à noite, só se houver algo)
    if cfg.evening_time <= t:
        tomorrow = today + timedelta(days=1)
        if service.events_of_day(db, tomorrow):
            out.append(Notification(f"prev:{tomorrow}", "🌙 Amanhã:\n" + format_day_text(db, tomorrow)))
    return out


def tick(session_factory, cfg: Settings, now: datetime, send) -> int:
    """Envia o que for devido, no máximo uma vez por chave. Retorna quantas mensagens foram enviadas."""
    sent = 0
    with session_factory() as db:
        if service.get_setting(db, "paused") == "1":
            return 0
        chat = service.get_setting(db, "telegram_chat") or cfg.telegram_owner_id
        if not chat:
            return 0
        for n in plan_notifications(db, now, cfg):
            if db.get(NotificationLog, n.key):
                continue
            db.add(NotificationLog(key=n.key))
            db.commit()  # registra ANTES de enviar: nunca duplica, mesmo se dois ticks se sobrepuserem
            try:
                send(chat, n.text)
                sent += 1
            except Exception:
                db.delete(db.get(NotificationLog, n.key))  # falhou: tenta no próximo tick
                db.commit()
    return sent
