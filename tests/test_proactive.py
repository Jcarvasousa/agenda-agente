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


def seed_day(db):
    add(db, "Corrida", 12, time(7, 0))
    add(db, "Conta de luz", 12, None, period_hint="qualquer")
    add(db, "Almoço", 12, time(12, 30))
    add(db, "Culto", 12, time(19, 30))


def test_fixed_notices_day_summary_then_period_only(client):
    with client.app_ref.state.session_factory() as db:
        seed_day(db)
        add(db, "Estudar", 12, time(10, 0))
        d = plan_notifications(db, at(6, 0), CFG)
        assert [n.key for n in d] == ["notice:2026-12-12:dia"]
        for tt in ("Corrida", "Conta de luz", "Almoço", "Culto", "Estudar"):
            assert tt in d[0].text                           # 06:00: o dia inteiro
        m = [n for n in plan_notifications(db, at(6, 30), CFG) if n.key.endswith(":manha")]   # (o do dia segue na tolerância, mas já foi enviado)
        assert len(m) == 1
        assert "Corrida" in m[0].text and "Conta de luz" in m[0].text and "Almoço" not in m[0].text
        assert "Mais tarde" not in m[0].text
        assert plan_notifications(db, at(9, 30), CFG) == []      # nada de lembrete "30 min antes"
        assert plan_notifications(db, at(10, 0), CFG) == []
        t = plan_notifications(db, at(13, 0), CFG)
        assert [n.key for n in t] == ["notice:2026-12-12:tarde"] and "Almoço" in t[0].text and "Corrida" not in t[0].text
        n = plan_notifications(db, at(18, 0), CFG)
        assert [x.key for x in n] == ["notice:2026-12-12:noite"] and "Culto" in n[0].text


def test_notice_not_sent_late(client):
    with client.app_ref.state.session_factory() as db:
        seed_day(db)
        assert plan_notifications(db, at(6, 45), CFG)            # dentro da tolerância (60 min)
        assert plan_notifications(db, at(7, 45), CFG) == []      # servidor voltou tarde: não manda aviso velho
        assert not [n for n in plan_notifications(db, at(5, 50), CFG) if n.key.startswith("notice")]   # antes do horário


