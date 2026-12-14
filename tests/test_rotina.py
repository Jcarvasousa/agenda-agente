"""Rotina: tarefas fixas por período, sem horário, que voltam zeradas todo dia."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import service
from app.agent.llm import LLMReply, ToolCall
from app.agent.loop import run_agent
from app.config import Settings
from app.notifier import notice_text, plan_notifications

TZ = ZoneInfo("America/Sao_Paulo")
CFG = Settings(database_url="sqlite://", telegram_owner_id="42")


def day_titles(c, day):
    out = {}
    for p in c.get(f"/api/days/{day}").json()["periods"]:
        out[p["key"]] = [e["title"] for e in p["events"]]
    return out


def mk(c, title, period, **kw):
    return c.post("/api/routines", json={"title": title, "period": period, **kw})


def test_rotina_aparece_em_todos_os_dias_no_periodo_certo(client):
    assert mk(client, "Tomar banho", "manha").status_code == 201
    mk(client, "Almoço", "tarde")
    mk(client, "Estudar", "noite")
    for d in ("2026-12-12", "2026-12-13", "2026-12-25"):
        t = day_titles(client, d)
        assert t["manha"] == ["Tomar banho"] and t["tarde"] == ["Almoço"] and t["noite"] == ["Estudar"]


def test_marcar_feita_vale_so_para_aquele_dia(client):
    rid = mk(client, "Arrumar a cama", "manha").json()["routine"]["id"]
    assert client.post(f"/api/routines/{rid}/toggle?day=2026-12-12").json()["done"] is True
    d12 = client.get("/api/days/2026-12-12").json()["periods"][0]["events"][0]
    d13 = client.get("/api/days/2026-12-13").json()["periods"][0]["events"][0]
    assert d12["done"] is True and d12["kind"] == "routine" and d13["done"] is False   # amanhã volta zerada
    assert client.post(f"/api/routines/{rid}/toggle?day=2026-12-12").json()["done"] is False


def test_dias_da_semana_e_sem_duplicar(client):
    mk(client, "Treino", "manha", weekdays="0")                  # só segunda
    assert day_titles(client, "2026-12-14")["manha"] == ["Treino"]  # segunda
    assert day_titles(client, "2026-12-12")["manha"] == []          # sábado
    a = mk(client, "Treino", "manha", weekdays="0").json()
    assert a["status"] == "exists" and len(client.get("/api/routines").json()["routines"]) == 1


def test_apagar_rotina_some_de_todos_os_dias(client):
    rid = mk(client, "Meditar", "noite").json()["routine"]["id"]
    client.post(f"/api/routines/{rid}/toggle?day=2026-12-12")
    assert client.delete(f"/api/routines/{rid}").json()["status"] == "deleted"
    assert day_titles(client, "2026-12-12")["noite"] == []
    assert client.delete(f"/api/routines/{rid}").status_code == 404


def test_validacoes(client):
    assert mk(client, "X", "madrugada").status_code == 422
    assert mk(client, "X", "manha", weekdays="9").status_code == 422
    assert client.post("/api/routines/999/toggle?day=2026-12-12").status_code == 404


def test_emoji_automatico(client):
    r = mk(client, "Tomar banho", "manha").json()["routine"]
    assert r["emoji"] == "🚿"


def test_aviso_lista_rotina_pendente_so_de_hoje(client):
    with client.app_ref.state.session_factory() as db:
        a = service.create_routine(db, title="Tomar banho", period="manha")["routine"]["id"]
        service.create_routine(db, title="Arrumar a cama", period="manha")
        service.toggle_routine(db, a, date(2026, 12, 12))        # banho já feito hoje
        text = notice_text(db, date(2026, 12, 12), "manha")
        assert "Arrumar a cama" in text and "Tomar banho" not in text
        # só rotina, sem nenhum evento: o aviso sai mesmo assim
        n = plan_notifications(db, datetime(2026, 12, 12, 6, 30, tzinfo=TZ), CFG)
        assert [x.key for x in n] == ["notice:2026-12-12:dia", "notice:2026-12-12:manha"]
        assert "Arrumar a cama" in n[0].text and "Tomar banho" not in n[0].text


def test_rotina_feita_avisa_que_nao_ha_pendencia(client):
    with client.app_ref.state.session_factory() as db:
        r = service.create_routine(db, title="Almoço", period="tarde")["routine"]["id"]
        service.toggle_routine(db, r, date(2026, 12, 12))
        text = notice_text(db, date(2026, 12, 12), "tarde")
        assert "Almoço" not in text and "tudo feito" in text


class Scripted:
    def __init__(self, calls):
        self.calls = calls

    def complete(self, system, messages, tools):
        return LLMReply(text="", tool_calls=self.calls)


def test_agente_cria_rotina_e_confirma_na_hora(client):
    with client.app_ref.state.session_factory() as db:
        llm = Scripted([ToolCall("1", "add_routine", {"title": "Tomar banho", "period": "manha"})])
        reply, actions = run_agent(db, llm, [], "toda manhã tomar banho", datetime(2026, 12, 12, 18, 45, tzinfo=TZ),
                                   "America/Sao_Paulo")
        assert "Tomar banho" in reply and "de manhã" in reply and "todo dia" in reply
        assert actions[0]["write"] is True
    assert day_titles(client, "2026-12-13")["manha"] == ["Tomar banho"]


def test_rotina_com_horario_mostra_hora_e_ordena_no_periodo(client):
    mk(client, "Arrumar a cama", "manha")
    r = client.post("/api/routines", json={"title": "Acordar", "start": "05:30"})
    assert r.status_code == 201 and r.json()["routine"]["period"] == "manha"
    client.post("/api/routines", json={"title": "Almoço", "start": "12:00", "end": "13:00"})
    client.post("/api/routines", json={"title": "Café", "start": "14:30", "end": "14:40"})
    d = client.get("/api/days/2026-12-14").json()
    by = {p["key"]: p["events"] for p in d["periods"]}
    assert [e["title"] for e in by["manha"]] == ["Acordar", "Arrumar a cama"]   # com horário primeiro
    assert by["manha"][0]["start"] == "05:30"
    assert [(e["title"], e["start"], e["end"]) for e in by["tarde"]] == [("Almoço", "12:00", "13:00"), ("Café", "14:30", "14:40")]


def test_rotina_horario_validacoes_e_edicao(client):
    assert client.post("/api/routines", json={"title": "X", "start": "10:00", "end": "09:00"}).status_code == 422
    assert client.post("/api/routines", json={"title": "Y"}).status_code == 422
    rid = client.post("/api/routines", json={"title": "Treino", "start": "18:00", "end": "19:30"}).json()["routine"]["id"]
    assert client.patch(f"/api/routines/{rid}", json={"title": "Academia"}).json()["routine"]["start"] == "18:00"
    r = client.patch(f"/api/routines/{rid}", json={"clear_time": True, "start": None, "end": None, "period": "noite"}).json()["routine"]
    assert r["start"] is None and r["period"] == "noite"


def test_ensure_columns_em_tabela_antiga():
    from sqlalchemy import create_engine, text, inspect
    from app.db import ensure_columns
    e = create_engine("sqlite://")
    with e.begin() as c:
        c.execute(text("CREATE TABLE routines (id INTEGER PRIMARY KEY, title TEXT)"))
    ensure_columns(e)
    assert {"start", "end"} <= {c["name"] for c in inspect(e).get_columns("routines")}
