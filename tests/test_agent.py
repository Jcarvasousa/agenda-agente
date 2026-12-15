import json

import httpx

from app.agent.llm import AnthropicLLM, OpenAICompatLLM
from app.agent.tools import TOOLS


def chat(c, text):
    return c.post("/api/agent/chat", json={"message": text}).json()


def titles(c, day):
    return [e["title"] for p in c.get(f"/api/days/{day}").json()["periods"] for e in p["events"]]


def test_agent_adds_event_on_the_right_day(client):
    r = chat(client, "adiciona dança no dia 19 às 19h")
    assert r["changed"] and "Dança" in r["reply"]
    assert titles(client, "2026-12-19") == ["Dança"]
    assert titles(client, "2026-12-18") == [] and titles(client, "2026-12-20") == []
    ev = client.get("/api/days/2026-12-19").json()["periods"][2]["events"][0]
    assert ev["source"] == "agente" and ev["emoji"] == "💃"


def test_agent_conflict_asks_then_forces(client):
    chat(client, "adiciona dança dia 19 às 19h")
    r = chat(client, "adiciona dentista dia 19 às 19:30")
    assert not r["changed"] and "mesmo assim" in r["reply"]
    assert titles(client, "2026-12-19") == ["Dança"]            # não criou sem confirmação
    r = chat(client, "marca mesmo assim")
    assert r["changed"] and sorted(titles(client, "2026-12-19")) == ["Dança", "Dentista"]


def test_agent_delete_goes_through_list_first(client):
    chat(client, "adiciona dança dia 19 às 19h")
    chat(client, "adiciona mercado dia 19 de manhã")
    r = chat(client, "apaga a dança do dia 19")
    assert [a["tool"] for a in r["actions"]] == ["list_events", "delete_event"]
    assert titles(client, "2026-12-19") == ["Mercado"]


def test_agent_asks_when_date_missing(client):
    r = chat(client, "adiciona dança")
    assert r["actions"] == [] and "dia" in r["reply"].lower()


def test_code_rejects_past_dates_even_if_model_asks(client):
    from app.agent.tools import execute_tool
    from datetime import date
    with client.app_ref.state.session_factory() as db:
        res = execute_tool(db, "add_event", {"title": "X", "day": "2026-12-01"}, today=date(2026, 12, 12))
        assert res["status"] == "error" and "passou" in res["message"]
        res = execute_tool(db, "add_event", {"title": "X", "day": "19/12"}, today=date(2026, 12, 12))
        assert res["status"] == "error"


def _msgs():
    return [{"role": "user", "content": "oi"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "t1", "name": "list_events", "args": {"day": "2026-12-19"}}]},
            {"role": "tool", "tool_call_id": "t1", "name": "list_events", "content": '{"status":"ok","events":[]}'}]


