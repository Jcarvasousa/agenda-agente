from __future__ import annotations

import re

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def make_engine(url: str, schema: str = ""):
    if url.startswith("sqlite"):
        kwargs = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in url or url == "sqlite://":
            kwargs["poolclass"] = StaticPool
        return create_engine(url, **kwargs)
    if schema:
        # Compartilha um Postgres já existente sem misturar tabelas com outro app: um schema só para este.
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
            raise ValueError("DB_SCHEMA inválido (use letras minúsculas, números e _)")
        boot = create_engine(url)
        with boot.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        boot.dispose()
        return create_engine(url, pool_pre_ping=True, connect_args={"options": f"-csearch_path={schema}"})
    return create_engine(url, pool_pre_ping=True)


def make_session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def ensure_columns(engine) -> None:
    """Migração mínima: adiciona colunas novas em tabelas que já existem (create_all não altera tabelas)."""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    if "routines" not in insp.get_table_names():
        return
    have = {c["name"] for c in insp.get_columns("routines")}
    with engine.begin() as conn:
        for col in ("start", "end"):
            if col not in have:
                conn.execute(text(f'ALTER TABLE routines ADD COLUMN "{col}" TIME'))
