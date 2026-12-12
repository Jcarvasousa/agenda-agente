"""Sobe os processos em segundo plano: polling do Telegram + verificação de lembretes a cada minuto."""
from __future__ import annotations

import threading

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
    sched.start()

    def shutdown():
        stop.set()
        sched.shutdown(wait=False)

    return shutdown
