from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

NOW = datetime(2026, 12, 12, 18, 45, tzinfo=ZoneInfo("America/Sao_Paulo"))  # sábado


@pytest.fixture
def client():
    app = create_app(Settings(database_url="sqlite://"), clock=lambda: NOW, background=False)
    with TestClient(app) as c:
        c.app_ref = app
        yield c


@pytest.fixture
def db():
    from sqlalchemy.pool import StaticPool
    from sqlalchemy import create_engine
    from app.db import Base, make_session_factory
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with make_session_factory(eng)() as s:
        yield s
