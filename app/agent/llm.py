"""Adaptadores de LLM. Formato neutro de mensagens:
  {"role":"user","content":str}
  {"role":"assistant","content":str,"tool_calls":[{"id","name","args"}]}
  {"role":"tool","tool_call_id","name","content":str(json)}
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, replace

import httpx


class LLMError(RuntimeError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict
    extra: dict | None = None  # ex.: thought signature do Gemini; precisa voltar na próxima chamada


@dataclass
class LLMReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class OpenAICompatLLM:
    """Qualquer API compatível com /chat/completions (OpenAI, Groq, OpenRouter, Gemini-compat...)."""

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.openai.com/v1",
                 client: httpx.Client | None = None, reasoning_effort: str = "",
                 fallback_model: str = "", sleep=time.sleep):
        self.api_key, self.model, self.reasoning_effort = api_key, model, reasoning_effort
        self.fallback_model, self._sleep = fallback_model, sleep
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=45)

    def _messages(self, system, messages):
        out = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                calls = []
                for c in m["tool_calls"]:
                    d = {"id": c["id"], "type": "function",
                         "function": {"name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}}
                    if c.get("extra"):
                        d["extra_content"] = c["extra"]
                    calls.append(d)
                out.append({"role": "assistant", "content": m.get("content") or None, "tool_calls": calls})
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    RETRY_STATUS = (429, 500, 502, 503, 504)

    def _post_once(self, body):
        try:
            return self.client.post(f"{self.base_url}/chat/completions", json=body,
                                    headers={"Authorization": f"Bearer {self.api_key}"})
        except httpx.HTTPError as e:
            raise LLMError(f"rede: {type(e).__name__} {e}")

    def _post_with_retry(self, body):
        """Picos de demanda (503/429) são comuns no plano grátis: tenta de novo e, se preciso, usa o modelo reserva.
        Timeout/queda de rede não adianta repetir no mesmo modelo lento: vai direto ao reserva."""
        r = None
        can_fallback = bool(self.fallback_model) and self.fallback_model != body["model"]
        failed_net = False
        for attempt in range(3):
            try:
                r = self._post_once(body)
            except LLMError as e:
                if not can_fallback:
                    raise
                print(f"llm: {self.model} sem resposta ({str(e)[:60]})", flush=True)
                failed_net = True
                break
            if r.status_code not in self.RETRY_STATUS:
                return r
            print(f"llm: {self.model} respondeu {r.status_code} (tentativa {attempt + 1}/3)", flush=True)
            if attempt < 2:
                self._sleep(1.5 * (attempt + 1))
        if can_fallback:
            print(f"llm: usando modelo reserva {self.fallback_model}", flush=True)
            r2 = self._post_once({**body, "model": self.fallback_model})
            if r2.status_code == 200 or failed_net:
                return r2
        return r

    def complete(self, system, messages, tools) -> LLMReply:
        body = {"model": self.model, "messages": self._messages(system, messages),
                "tools": [{"type": "function", "function": t} for t in tools]}
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        r = self._post_with_retry(body)
        if r.status_code != 200:
            raise LLMError(f"LLM {r.status_code}: {r.text[:200]}")
        try:
            msg = r.json()["choices"][0]["message"]
        except (KeyError, IndexError, ValueError, TypeError):
            raise LLMError(f"resposta inesperada: {r.text[:200]}")
        calls = []
        for i, c in enumerate(msg.get("tool_calls") or []):
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(c.get("id") or f"call_{i}", c["function"]["name"], args, c.get("extra_content")))
        return LLMReply(text=msg.get("content") or "", tool_calls=calls)


class AnthropicLLM:
    def __init__(self, api_key: str, model: str, base_url: str = "https://api.anthropic.com",
                 client: httpx.Client | None = None):
        self.api_key, self.model = api_key, model
        self.base_url = (base_url or "https://api.anthropic.com").rstrip("/")
        self.client = client or httpx.Client(timeout=45)

    def _messages(self, messages):
        out: list[dict] = []
        for m in messages:
            if m["role"] == "assistant":
                blocks = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for c in m.get("tool_calls") or []:
                    blocks.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]})
                out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "..."}]})
            elif m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                    out[-1]["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
            else:
                out.append({"role": "user", "content": m["content"]})
        return out

    def complete(self, system, messages, tools) -> LLMReply:
        body = {"model": self.model, "max_tokens": 1024, "system": system,
                "messages": self._messages(messages),
                "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                          for t in tools]}
        try:
            r = self.client.post(f"{self.base_url}/v1/messages", json=body,
                                 headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"})
        except httpx.HTTPError as e:
            raise LLMError(f"rede: {type(e).__name__} {e}")
        if r.status_code != 200:
            raise LLMError(f"LLM {r.status_code}: {r.text[:200]}")
        text, calls = [], []
        for b in r.json().get("content", []):
            if b.get("type") == "text":
                text.append(b["text"])
            elif b.get("type") == "tool_use":
                calls.append(ToolCall(b["id"], b["name"], b.get("input") or {}))
        return LLMReply(text="".join(text), tool_calls=calls)


def make_llm(settings):
    provider = settings.llm_provider
    if provider in ("", "fake"):
        from .fake import FakeLLM
        return FakeLLM()
    if provider == "gemini" and not settings.llm_model:
        settings = replace(settings, llm_model="gemini-flash-latest")   # alias oficial "último Flash"
    if not settings.llm_api_key or not settings.llm_model:
        # sem chave o app continua de pé em modo demo, em vez de cair no deploy
        print(f"LLM_PROVIDER={provider} sem LLM_API_KEY/LLM_MODEL: usando o modo demo (modelo simulado).")
        from .fake import FakeLLM
        return FakeLLM()
    if provider == "anthropic":
        return AnthropicLLM(settings.llm_api_key, settings.llm_model, settings.llm_base_url)
    if provider == "gemini":
        return OpenAICompatLLM(settings.llm_api_key, settings.llm_model,
                               settings.llm_base_url or "https://generativelanguage.googleapis.com/v1beta/openai",
                               reasoning_effort=settings.llm_reasoning,
                               fallback_model=settings.llm_fallback_model or "gemini-flash-lite-latest")
    if provider == "openai":
        return OpenAICompatLLM(settings.llm_api_key, settings.llm_model,
                               settings.llm_base_url or "https://api.openai.com/v1",
                               reasoning_effort=settings.llm_reasoning)
    raise LLMError(f"LLM_PROVIDER desconhecido: {provider}")
