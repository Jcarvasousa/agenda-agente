from datetime import date, time
from types import SimpleNamespace as E

from app import rules
from app.agent.ptdates import find_day, find_times, fold


def ev(i, s, e=None, done=False):
    return E(id=i, start=s, end=e, done=done)


def test_period_of():
    assert rules.period_of(time(5, 0)) == "manha"
    assert rules.period_of(time(11, 59)) == "manha"
    assert rules.period_of(time(12, 0)) == "tarde"
    assert rules.period_of(time(17, 59)) == "tarde"
    assert rules.period_of(time(18, 0)) == "noite"
    assert rules.period_of(time(2, 0)) == "noite"
    assert rules.period_of(None, "tarde") == "tarde"
    assert rules.period_of(None) == "qualquer"


def test_conflicts_use_default_duration_and_ignore_done():
    a = [ev(1, time(10, 0)), ev(2, time(12, 0), time(13, 0)), ev(3, time(14, 0), done=True)]
    assert [c.id for c in rules.find_conflicts(a, time(10, 30), None)] == [1]
    assert rules.find_conflicts(a, time(11, 0), None) == []  # 10:00–11:00 termina às 11:00
    assert rules.find_conflicts(a, time(14, 0), None) == []  # concluído não conflita
    assert rules.find_conflicts(a, None, None) == []          # sem horário nunca conflita
    assert rules.find_conflicts(a, time(10, 30), None, ignore_id=1) == []


def test_free_slots():
    a = [ev(1, time(9, 0), time(10, 0)), ev(2, time(12, 0), time(13, 0))]
    slots = rules.free_slots(a, time(8, 0), time(14, 0))
    assert slots == [(time(8, 0), time(9, 0)), (time(10, 0), time(12, 0)), (time(13, 0), time(14, 0))]


def test_pt_dates():
    today = date(2026, 12, 12)  # sábado
    assert find_day("dia 19", today)[0] == date(2026, 12, 19)
    assert find_day("dia 5", today)[0] == date(2027, 1, 5)       # já passou: próximo mês
    assert find_day("amanha", today)[0] == date(2026, 12, 13)
    assert find_day("depois de amanha", today)[0] == date(2026, 12, 14)
    assert find_day("sexta", today)[0] == date(2026, 12, 18)
    assert find_day("sabado", today)[0] == date(2026, 12, 19)    # mesmo dia da semana: semana que vem
    assert find_day("25/12", today)[0] == date(2026, 12, 25)
    assert find_day("sem data", today) is None


def test_pt_times():
    assert [t for t, _ in find_times(fold("às 19h"))] == [time(19, 0)]
    assert [t for t, _ in find_times("19:30")] == [time(19, 30)]
    assert [t for t, _ in find_times("das 14h as 15h30")] == [time(14, 0), time(15, 30)]
    assert find_times("dia 19/12") == []