def test_past_tasks_never_come_back_and_time_does_not_complete_them(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Ontem não fiz", 11, time(10, 0))
        r = add(db, "Corrida", 12, time(7, 0))
        add(db, "Estudar", 12, time(8, 0))
        service.toggle_done(db, r["event"]["id"], True)
        got = plan_notifications(db, at(6, 20), CFG)
        assert "Estudar" in got[0].text
        assert "Corrida" not in got[0].text                      # concluída não é avisada
        assert "Ontem" not in got[0].text                        # tarefa passada é tarefa passada
        for h in (13, 18):
            assert all("Ontem" not in n.text for n in plan_notifications(db, at(h, 0), CFG))
        from datetime import date
        assert service.events_of_day(db, date(2026, 12, 11))[0].done is False   # passar do horário não conclui


def test_empty_periods_still_notify_as_free(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Culto", 12, time(19, 30))
        d = plan_notifications(db, at(6, 0), CFG)
        assert len(d) == 1 and "Culto" in d[0].text and "Noite" in d[0].text and "Manhã" not in d[0].text
        m = [n for n in plan_notifications(db, at(6, 30), CFG) if n.key.endswith(":manha")]
        assert len(m) == 1 and "manhã está livre" in m[0].text and "Mais tarde" not in m[0].text
        t = plan_notifications(db, at(13, 0), CFG)
        assert len(t) == 1 and "tarde está livre" in t[0].text
        assert "Culto" in plan_notifications(db, at(18, 0), CFG)[0].text


def test_day_summary_when_nothing_planned(client):
    with client.app_ref.state.session_factory() as db:
        d = plan_notifications(db, at(6, 0), CFG)
        assert len(d) == 1 and "dia está livre" in d[0].text


def test_period_all_done_says_nothing_pending(client):
    with client.app_ref.state.session_factory() as db:
        r = add(db, "Almoço", 12, time(12, 30))
        service.toggle_done(db, r["event"]["id"], True)
        t = plan_notifications(db, at(13, 0), CFG)
        assert len(t) == 1 and "tudo feito" in t[0].text


def test_evening_notice_previews_tomorrow_in_the_same_message(client):
    with client.app_ref.state.session_factory() as db:
        base = plan_notifications(db, at(18, 0), CFG)
        assert len(base) == 1 and "noite está livre" in base[0].text and "Amanhã" not in base[0].text
        add(db, "Mercado", 13, time(10, 0))
        got = plan_notifications(db, at(18, 0), CFG)
        assert len(got) == 1 and "Amanhã" in got[0].text and "Mercado" in got[0].text


def test_conflict_warning_inside_notice(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Reunião", 14, time(9, 0), end=time(10, 0))
        add(db, "Dentista", 14, time(9, 30), force=True)
        got = plan_notifications(db, at(6, 20, day=14), CFG)
        assert "se sobrepõem" in got[0].text and "Sugestão" in got[0].text


def test_tick_sends_once_respects_pause_and_retries_on_failure(client):
    f = client.app_ref.state.session_factory
    with f() as db:
        add(db, "Almoço", 12, time(12, 30))
    sent = []
    assert tick(f, CFG, at(13, 0), lambda c, t: sent.append((c, t))) == 1
    assert tick(f, CFG, at(13, 1), lambda c, t: sent.append((c, t))) == 0   # não repete
    assert sent[0][0] == "42"
    with f() as db:
        service.set_setting(db, "paused", "1")
        add(db, "Culto", 12, time(19, 30))
    assert tick(f, CFG, at(18, 5), lambda c, t: sent.append((c, t))) == 0    # pausado

    with f() as db:
        service.set_setting(db, "paused", "0")

    def boom(c, t):
        raise RuntimeError("rede")
    assert tick(f, CFG, at(18, 10), boom) == 0
    with f() as db:
        assert db.get(NotificationLog, "notice:2026-12-12:noite") is None     # falhou: não fica marcado como enviado
    assert tick(f, CFG, at(18, 11), lambda c, t: sent.append((c, t))) == 1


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
    assert "agente pessoal" in out[0] and out[1] == "Este bot é privado."


def test_quiet_hours_block_notices(client):
    cfg = Settings(database_url="sqlite://", notify_morning=time(3, 0))   # horário dentro do silêncio 00–06
    with client.app_ref.state.session_factory() as db:
        add(db, "Cedo", 13, time(5, 0))
        assert plan_notifications(db, at(3, 0, day=13), cfg) == []


def test_ack_imediato_por_tipo_de_pedido():
    from app.telegram import ack_for
    assert ack_for("Adicione dança amanhã às 19h").startswith("Anotando")
    assert ack_for("apaga o dentista").startswith("Apagando")
    assert ack_for("o que tenho amanhã?").startswith("Deixa eu ver")


def test_erro_do_telegram_nao_vaza_o_token():
    from app.telegram import TelegramClient, _safe
    c = TelegramClient("123:SEGREDO")
    msg = _safe(RuntimeError("falhou em https://api.telegram.org/bot123:SEGREDO/getUpdates"), c)
    assert "SEGREDO" not in msg and "<token>" in msg


def test_reminder_90_min_before_timed_events_only(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Filme", 12, time(19, 0), emoji="🎬")
        add(db, "Corrida", 12, time(9, 0))
        service.create_routine(db, title="Tomar banho", period="tarde")
        add(db, "Estudar", 12, None, period_hint="tarde")             # sem horário: nunca tem lembrete
        assert plan_notifications(db, at(17, 29), CFG) == []             # cedo demais
        r = plan_notifications(db, at(17, 30), CFG)
        assert len(r) == 1 and r[0].text == "⏰ Daqui a 1h30: 🎬 Filme às 19:00."
        assert r[0].key.startswith("remind:")
        assert len(plan_notifications(db, at(17, 44), CFG)) == 1        # dentro da tolerância
        assert plan_notifications(db, at(17, 46), CFG) == []            # atrasado demais: não manda


def test_no_late_reminder_for_event_created_last_minute_and_done_events(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Academia", 12, time(18, 30))                           # criada agora, faltando 30 min
        assert [n for n in plan_notifications(db, at(18, 0), CFG) if n.key.startswith("remind")] == []
        f = add(db, "Filme", 12, time(21, 0))
        service.toggle_done(db, f["event"]["id"], True)
        assert plan_notifications(db, at(19, 30), CFG) == []            # concluído: sem lembrete


def test_reminder_sent_once_and_can_be_turned_off(client):
    from dataclasses import replace
    with client.app_ref.state.session_factory() as db:
        add(db, "Filme", 12, time(19, 0))
    sent = []
    sf = client.app_ref.state.session_factory
    assert tick(sf, CFG, at(17, 30), lambda c, t: sent.append(t)) == 1
    assert tick(sf, CFG, at(17, 31), lambda c, t: sent.append(t)) == 0   # nunca duplica
    off = replace(CFG, remind_before_min=0)
    with sf() as db:
        assert plan_notifications(db, at(17, 30), off) == []


def test_reminder_in_quiet_hours_moves_to_end_of_silence(client):
    with client.app_ref.state.session_factory() as db:
        add(db, "Consulta", 12, time(7, 10))                            # lembrete cairia às 05:40 (silêncio)
        assert plan_notifications(db, at(5, 40), CFG) == []
        r = plan_notifications(db, at(6, 0), CFG)
        keys = [n.key for n in r]
        assert "notice:2026-12-12:dia" in keys and "Consulta" in r[0].text   # o resumo das 06:00 já cobre o lembrete
        assert not [k for k in keys if k.startswith("remind")]
