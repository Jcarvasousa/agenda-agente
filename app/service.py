"""Operações de agenda sobre o banco. Usado pela API REST e pelas ferramentas do agente."""
from __future__ import annotations

from datetime import date, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import rules
from .models import Routine, RoutineCheck, Event, Setting

DEFAULT_EMOJI = "📌"


class NotFound(Exception):
    pass


def event_dict(ev: Event) -> dict:
    return {
        "id": ev.id,
        "title": ev.title,
        "emoji": ev.emoji,
        "day": ev.day.isoformat(),
        "start": ev.start.strftime("%H:%M") if ev.start else None,
        "end": ev.end.strftime("%H:%M") if ev.end else None,
        "period": rules.period_of(ev.start, ev.period_hint),
        "done": ev.done,
        "source": ev.source,
        "notes": ev.notes,
    }


def events_of_day(db: Session, day: date) -> list[Event]:
    rows = db.scalars(select(Event).where(Event.day == day)).all()
    return sorted(rows, key=rules.sort_key)


def get_event(db: Session, event_id: int) -> Event:
    ev = db.get(Event, event_id)
    if ev is None:
        raise NotFound(f"evento {event_id} não existe")
    return ev


def create_event(db: Session, *, title: str, day: date, start: time | None = None,
                 end: time | None = None, emoji: str | None = None,
                 period_hint: str | None = None, notes: str = "",
                 source: str = "user", force: bool = False) -> dict:
    """Cria o evento. Se houver conflito e force=False, NÃO cria e devolve status=conflict."""
    if end is not None and start is None:
        end = None
    if start is not None and end is not None and end <= start:
        raise ValueError("o fim precisa ser depois do início")
    conflicts = rules.find_conflicts(events_of_day(db, day), start, end)
    if conflicts and not force:
        return {"status": "conflict", "conflicts": [event_dict(c) for c in conflicts]}
    ev = Event(title=title.strip(), day=day, start=start, end=end,
               emoji=(emoji or DEFAULT_EMOJI), period_hint=period_hint if start is None else None,
               notes=notes, source=source)
    db.add(ev)
    db.commit()
    return {"status": "created", "event": event_dict(ev),
            "conflicts": [event_dict(c) for c in conflicts]}


def update_event(db: Session, event_id: int, *, changes: dict, clear_time: bool = False) -> dict:
    ev = get_event(db, event_id)
    for key in ("title", "day", "emoji", "period_hint", "notes"):
        if changes.get(key) is not None:
            setattr(ev, key, changes[key])
    if clear_time:
        ev.start = ev.end = None
    else:
        if changes.get("start") is not None:
            ev.start = changes["start"]
        if changes.get("end") is not None:
            ev.end = changes["end"]
    if ev.start is not None and ev.end is not None and ev.end <= ev.start:
        raise ValueError("o fim precisa ser depois do início")
    if ev.start is not None:
        ev.period_hint = None
    db.commit()
    conflicts = rules.find_conflicts(events_of_day(db, ev.day), ev.start, ev.end, ignore_id=ev.id)
    return {"status": "updated", "event": event_dict(ev), "conflicts": [event_dict(c) for c in conflicts]}


def delete_event(db: Session, event_id: int) -> dict:
    ev = get_event(db, event_id)
    info = event_dict(ev)
    db.delete(ev)
    db.commit()
    return {"status": "deleted", "event": info}


def toggle_done(db: Session, event_id: int, done: bool | None = None) -> dict:
    ev = get_event(db, event_id)
    ev.done = (not ev.done) if done is None else done
    db.commit()
    return {"status": "updated", "event": event_dict(ev)}


def day_view(db: Session, day: date) -> dict:
    evs = events_of_day(db, day)
    groups = {p: [] for p in rules.PERIODS}
    for ev in evs:
        groups[rules.period_of(ev.start, ev.period_hint)].append(event_dict(ev))
    rts = routines_of_day(db, day)
    for r, done in rts:
        groups[r.period].append(routine_item(r, day, done))
    for lst in groups.values():                                 # com horário por ordem; sem horário ao final
        lst.sort(key=lambda x: x["start"] or "99:99")
    return {
        "day": day.isoformat(),
        "label": rules.fmt_day_pt(day),
        "periods": [
            {"key": p, "label": rules.PERIOD_LABEL[p], "emoji": rules.PERIOD_EMOJI[p], "events": groups[p]}
            for p in rules.PERIODS if groups[p] or p != "qualquer"
        ],
        "summary": {"total": len(evs) + len(rts),
                    "done": sum(1 for e in evs if e.done) + sum(1 for _, d in rts if d)},
    }


def week_view(db: Session, start: date) -> list[dict]:
    days = [start + timedelta(days=i) for i in range(7)]
    rows = db.scalars(select(Event).where(Event.day >= days[0], Event.day <= days[-1])).all()
    count: dict[date, int] = {}
    for r in rows:
        count[r.day] = count.get(r.day, 0) + 1
    return [{"day": d.isoformat(), "weekday": rules.WEEKDAYS_PT[d.weekday()][:3],
             "number": d.day, "count": count.get(d, 0)} for d in days]


def free_slots_of_day(db: Session, day: date, min_minutes: int = 30) -> list[dict]:
    slots = rules.free_slots(events_of_day(db, day), min_minutes=min_minutes)
    return [{"start": a.strftime("%H:%M"), "end": b.strftime("%H:%M")} for a, b in slots]


# ---- rotina: tarefas fixas por período, sem horário, que voltam todo dia zeradas ----
ROUTINE_PERIODS = ("manha", "tarde", "noite")


