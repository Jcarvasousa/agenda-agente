from datetime import datetime, time
from zoneinfo import ZoneInfo

from app import service
from app.config import Settings
from app.models import NotificationLog
from app.notifier import in_quiet_hours, plan_notifications, tick
from app.telegram import handle_update

TZ = ZoneInfo("America/Sao_Paulo")
CFG = Settings(database_url="sqlite://", telegram_owner_id="42")


def at(h, m=0, day=12):
    return datetime(2026, 12, day, h, m, tzinfo=TZ)


def add(db, title, day, start=None, **kw):
    from datetime import date
    return service.create_event(db, title=title, day=date(2026, 12, day), start=start, **kw)


def test_quiet_hours_cross_midnight():
    assert in_quiet_hours(time(23, 0), time(22, 0), time(7, 0))
    assert in_quiet_hours(time(3, 0), time(22, 0), time(7, 0))
    assert not in_quiet_hours(time(7, 0), time(22, 0), time(7, 0))
    assert not in_quiet_hours(time(15, 0), time(22, 0), time(7, 0))


def test_reminder_window_and_keys(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Dança", 12, time(19, 0))
        add(db, "Longe", 12, time(21, 0))
        add(db, "Feito", 12, time(18, 55), force=True)
        service.toggle_done(db, 3, True)
        got = plan_notifications(db, at(18, 45), CFG)
        keys = [n.key for n in got]
        assert keys == ["rem:1:2026-12-12:19:00"]            # só o próximo; o distante e o concluído ficam de fora
        assert "em 15 min" in got[0].text


def test_no_notifications_in_quiet_hours(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Cedo", 13, time(5, 45))
        assert plan_notifications(db, at(5, 30, day=13), CFG) == []   # silêncio das 00:00 às 06:00
        add(db, "Banho", 13, time(6, 40), force=True)
        assert [n.key for n in plan_notifications(db, at(6, 20, day=13), CFG)][:1] == ["rem:2:2026-12-13:06:40"]


def test_briefing_only_after_time_and_mentions_conflict(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Reunião", 14, time(9, 0), end=time(10, 0))
        add(db, "Dentista", 14, time(9, 30), force=True)
        assert [n.key for n in plan_notifications(db, at(7, 0, day=14), CFG)] == []   # antes das 07:30
        got = plan_notifications(db, at(7, 40, day=14), CFG)
        assert got[0].key == "brief:2026-12-14"
        assert "se sobrepõem" in got[0].text and "Sugestão" in got[0].text


def test_evening_preview_only_if_tomorrow_has_events(client):
    with client.app_ref.state.session_factory() as db:
        assert plan_notifications(db, at(20, 30), CFG) == []
        add(db, "Mercado", 13, time(10, 0))
        got = plan_notifications(db, at(20, 30), CFG)
        assert [n.key for n in got] == ["prev:2026-12-13"]


def test_tick_sends_once_respects_pause_and_retries_on_failure(client):
    f = client.app_ref.state.session_factory
    with f() as db:
        add(db, "Dança", 12, time(19, 0))
    sent = []
    assert tick(f, CFG, at(18, 45), lambda c, t: sent.append((c, t))) == 1
    assert tick(f, CFG, at(18, 46), lambda c, t: sent.append((c, t))) == 0   # não repete
    assert sent[0][0] == "42"
    with f() as db:
        service.set_setting(db, "paused", "1")
        add(db, "Outro", 12, time(19, 10), force=True)
    assert tick(f, CFG, at(18, 50), lambda c, t: sent.append((c, t))) == 0   # pausado

    with f() as db:
        service.set_setting(db, "paused", "0")

    def boom(c, t):
        raise RuntimeError("rede")
    assert tick(f, CFG, at(18, 55), boom) == 0
    with f() as db:
        assert db.get(NotificationLog, "rem:2:2026-12-12:19:10") is None      # falhou: não fica marcado como enviado
    assert tick(f, CFG, at(18, 56), lambda c, t: sent.append((c, t))) == 1


def test_telegram_schedules_via_agent_and_shows_up_on_that_day(client):
    app = client.app_ref
    app.state.settings = Settings(database_url="sqlite://", telegram_owner_id="42")
    out = []
    send = lambda c, t: out.append(t)
    upd = lambda text, cid=42: {"update_id": 1, "message": {"text": text, "chat": {"id": cid}}}
    handle_update(app, upd("adiciona dança no dia 19 às 19h"), send)
    assert "Dança" in out[-1]
    d = client.get("/api/days/2026-12-19").json()
    ev = [e for p in d["periods"] for e in p["events"]][0]
    assert ev["title"] == "Dança" and ev["source"] == "telegram"
    assert client.get("/api/days/2026-12-18").json()["summary"]["total"] == 0
    handle_update(app, upd("/hoje"), send)
    handle_update(app, upd("oi", cid=99), send)
    assert out[-1] == "Este bot é privado."
    handle_update(app, upd("/pausar"), send)
    with app.state.session_factory() as db:
        assert service.get_setting(db, "paused") == "1"


def test_first_start_claims_bot_when_no_owner_configured(client):
    app = client.app_ref
    out = []
    handle_update(app, {"update_id": 1, "message": {"text": "/start", "chat": {"id": 7}}}, lambda c, t: out.append(t))
    handle_update(app, {"update_id": 2, "message": {"text": "/start", "chat": {"id": 8}}}, lambda c, t: out.append(t))
    assert "agente de agenda" in out[0] and out[1] == "Este bot é privado."
