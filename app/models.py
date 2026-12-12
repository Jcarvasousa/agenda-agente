from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, Time
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Event(Base):
    """Um compromisso ou tarefa de um dia específico."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    emoji: Mapped[str] = mapped_column(String(8), default="📌")
    day: Mapped[date] = mapped_column(Date, index=True)
    start: Mapped[time | None] = mapped_column(Time, nullable=True)
    end: Mapped[time | None] = mapped_column(Time, nullable=True)
    # só vale quando não há horário: manha | tarde | noite | qualquer
    period_hint: Mapped[str | None] = mapped_column(String(10), nullable=True)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(12), default="user")  # user | agente | telegram | email
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class NotificationLog(Base):
    """Garante que cada lembrete/resumo seja enviado uma única vez."""

    __tablename__ = "notification_log"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Routine(Base):
    """Tarefa fixa de um período (com ou sem horário) que volta todo dia (ou em certos dias da semana) zerada."""

    __tablename__ = "routines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    emoji: Mapped[str] = mapped_column(String(8), default="✨")
    period: Mapped[str] = mapped_column(String(10))            # manha | tarde | noite
    weekdays: Mapped[str] = mapped_column(String(7), default="0123456")  # 0=segunda … 6=domingo
    position: Mapped[int] = mapped_column(Integer, default=0)
    start: Mapped[time | None] = mapped_column(Time, nullable=True)   # opcional: rotina com horário
    end: Mapped[time | None] = mapped_column(Time, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RoutineCheck(Base):
    """Marca que a rotina foi feita naquele dia. Cada dia começa zerado: sem linha = não feita."""

    __tablename__ = "routine_checks"

    routine_id: Mapped[int] = mapped_column(Integer, ForeignKey("routines.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)


class MailItem(Base):
    """E-mail já visto. status: ignored | pending (proposta a enviar) | asked (aguardando sim/não) | accepted | rejected."""

    __tablename__ = "mail_items"

    message_id: Mapped[str] = mapped_column(String(300), primary_key=True)
    subject: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(10), default="ignored")
    proposal: Mapped[str] = mapped_column(Text, default="")     # JSON: title, day, start, end, emoji
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
