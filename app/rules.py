"""Regras puras (sem banco): período do dia, conflitos, horários livres."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

PERIODS = ("manha", "tarde", "noite", "qualquer")
PERIOD_LABEL = {"manha": "Manhã", "tarde": "Tarde", "noite": "Noite", "qualquer": "Qualquer hora"}
PERIOD_EMOJI = {"manha": "🌅", "tarde": "🌤️", "noite": "🌙", "qualquer": "☁️"}
DEFAULT_DURATION_MIN = 60


def period_of(start: time | None, hint: str | None = None) -> str:
    """Com horário: 5–11 manhã, 12–17 tarde, resto noite. Sem horário: usa a dica."""
    if start is None:
        return hint if hint in PERIODS else "qualquer"
    if 5 <= start.hour < 12:
        return "manha"
    if 12 <= start.hour < 18:
        return "tarde"
    return "noite"


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def interval(start: time | None, end: time | None) -> tuple[int, int] | None:
    """Intervalo em minutos desde 00:00; None se não tem horário."""
    if start is None:
        return None
    s = _minutes(start)
    e = _minutes(end) if end is not None else s + DEFAULT_DURATION_MIN
    if e <= s:  # fim <= início: assume duração padrão
        e = s + DEFAULT_DURATION_MIN
    return s, min(e, 24 * 60)


def overlaps(a: tuple[time | None, time | None], b: tuple[time | None, time | None]) -> bool:
    ia, ib = interval(*a), interval(*b)
    if ia is None or ib is None:
        return False
    return ia[0] < ib[1] and ib[0] < ia[1]


def find_conflicts(events, start: time | None, end: time | None, ignore_id: int | None = None):
    """Eventos do mesmo dia que se sobrepõem ao horário dado (ignora concluídos)."""
    out = []
    for ev in events:
        if ev.id == ignore_id or ev.done:
            continue
        if overlaps((ev.start, ev.end), (start, end)):
            out.append(ev)
    return out


def free_slots(events, day_start: time = time(8, 0), day_end: time = time(22, 0),
               min_minutes: int = 30) -> list[tuple[time, time]]:
    """Janelas livres entre day_start e day_end, ignorando eventos concluídos."""
    busy = sorted(i for i in (interval(e.start, e.end) for e in events if not e.done) if i)
    cur, limit = _minutes(day_start), _minutes(day_end)
    slots: list[tuple[int, int]] = []
    for s, e in busy:
        if s - cur >= min_minutes:
            slots.append((cur, min(s, limit)))
        cur = max(cur, e)
    if limit - cur >= min_minutes:
        slots.append((cur, limit))
    return [(time(a // 60, a % 60), time(min(b, 1439) // 60, min(b, 1439) % 60)) for a, b in slots if a < limit]


def sort_key(ev):
    return (ev.start is None, ev.start or time(0, 0), ev.id)


def combine(day: date, t: time, tz) -> datetime:
    return datetime.combine(day, t, tzinfo=tz)


def minutes_until(ev_day: date, ev_start: time, now: datetime) -> float:
    return (combine(ev_day, ev_start, now.tzinfo) - now).total_seconds() / 60


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())  # segunda


WEEKDAYS_PT = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def fmt_day_pt(d: date) -> str:
    return f"{WEEKDAYS_PT[d.weekday()]}, {d.day:02d}/{d.month:02d}"


_EMOJI_HINTS = [("banho", "🚿"), ("cama", "🛏️"), ("dente", "🪥"), ("escov", "🪥"), ("almo", "🍽️"), ("jantar", "🍲"),
                ("café", "☕"), ("cafe", "☕"), ("estud", "📚"), ("ler", "📖"), ("leitura", "📖"), ("treino", "🏋️"),
                ("academia", "🏋️"), ("remédio", "💊"), ("remedio", "💊"), ("água", "💧"), ("agua", "💧"),
                ("medit", "🧘"), ("louça", "🍽️"), ("louca", "🍽️"), ("roupa", "👕"), ("dormir", "😴"),
                ("caminh", "🚶"), ("trabalho", "💼"), ("lanche", "🥪")]


def guess_emoji(title: str) -> str:
    t = title.lower()
    for key, emoji in _EMOJI_HINTS:
        if key in t:
            return emoji
    return "✨"
