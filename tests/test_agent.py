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
