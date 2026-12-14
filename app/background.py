"""Sobe os processos em segundo plano: polling do Telegram + verificação de lembretes a cada minuto."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from .notifier import tick
from .telegram import TelegramClient, poll_forever


def start_background(app):
    cfg = app.state.settings
    if not cfg.telegram_token:
        print("Telegram desligado (TELEGRAM_BOT_TOKEN vazio): só a API/app está ativa.")
        return None
    client = TelegramClient(cfg.telegram_token)
    stop = threading.Event()
    threading.Thread(target=poll_forever, args=(app, client, stop), daemon=True, name="telegram").start()

    sched = BackgroundScheduler(timezone=cfg.tz_name)

    def job():
        try:
            tick(app.state.session_factory, cfg, app.state.clock(), client.send_message)
        except Exception as e:
            print("scheduler: erro no tick:", repr(e), flush=True)

    sched.add_job(job, "interval", seconds=60, max_instances=1, coalesce=True, id="tick")

    if cfg.gmail_user and cfg.gmail_app_password:
        from . import mailbox, service

        def mail_job():
            try:
                with app.state.session_factory() as db:
                    chat = service.get_setting(db, "telegram_chat") or cfg.telegram_owner_id
                    if not chat or service.get_setting(db, "paused") == "1":
                        return
                    n = mailbox.scan(db, app.state.llm, cfg, app.state.clock())
                    mailbox.dispatch_next(db, client.send_message, chat)
                    if n:
                        print(f"mail: {n} proposta(s) nova(s)", flush=True)
            except Exception as e:
                print("mail: erro:", type(e).__name__, str(e)[:120].replace(cfg.gmail_app_password, "<senha>"), flush=True)

        sched.add_job(mail_job, "interval", minutes=max(5, cfg.mail_poll_min), max_instances=1, coalesce=True,
                      id="mail", next_run_time=datetime.now(cfg.tz) + timedelta(seconds=45))   # 1ª varredura logo após subir
        print("E-mail ligado (Gmail, somente leitura).", flush=True)
    sched.start()

    def shutdown():
        stop.set()
        sched.shutdown(wait=False)

    return shutdown
