"""Telegram em duas vias (long polling, sem webhook): recebe pedidos, agenda via agente e responde."""
from __future__ import annotations

import threading
import time as _time
from datetime import timedelta

import httpx

from . import mailbox, service
from .agent.loop import run_agent
from .agent.ptdates import fold
from .notifier import format_day_text

def ack_for(text: str) -> str:
    t = fold(text)
    first = t.split()[0] if t.split() else ""
    if first in {"adiciona", "adicione", "marca", "marque", "agenda", "agende", "coloca", "coloque", "cria", "crie", "anota", "anote", "bota"}:
        return "Anotando na sua agenda… ⏳"
    if first in {"apaga", "apague", "remove", "remova", "tira", "tire", "cancela", "cancele", "exclui", "exclua"}:
        return "Apagando… ⏳"
    if first in {"muda", "mude", "troca", "troque", "remarca", "remarque", "altera", "altere", "move", "mova", "adianta", "adie", "passa"}:
        return "Ajustando… ⏳"
    return "Deixa eu ver… ⏳"


HELP = ("Eu cuido da sua agenda. Pode escrever (ou mandar áudio de texto do teclado) coisas como:\n"
        "• adiciona dança dia 19 às 19h\n• o que tenho amanhã?\n• apaga o dentista de sexta\n"
        "Comandos: /hoje /amanha /pausar /retomar")


class TelegramClient:
    def __init__(self, token: str, client: httpx.Client | None = None):
        self.base = f"https://api.telegram.org/bot{token}"
        self.client = client or httpx.Client(timeout=40)

    def get_updates(self, offset: int | None, timeout: int = 25) -> list[dict]:
        r = self.client.get(f"{self.base}/getUpdates", params={"timeout": timeout, "offset": offset or 0})
        r.raise_for_status()
        return r.json().get("result", [])

    def send_message(self, chat_id, text: str) -> None:
        r = self.client.post(f"{self.base}/sendMessage", json={"chat_id": chat_id, "text": text[:4000]})
        r.raise_for_status()


def handle_update(app, update: dict, send) -> None:
    """Trata uma mensagem recebida. `send(chat_id, text)` envia a resposta."""
    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat_id = (msg.get("chat") or {}).get("id")
    if not text or chat_id is None:
        return
    st = app.state
    now = st.clock()
    with st.session_factory() as db:
        owner = service.get_setting(db, "telegram_chat") or st.settings.telegram_owner_id
        if not owner:
            if text.startswith("/start"):  # o primeiro /start reivindica o bot (prefira definir TELEGRAM_OWNER_ID)
                service.set_setting(db, "telegram_chat", str(chat_id))
                owner = str(chat_id)
            else:
                send(chat_id, "Mande /start para eu começar.")
                return
        if str(chat_id) != str(owner):
            send(chat_id, "Este bot é privado.")
            return
        cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        if cmd == "/start":
            send(chat_id, "Oi! Sou seu agente pessoal. O que deseja hoje? 📅")
        elif cmd == "/ajuda":
            send(chat_id, HELP)
        elif cmd == "/hoje":
            send(chat_id, format_day_text(db, now.date()))
        elif cmd == "/amanha":
            send(chat_id, format_day_text(db, now.date() + timedelta(days=1)))
        elif cmd == "/pausar":
            service.set_setting(db, "paused", "1")
            send(chat_id, "Avisos pausados. Eu continuo agendando se você pedir. /retomar para voltar.")
        elif cmd == "/retomar":
            service.set_setting(db, "paused", "0")
            send(chat_id, "Avisos de volta! ✅")
        elif cmd:
            send(chat_id, "Não conheço esse comando. " + HELP)
        elif (resp := mailbox.answer(db, text, now)) is not None:   # sim/não a uma proposta vinda do e-mail
            send(chat_id, resp)
            mailbox.dispatch_next(db, send, chat_id)
        else:
            t0 = _time.monotonic()
            send(chat_id, ack_for(text))  # resposta imediata; o resultado vem em seguida
            try:
                with st.sessions.lock("telegram"):
                    reply, _ = run_agent(db, st.llm, st.sessions.history("telegram"), text, now,
                                         st.settings.tz_name, source="telegram")
            except Exception as e:  # nunca deixa o usuário sem resposta
                print("telegram: erro no agente:", repr(e), flush=True)
                reply = f"Deu um erro aqui ({type(e).__name__}). Tenta de novo em instantes."
            print(f"telegram: agente respondeu em {_time.monotonic() - t0:.1f}s", flush=True)
            send(chat_id, reply)


def _safe(e: Exception, client: TelegramClient) -> str:
    """Texto de erro sem o token do bot (a URL do Telegram leva o token e iria parar nos logs)."""
    token = client.base.split("/bot")[-1]
    return repr(e).replace(token, "<token>")


def poll_forever(app, client: TelegramClient, stop: threading.Event) -> None:
    offset, backoff = None, 1
    while not stop.is_set():
        try:
            for upd in client.get_updates(offset):
                offset = upd["update_id"] + 1
                try:
                    handle_update(app, upd, client.send_message)
                except Exception as e:  # uma mensagem ruim não derruba o laço
                    print("telegram: erro ao tratar mensagem:", _safe(e, client), flush=True)
            backoff = 1
        except Exception as e:
            print("telegram: erro no polling:", _safe(e, client), flush=True)
            stop.wait(backoff)
            backoff = min(backoff * 2, 60)
