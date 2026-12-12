"""Interpretação simples de datas/horas em português (usada pelo modo demo/FakeLLM).
O modelo real recebe a data de hoje no prompt e devolve datas ISO; o código valida de novo."""
from __future__ import annotations

import re
from datetime import date, time, timedelta

_FOLD = str.maketrans("áàâãäéèêëíìîïóòôõöúùûüçÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ", "aaaaaeeeeiiiiooooouuuucAAAAAEEEEIIIIOOOOOUUUUC")
WEEKDAYS = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}


def fold(text: str) -> str:
    """minúsculas e sem acentos, mantendo o mesmo comprimento (posições batem com o original)."""
    return text.translate(_FOLD).lower()


def _next_day_of_month(n: int, today: date) -> date | None:
    y, m = today.year, today.month
    for _ in range(14):
        try:
            cand = date(y, m, n)
            if cand >= today:
                return cand
        except ValueError:
            pass
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return None


def find_day(folded: str, today: date) -> tuple[date, tuple[int, int]] | None:
    """Devolve (data, (ini, fim)) da expressão de data encontrada."""
    for pat, delta in ((r"depois de amanha", 2), (r"amanha", 1), (r"hoje", 0)):
        m = re.search(pat, folded)
        if m:
            return today + timedelta(days=delta), m.span()
    m = re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?!\d)", folded)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else today.year
        if y < 100:
            y += 2000
        try:
            cand = date(y, mo, d)
            if not m.group(3) and cand < today:
                cand = date(y + 1, mo, d)
            return cand, m.span()
        except ValueError:
            return None
    m = re.search(r"\bdia\s+(\d{1,2})\b(?!\s*/)", folded)
    if m:
        cand = _next_day_of_month(int(m.group(1)), today)
        if cand:
            return cand, m.span()
    for name, wd in WEEKDAYS.items():
        m = re.search(rf"\b{name}(?:-feira)?(?:\s+que\s+vem)?\b", folded)
        if m:
            ahead = (wd - today.weekday()) % 7 or 7
            return today + timedelta(days=ahead), m.span()
    return None


def find_times(folded: str) -> list[tuple[time, tuple[int, int]]]:
    out = []
    pats = [
        r"(?<![\d/])(\d{1,2})\s*:\s*(\d{2})(?!\d)",
        r"(?<![\d/])(\d{1,2})\s*h\s*(\d{2})?(?![a-z])",
        r"(?<![\d/])(\d{1,2})\s*horas?\b()",
        r"\bas\s+(\d{1,2})(?![\d/:h])()",
    ]
    taken: list[tuple[int, int]] = []
    for pat in pats:
        for m in re.finditer(pat, folded):
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue
            h = int(m.group(1))
            mi = int(m.group(2)) if m.group(2) else 0
            if h > 23 or mi > 59:
                continue
            taken.append(m.span())
            out.append((time(h, mi), m.span()))
    return sorted(out, key=lambda x: x[1][0])


def find_period(folded: str) -> tuple[str, tuple[int, int]] | None:
    for pat, key in ((r"(?:de|da|pela|na|a)\s+manha", "manha"), (r"(?:de|da|pela|na|a)\s+tarde", "tarde"),
                     (r"(?:de|da|pela|na|a)\s+noite", "noite")):
        m = re.search(pat, folded)
        if m:
            return key, m.span()
    return None


def adjust_by_period(t: time, period: str | None) -> time:
    if period in ("tarde", "noite") and t.hour < 12:
        return time(t.hour + 12, t.minute)
    return t
