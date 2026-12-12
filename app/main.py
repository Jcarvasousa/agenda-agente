from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .agent.llm import make_llm
from .agent.loop import ChatSessions
from .api import router
from .config import Settings, load_settings
from .db import Base, ensure_columns, make_engine, make_session_factory

STATIC = Path(__file__).resolve().parent.parent / "static"


def create_app(settings: Settings | None = None, llm=None, clock=None, background: bool | None = None) -> FastAPI:
    settings = settings or load_settings()
    engine = make_engine(settings.database_url, settings.db_schema)
    factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(engine)
        ensure_columns(engine)
        stop = None
        run_bg = background if background is not None else True
        if run_bg:
            from .background import start_background  # Telegram + lembretes
            stop = start_background(app)
        yield
        if stop:
            stop()

    app = FastAPI(title="Agenda com agente", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = factory
    app.state.llm = llm or make_llm(settings)
    app.state.clock = clock or (lambda: datetime.now(settings.tz))
    app.state.sessions = ChatSessions()
    app.include_router(router)

    if STATIC.exists():
        app.mount("/static", StaticFiles(directory=STATIC), name="static")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(STATIC / "index.html")

        @app.get("/manifest.webmanifest", include_in_schema=False)
        def manifest():
            return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

        @app.get("/sw.js", include_in_schema=False)
        def sw():
            return FileResponse(STATIC / "sw.js", media_type="text/javascript")
    return app


def app_factory() -> FastAPI:  # uvicorn app.main:app_factory --factory
    return create_app()
