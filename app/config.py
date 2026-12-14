"""Configuração lida do ambiente. Nada de segredo no código."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import time
from zoneinfo import ZoneInfo


def _time(value: str, default: str) -> time:
    raw = (value or default).strip()
    hh, mm = raw.split(":")
    return time(int(hh), int(mm))


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./agenda.db"
    db_schema: str = ""
    tz_name: str = "America/Sao_Paulo"
    llm_provider: str = "fake"
    llm_api_key: str = ""
    llm_model: str = ""
    llm_base_url: str = ""
    llm_reasoning: str = ""
    llm_fallback_model: str = ""
    telegram_token: str = ""
    telegram_owner_id: str = ""
    notify_day: time = field(default_factory=lambda: time(6, 0))        # resumo do dia inteiro
    notify_morning: time = field(default_factory=lambda: time(6, 30))
    notify_afternoon: time = field(default_factory=lambda: time(13, 0))
    notify_evening: time = field(default_factory=lambda: time(18, 0))
    notify_grace_min: int = 60
    remind_before_min: int = 90   # lembrete antes de compromissos COM horário (0 desliga)
    remind_grace_min: int = 15
    quiet_start: time = field(default_factory=lambda: time(0, 0))
    quiet_end: time = field(default_factory=lambda: time(6, 0))
    app_token: str = ""
    gmail_user: str = ""
    gmail_app_password: str = ""
    mail_poll_min: int = 30

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.tz_name)


def load_settings() -> Settings:
    url = os.getenv("DATABASE_URL", "sqlite:///./agenda.db")
    # Railway entrega "postgres://" ou "postgresql://"; o driver psycopg v3 quer "postgresql+psycopg://"
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return Settings(
        database_url=url,
        db_schema=os.getenv("DB_SCHEMA", "").strip(),
        tz_name=os.getenv("TZ", "America/Sao_Paulo"),
        llm_provider=os.getenv("LLM_PROVIDER", "fake").lower(),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        llm_reasoning=os.getenv("LLM_REASONING_EFFORT", ""),
        llm_fallback_model=os.getenv("LLM_FALLBACK_MODEL", ""),
        telegram_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_owner_id=os.getenv("TELEGRAM_OWNER_ID", ""),
        notify_day=_time(os.getenv("NOTIFY_DAY", ""), "06:00"),
        notify_morning=_time(os.getenv("NOTIFY_MORNING", ""), "06:30"),
        notify_afternoon=_time(os.getenv("NOTIFY_AFTERNOON", ""), "13:00"),
        notify_evening=_time(os.getenv("NOTIFY_EVENING", ""), "18:00"),
        notify_grace_min=int(os.getenv("NOTIFY_GRACE_MIN", "60")),
        remind_before_min=int(os.getenv("REMIND_BEFORE_MIN", "90")),
        remind_grace_min=int(os.getenv("REMIND_GRACE_MIN", "15")),
        quiet_start=_time(os.getenv("QUIET_START", ""), "00:00"),
        quiet_end=_time(os.getenv("QUIET_END", ""), "06:00"),
        app_token=os.getenv("APP_TOKEN", ""),
        gmail_user=os.getenv("GMAIL_USER", "").strip(),
        gmail_app_password=os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", ""),
        mail_poll_min=int(os.getenv("MAIL_POLL_MIN", "30")),
    )