def test_openai_adapter_roundtrip():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "add_event", "arguments": '{"title":"A","day":"2026-12-19"}'}}]}}]})

    llm = OpenAICompatLLM("k", "m", "https://x/v1", client=httpx.Client(transport=httpx.MockTransport(handler)))
    out = llm.complete("sys", _msgs(), TOOLS)
    assert out.tool_calls[0].name == "add_event" and out.tool_calls[0].args["day"] == "2026-12-19"
    assert seen["auth"] == "Bearer k"
    roles = [m["role"] for m in seen["body"]["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert seen["body"]["messages"][2]["tool_calls"][0]["function"]["arguments"] == '{"day": "2026-12-19"}'


def test_anthropic_adapter_roundtrip():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        seen["key"] = req.headers["x-api-key"]
        seen["ver"] = req.headers["anthropic-version"]
        return httpx.Response(200, json={"content": [{"type": "text", "text": "ok"},
                                                    {"type": "tool_use", "id": "u1", "name": "list_events", "input": {"day": "2026-12-19"}}]})

    llm = AnthropicLLM("k", "m", client=httpx.Client(transport=httpx.MockTransport(handler)))
    out = llm.complete("sys", _msgs(), TOOLS)
    assert out.text == "ok" and out.tool_calls[0].args == {"day": "2026-12-19"}
    assert seen["key"] == "k" and seen["ver"] == "2023-06-01" and seen["body"]["system"] == "sys"
    m = seen["body"]["messages"]
    assert m[1]["content"][0]["type"] == "tool_use"
    assert m[2]["role"] == "user" and m[2]["content"][0]["type"] == "tool_result"
    assert "input_schema" in seen["body"]["tools"][0]


def test_llm_error_is_friendly(client):
    from app.agent.llm import LLMError
    class Boom:
        def complete(self, *a):
            raise LLMError("500")
    client.app_ref.state.llm = Boom()
    r = chat(client, "oi")
    assert "Não consegui" in r["reply"]


def test_gemini_provider_echoes_extra_content_and_reasoning(client):
    from app.agent.llm import make_llm
    from app.config import Settings
    seen = []

    def handler(req: httpx.Request):
        seen.append((str(req.url), json.loads(req.content)))
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "", "type": "function", "extra_content": {"google": {"thought_signature": "SIG"}},
             "function": {"name": "list_events", "arguments": '{"day":"2026-12-19"}'}}]}}]})

    llm = make_llm(Settings(llm_provider="gemini", llm_api_key="k", llm_model="m", llm_reasoning="low"))
    assert llm.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    llm.client = httpx.Client(transport=httpx.MockTransport(handler))
    out = llm.complete("sys", [{"role": "user", "content": "oi"}], TOOLS)
    call = out.tool_calls[0]
    assert call.id == "call_0" and call.extra == {"google": {"thought_signature": "SIG"}}   # id vazio ganha um id
    hist = [{"role": "user", "content": "oi"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": call.id, "name": call.name, "args": call.args, "extra": call.extra}]},
            {"role": "tool", "tool_call_id": call.id, "name": call.name, "content": "{}"}]
    llm.complete("sys", hist, TOOLS)
    url, body = seen[1]
    assert url.endswith("/chat/completions") and body["reasoning_effort"] == "low"
    assert body["messages"][2]["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "SIG"}}


def test_missing_key_falls_back_to_demo_and_gemini_has_default_model(client):
    from app.agent.fake import FakeLLM
    from app.agent.llm import make_llm
    from app.config import Settings
    assert isinstance(make_llm(Settings(llm_provider="gemini")), FakeLLM)        # sem chave: não derruba o deploy
    llm = make_llm(Settings(llm_provider="gemini", llm_api_key="k"))
    assert llm.model == "gemini-flash-latest"
    assert client.get("/api/config").json()["demo"] is True


def test_plain_remove_markdown():
    from app.agent.loop import plain
    assert plain("Pronto! Adicionei **Dança** para amanhã.") == "Pronto! Adicionei Dança para amanhã."
    assert plain("* um\n* dois") == "• um\n• dois"


def test_gemini_503_tenta_de_novo_e_usa_modelo_reserva():
    import httpx
    from app.agent.llm import OpenAICompatLLM
    seen = []

    def handler(req):
        import json as _j
        model = _j.loads(req.content)["model"]
        seen.append(model)
        if model == "principal":
            return httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    llm = OpenAICompatLLM("k", "principal", "http://x", client=httpx.Client(transport=httpx.MockTransport(handler)),
                          fallback_model="reserva", sleep=lambda s: None)
    reply = llm.complete("sys", [{"role": "user", "content": "oi"}], [])
    assert reply.text == "ok"
    assert seen == ["principal", "principal", "principal", "reserva"]


def test_erro_503_vira_mensagem_amigavel():
    from app.agent.llm import LLMError
    from app.agent.loop import run_agent
    from tests.conftest import NOW

    class Busy:
        def complete(self, *a, **k):
            raise LLMError("LLM 503: UNAVAILABLE")

    import datetime as dt
    reply, _ = run_agent(None, Busy(), [], "oi", NOW, "America/Sao_Paulo")
    assert "sobrecarregado" in reply and "503" not in reply


def test_timeout_vai_direto_ao_modelo_reserva():
    import httpx
    from app.agent.llm import OpenAICompatLLM
    calls = []

    class C:
        def post(self, url, json=None, headers=None):
            calls.append(json["model"])
            if json["model"] == "lento":
                raise httpx.ReadTimeout("timeout")
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok", "tool_calls": None}}]})

    llm = OpenAICompatLLM(api_key="k", model="lento", base_url="http://x", fallback_model="rapido", client=C())
    assert llm.complete("s", [{"role": "user", "content": "oi"}], []).text == "ok"
    assert calls == ["lento", "rapido"]


def test_list_events_inclui_rotinas_do_dia(db):
    from datetime import date
    from app import service
    from app.agent.tools import execute_tool
    service.create_routine(db, title="Academia", period="noite")
    r = execute_tool(db, "list_events", {"day": "2026-12-15"}, today=date(2026, 12, 14))
    assert r["events"] == [] and [x["title"] for x in r["routines"]] == ["Academia"]
