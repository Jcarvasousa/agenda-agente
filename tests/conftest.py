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
