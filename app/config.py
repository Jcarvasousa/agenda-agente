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
    tz_name: str = "America/Sao_Paulo"
    llm_provider: str = "fake"
    llm_api_key: str = ""
    llm_model: str = ""
    llm_base_url: str = ""
    telegram_token: str = ""
    telegram_owner_id: str = ""
    briefing_time: time = field(default_factory=lambda: time(7, 30))
    reminder_minutes: int = 30
    evening_time: time = field(default_factory=lambda: time(20, 0))
    quiet_start: time = field(default_factory=lambda: time(22, 0))
    quiet_end: time = field(default_factory=lambda: time(7, 0))
    app_token: str = ""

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
        tz_name=os.getenv("TZ", "America/Sao_Paulo"),
        llm_provider=os.getenv("LLM_PROVIDER", "fake").lower(),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        telegram_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_owner_id=os.getenv("TELEGRAM_OWNER_ID", ""),
        briefing_time=_time(os.getenv("BRIEFING_TIME", ""), "07:30"),
        reminder_minutes=int(os.getenv("REMINDER_MINUTES", "30")),
        evening_time=_time(os.getenv("EVENING_TIME", ""), "20:00"),
        quiet_start=_time(os.getenv("QUIET_START", ""), "22:00"),
        quiet_end=_time(os.getenv("QUIET_END", ""), "07:00"),
        app_token=os.getenv("APP_TOKEN", ""),
    )
