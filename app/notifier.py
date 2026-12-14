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
    rts = service.routines_of_day(db, day)
    head = rules.fmt_day_pt(day)
    if not evs and not rts:
        return f"{head}: nada marcado. Dia livre! 🎉"
    lines = []
    for p in rules.PERIODS:
        group = [e for e in evs if rules.period_of(e.start, e.period_hint) == p]
        routine = [(r, d) for r, d in rts if r.period == p]
        if not group and not routine:
            continue
        lines.append(f"{rules.PERIOD_EMOJI[p]} {rules.PERIOD_LABEL[p]}")
        for e in group:
            hora = e.start.strftime("%H:%M") + (f"–{e.end.strftime('%H:%M')}" if e.end else "") if e.start else "sem hora"
            lines.append(f"  {'✅' if e.done else '•'} {hora} {e.emoji} {e.title}")
        for r, done in routine:
            lines.append(f"  {'✅' if done else '•'} {r.emoji} {r.title}")
    return f"{head}\n" + "\n".join(lines)


def _conflict_pairs(evs):
    out = []
    timed = [e for e in evs if e.start and not e.done]
    for i, a in enumerate(timed):
        for b in timed[i + 1:]:
            if rules.overlaps((a.start, a.end), (b.start, b.end)):
                out.append((a, b))
    return out


def _line(e) -> str:
    hora = e.start.strftime("%H:%M") + (f"–{e.end.strftime('%H:%M')}" if e.end else "") if e.start else "sem hora"
    return f"  • {hora} {e.emoji} {e.title}"


HEAD = {"manha": "🌅 Sua manhã:", "tarde": "🌤️ Sua tarde:", "noite": "🌙 Sua noite:"}
LIVRE = {"manha": "🌅 Sua manhã está livre.", "tarde": "🌤️ Sua tarde está livre.", "noite": "🌙 Sua noite está livre."}
FEITO = {"manha": "🌅 Nada pendente na manhã: tudo feito! ✅", "tarde": "🌤️ Nada pendente na tarde: tudo feito! ✅", "noite": "🌙 Nada pendente na noite: tudo feito! ✅"}


def notice_text(db: Session, day: date, period: str) -> str | None:
    """Texto do aviso daquele período, só com tarefas de HOJE ainda não concluídas.
    Tarefas de dias passados nunca entram. Sem nada pendente, o aviso sai mesmo assim,
    dizendo que o período está livre (ou que tudo já foi feito)."""
    evs = service.events_of_day(db, day)
    pending = [e for e in evs if not e.done]
    of = lambda *ps: [e for e in pending if rules.period_of(e.start, e.period_hint) in ps]
    mine = of("manha", "qualquer") if period == "manha" else of(period)
    tomorrow = service.events_of_day(db, day + timedelta(days=1)) if period == "noite" else []
    routine_pending = [r for r, done in service.routines_of_day(db, day) if not done]
    rmine = [r for r in routine_pending if r.period == period]
    parts = []
    if mine or rmine:
        lines = [_line(e) for e in mine] + [f"  • {r.emoji} {r.title}" for r in rmine]
        parts.append(HEAD[period] + "\n" + "\n".join(lines))
        pairs = _conflict_pairs(mine)
        if pairs:
            a, b = pairs[0]
            slots = rules.free_slots(evs, min_minutes=60)
            sug = f" Sugestão: {slots[0][0].strftime('%H:%M')}–{slots[0][1].strftime('%H:%M')} está livre." if slots else ""
            parts.append(f"⚠️ {a.title} e {b.title} se sobrepõem.{sug} Quer que eu remarque? Responda aqui.")
    else:
        had = [e for e in evs if rules.period_of(e.start, e.period_hint) in (("manha", "qualquer") if period == "manha" else (period,))]
        had_r = [r for r, _ in service.routines_of_day(db, day) if r.period == period]
        if had or had_r:
            parts.append(FEITO[period])
        else:
            parts.append(LIVRE[period])
    if tomorrow:
        first = tomorrow[0]
        quando = first.start.strftime("%H:%M") if first.start else "sem hora"
        parts.append(f"📅 Amanhã: {len(tomorrow)} {'compromisso' if len(tomorrow) == 1 else 'compromissos'}"
                     f" — o primeiro: {quando} {first.emoji} {first.title}.")
    return "\n\n".join(parts)


