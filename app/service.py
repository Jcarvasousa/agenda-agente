"""Operações de agenda sobre o banco. Usado pela API REST e pelas ferramentas do agente."""
from __future__ import annotations

from datetime import date, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import rules
from .models import Event, Setting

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
    done = sum(1 for e in evs if e.done)
    return {
        "day": day.isoformat(),
        "label": rules.fmt_day_pt(day),
        "periods": [
            {"key": p, "label": rules.PERIOD_LABEL[p], "emoji": rules.PERIOD_EMOJI[p], "events": groups[p]}
            for p in rules.PERIODS if groups[p] or p != "qualquer"
        ],
        "summary": {"total": len(evs), "done": done},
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
