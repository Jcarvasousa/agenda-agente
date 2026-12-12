def mk(c, **kw):
    body = {"title": "Dança", "day": "2026-12-19", **kw}
    return c.post("/api/events", json=body)


def test_each_day_has_its_own_periods(client):
    mk(client, title="Corrida", start="07:00")
    mk(client, title="Dança", start="19:00")
    mk(client, title="Mercado", day="2026-12-20", period_hint="tarde")
    d19 = client.get("/api/days/2026-12-19").json()
    by = {p["key"]: [e["title"] for e in p["events"]] for p in d19["periods"]}
    assert by["manha"] == ["Corrida"] and by["noite"] == ["Dança"] and by["tarde"] == []
    d20 = client.get("/api/days/2026-12-20").json()
    assert {p["key"]: len(p["events"]) for p in d20["periods"]}["tarde"] == 1
    assert client.get("/api/days/2026-12-21").json()["summary"]["total"] == 0


def test_conflict_returns_409_unless_forced(client):
    assert mk(client, start="19:00").status_code == 201
    r = mk(client, title="Dentista", start="19:30")
    assert r.status_code == 409 and r.json()["detail"]["conflicts"][0]["title"] == "Dança"
    assert mk(client, title="Dentista", start="19:30", force=True).status_code == 201


def test_patch_toggle_delete(client):
    ev = mk(client, start="10:00").json()["event"]
    r = client.patch(f"/api/events/{ev['id']}", json={"day": "2026-12-22", "start": "15:00"})
    assert r.json()["event"]["day"] == "2026-12-22" and r.json()["event"]["period"] == "tarde"
    assert client.post(f"/api/events/{ev['id']}/toggle").json()["event"]["done"] is True
    assert client.delete(f"/api/events/{ev['id']}").status_code == 200
    assert client.delete(f"/api/events/{ev['id']}").status_code == 404


def test_validation(client):
    assert mk(client, title="  ").status_code == 422
    assert mk(client, start="10:00", end="09:00").status_code == 422
    assert mk(client, period_hint="madrugada").status_code == 422


def test_week_counts(client):
    mk(client, start="10:00"); mk(client, title="B", start="12:00")
    days = client.get("/api/week?start=2026-12-19").json()["days"]
    assert days[0]["day"] == "2026-12-14"  # semana começa na segunda
    assert {d["day"]: d["count"] for d in days}["2026-12-19"] == 2


def test_token_protects_api():
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    app = create_app(Settings(database_url="sqlite://", app_token="segredo"), background=False)
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/days/2026-12-19").status_code == 401
        assert c.get("/api/days/2026-12-19", headers={"X-App-Token": "segredo"}).status_code == 200


def test_login_guarda_cookie_e_dispensa_header():
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    app = create_app(Settings(database_url="sqlite://", app_token="segredo"), background=False)
    with TestClient(app) as c:
        assert c.post("/api/login", json={"token": "errada"}).status_code == 401
        assert c.get("/api/days/2026-12-19").status_code == 401
        r = c.post("/api/login", json={"token": "segredo"})
        assert r.status_code == 200 and "agenda_auth" in r.headers["set-cookie"]
        assert "max-age=31536000" in r.headers["set-cookie"].lower()
        assert c.get("/api/days/2026-12-19").status_code == 200   # cookie, sem header