def day_notice_text(db: Session, day: date) -> str:
    """Resumo das 06:00: tudo que ainda está pendente no dia, separado por período."""
    evs = service.events_of_day(db, day)
    pending = [e for e in evs if not e.done]
    routines = [r for r, done in service.routines_of_day(db, day) if not done]
    blocks = []
    for p in ("manha", "tarde", "noite"):
        mine = [e for e in pending if rules.period_of(e.start, e.period_hint) in (("manha", "qualquer") if p == "manha" else (p,))]
        rmine = [r for r in routines if r.period == p]
        if mine or rmine:
            lines = [_line(e) for e in mine] + [f"  • {r.emoji} {r.title}" for r in rmine]
            blocks.append(f"{rules.PERIOD_EMOJI[p]} {rules.PERIOD_LABEL[p]}\n" + "\n".join(lines))
    if not blocks:
        return "☀️ Bom dia! Seu dia está livre. 🎉"
    text = "☀️ Bom dia! Seu dia:\n\n" + "\n\n".join(blocks)
    pairs = _conflict_pairs(pending)
    if pairs:
        a, b = pairs[0]
        slots = rules.free_slots(evs, min_minutes=60)
        sug = f" Sugestão: {slots[0][0].strftime('%H:%M')}–{slots[0][1].strftime('%H:%M')} está livre." if slots else ""
        text += f"\n\n⚠️ {a.title} e {b.title} se sobrepõem.{sug} Quer que eu remarque? Responda aqui."
    return text


def _faltam(minutes: int) -> str:
    h, m = divmod(max(minutes, 0), 60)
    return f"{h}h{m:02d}" if h else f"{m} min"


def reminders_due(db: Session, now: datetime, cfg: Settings) -> list[Notification]:
    """Lembrete `remind_before_min` antes de compromissos COM horário (rotina e tarefa sem hora nunca entram).
    Só vale na janela [lembrete, lembrete + tolerância]: compromisso criado em cima da hora não dispara
    lembrete atrasado. Lembrete que cairia na madrugada vai para o fim do silêncio. Se um aviso do período
    já sai quase junto, ele cobre o lembrete."""
    if cfg.remind_before_min <= 0:
        return []
    today, out = now.date(), []
    notice_times = [datetime.combine(today, t, tzinfo=now.tzinfo) for t in (cfg.notify_day, cfg.notify_morning, cfg.notify_afternoon, cfg.notify_evening)]
    for e in service.events_of_day(db, today):
        if not e.start or e.done:
            continue
        start = datetime.combine(today, e.start, tzinfo=now.tzinfo)
        at = start - timedelta(minutes=cfg.remind_before_min)
        if in_quiet_hours(at.time(), cfg.quiet_start, cfg.quiet_end):
            at = datetime.combine(today, cfg.quiet_end, tzinfo=now.tzinfo)
        if at >= start - timedelta(minutes=10):
            continue                                            # sobra menos de 10 min: aviso inútil
        if any(abs((at - n).total_seconds()) / 60 <= cfg.remind_grace_min for n in notice_times):
            continue                                            # o aviso do período já cobre
        late = (now - at).total_seconds() / 60
        if 0 <= late <= cfg.remind_grace_min and now < start:
            left = round((start - now).total_seconds() / 60)
            out.append(Notification(f"remind:{e.id}:{e.day}:{e.start.strftime('%H%M')}",
                                    f"⏰ Daqui a {_faltam(left)}: {e.emoji} {e.title} às {e.start.strftime('%H:%M')}."))
    return out


def plan_notifications(db: Session, now: datetime, cfg: Settings) -> list[Notification]:
    """Avisos fixos do dia: 06:00 resumo do dia inteiro, 06:30 só a manhã, 13:00 só a tarde, 18:00 só a noite, cada um num horário fixo, mais o lembrete
    de cada compromisso com horário. Passou da janela de tolerância? Não manda atrasado."""
    t = now.time().replace(second=0, microsecond=0)
    if in_quiet_hours(t, cfg.quiet_start, cfg.quiet_end):
        return []
    today, out = now.date(), []
    for period, at in (("dia", cfg.notify_day), ("manha", cfg.notify_morning), ("tarde", cfg.notify_afternoon),
                       ("noite", cfg.notify_evening)):
        late = (now - datetime.combine(today, at, tzinfo=now.tzinfo)).total_seconds() / 60
        if 0 <= late <= cfg.notify_grace_min:
            text = day_notice_text(db, today) if period == "dia" else notice_text(db, today, period)
            if text:
                out.append(Notification(f"notice:{today}:{period}", text))
    return out + reminders_due(db, now, cfg)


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
