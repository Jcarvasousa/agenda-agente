from __future__ import annotations

from datetime import date, time

from pydantic import BaseModel, Field, field_validator

from .rules import PERIODS


class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    day: date
    start: time | None = None
    end: time | None = None
    emoji: str | None = Field(default=None, max_length=8)
    period_hint: str | None = None
    notes: str = ""
    force: bool = False  # cria mesmo havendo conflito

    @field_validator("period_hint")
    @classmethod
    def _hint(cls, v):
        if v is not None and v not in PERIODS:
            raise ValueError("período inválido")
        return v

    @field_validator("title")
    @classmethod
    def _strip(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("título vazio")
        return v


class EventPatch(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    day: date | None = None
    start: time | None = None
    end: time | None = None
    emoji: str | None = None
    period_hint: str | None = None
    notes: str | None = None
    clear_time: bool = False  # remove o horário


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    channel: str = "app"


class RoutineIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    period: str | None = None
    start: str | None = None
    end: str | None = None
    emoji: str | None = None
    weekdays: str | None = None


class RoutinePatch(BaseModel):
    start: str | None = None
    end: str | None = None
    clear_time: bool = False
    title: str | None = None
    period: str | None = None
    emoji: str | None = None
    weekdays: str | None = None