def _weekdays(value) -> str:
    raw = "0123456" if value in (None, "") else "".join(sorted(set(str(value))))
    if not raw or any(c not in "0123456" for c in raw):
        raise ValueError("weekdays deve usar dígitos de 0 (segunda) a 6 (domingo)")
    return raw


def _hm(t) -> str | None:
    return t.strftime("%H:%M") if t else None


def _t(value):
    """'HH:MM' (ou time) -> time; vazio -> None."""
    if value in (None, ""):
        return None
    if isinstance(value, time):
        return value
    try:
        h, m = str(value).split(":")[:2]
        return time(int(h), int(m))
    except ValueError:
        raise ValueError("horário deve ser HH:MM")


def routine_dict(r: Routine) -> dict:
    return {"id": r.id, "title": r.title, "emoji": r.emoji, "period": r.period, "weekdays": r.weekdays,
            "every_day": r.weekdays == "0123456", "start": _hm(r.start), "end": _hm(r.end)}


def routine_item(r: Routine, day: date, done: bool) -> dict:
    """Formato de um item de rotina dentro da visão do dia (mesmo desenho dos eventos, sem horário)."""
    return {"id": 100000 + r.id, "rid": r.id, "kind": "routine", "title": r.title, "emoji": r.emoji,
            "day": day.isoformat(), "start": _hm(r.start), "end": _hm(r.end), "period": r.period, "done": done,
            "source": "rotina", "notes": "", "every_day": r.weekdays == "0123456"}


def list_routines(db: Session) -> list[Routine]:
    order = {p: i for i, p in enumerate(ROUTINE_PERIODS)}
    rows = db.scalars(select(Routine).order_by(Routine.position, Routine.id)).all()
    return sorted(rows, key=lambda r: order.get(r.period, 9))


def routines_of_day(db: Session, day: date) -> list[tuple[Routine, bool]]:
    done_ids = set(db.scalars(select(RoutineCheck.routine_id).where(RoutineCheck.day == day)).all())
    return [(r, r.id in done_ids) for r in list_routines(db) if str(day.weekday()) in r.weekdays]


def get_routine(db: Session, routine_id: int) -> Routine:
    r = db.get(Routine, routine_id)
    if r is None:
        raise NotFound(f"rotina {routine_id} não existe")
    return r


def create_routine(db: Session, *, title: str, period: str | None = None, emoji: str | None = None,
                   weekdays=None, start=None, end=None) -> dict:
    title = (title or "").strip()
    if not title:
        raise ValueError("título vazio")
    start, end = _t(start), _t(end)
    if end and not start:
        raise ValueError("informe o início")
    if start and end and end <= start:
        raise ValueError("o fim precisa ser depois do início")
    if start:
        period = rules.period_of(start)           # com horário, o período vem do horário
    if period not in ROUTINE_PERIODS:
        raise ValueError("period deve ser manha, tarde ou noite")
    dup = db.scalar(select(Routine).where(Routine.period == period, Routine.title.ilike(title)))
    if dup:  # pedir duas vezes não duplica
        return {"status": "exists", "routine": routine_dict(dup)}
    pos = len(db.scalars(select(Routine.id).where(Routine.period == period)).all())
    r = Routine(title=title[:120], emoji=(emoji or rules.guess_emoji(title))[:8], period=period,
                weekdays=_weekdays(weekdays), position=pos, start=start, end=end)
    db.add(r)
    db.commit()
    return {"status": "created", "routine": routine_dict(r)}


def update_routine(db: Session, routine_id: int, *, changes: dict) -> dict:
    r = get_routine(db, routine_id)
    if changes.get("title"):
        r.title = changes["title"].strip()[:120]
    if changes.get("emoji"):
        r.emoji = changes["emoji"][:8]
    if "start" in changes or "end" in changes:
        start, end = _t(changes.get("start", _hm(r.start))), _t(changes.get("end", _hm(r.end)))
        if changes.get("clear_time"):
            start = end = None
        if end and not start:
            raise ValueError("informe o início")
        if start and end and end <= start:
            raise ValueError("o fim precisa ser depois do início")
        r.start, r.end = start, end
        if start:
            r.period = rules.period_of(start)
    if changes.get("period") and not r.start:
        if changes["period"] not in ROUTINE_PERIODS:
            raise ValueError("period deve ser manha, tarde ou noite")
        r.period = changes["period"]
    if changes.get("weekdays") is not None:
        r.weekdays = _weekdays(changes["weekdays"])
    db.commit()
    return {"status": "updated", "routine": routine_dict(r)}


def delete_routine(db: Session, routine_id: int) -> dict:
    r = get_routine(db, routine_id)
    info = routine_dict(r)
    for chk in db.scalars(select(RoutineCheck).where(RoutineCheck.routine_id == r.id)).all():
        db.delete(chk)
    db.delete(r)
    db.commit()
    return {"status": "deleted", "routine": info}


def toggle_routine(db: Session, routine_id: int, day: date, done: bool | None = None) -> dict:
    r = get_routine(db, routine_id)
    chk = db.get(RoutineCheck, (r.id, day))
    want = (chk is None) if done is None else done
    if want and chk is None:
        db.add(RoutineCheck(routine_id=r.id, day=day))
    elif not want and chk is not None:
        db.delete(chk)
    db.commit()
    return {"status": "updated", "routine": routine_dict(r), "day": day.isoformat(), "done": want}


# ---- configurações simples (pausa de notificações, dono do Telegram) ----
def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(Setting, key)
    return row.value if row else default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value))
    else:
        row.value = value
    db.commit()
