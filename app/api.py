from __future__ import annotations

import hmac
from datetime import date, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import rules, service
from .agent.loop import run_agent
from .schemas import ChatIn, EventIn, EventPatch, RoutineIn, RoutinePatch

router = APIRouter(prefix="/api")


def get_db(request: Request):
    with request.app.state.session_factory() as db:
        yield db


COOKIE = "agenda_auth"
ONE_YEAR = 365 * 24 * 3600


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def require_token(request: Request, x_app_token: str | None = Header(default=None)):
    token = request.app.state.settings.app_token
    if not token:
        return
    supplied = x_app_token or request.cookies.get(COOKIE) or ""
    if not _same(supplied, token):
        raise HTTPException(401, "token inválido")


class LoginIn(BaseModel):
    token: str


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    """Valida a senha e guarda um cookie de 1 ano (HttpOnly): o app não pede a senha de novo."""
    token = request.app.state.settings.app_token
    if token and not _same(body.token, token):
        raise HTTPException(401, "senha incorreta")
    if token:
        https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie(COOKIE, token, max_age=ONE_YEAR, httponly=True, secure=https, samesite="lax", path="/")
    return {"ok": True}


def _now(request: Request) -> datetime:
    return request.app.state.clock()


@router.get("/health")
def health():
    return {"ok": True}


@router.get("/config")
def config(request: Request):
    s = request.app.state.settings
    from .agent.fake import FakeLLM
    return {"today": _now(request).date().isoformat(), "tz": s.tz_name, "llm": s.llm_provider,
            "demo": isinstance(request.app.state.llm, FakeLLM), "telegram": bool(s.telegram_token),
            "needs_token": bool(s.app_token)}


@router.get("/days/{day}", dependencies=[Depends(require_token)])
def get_day(day: date, db: Session = Depends(get_db)):
    return service.day_view(db, day)


@router.get("/week", dependencies=[Depends(require_token)])
def get_week(request: Request, start: date | None = None, db: Session = Depends(get_db)):
    first = rules.week_start(start or _now(request).date())
    return {"start": first.isoformat(), "days": service.week_view(db, first)}


@router.post("/events", status_code=201, dependencies=[Depends(require_token)])
def create(body: EventIn, db: Session = Depends(get_db)):
    try:
        res = service.create_event(db, title=body.title, day=body.day, start=body.start, end=body.end,
                                   emoji=body.emoji, period_hint=body.period_hint, notes=body.notes,
                                   source="user", force=body.force)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if res["status"] == "conflict":
        raise HTTPException(409, {"message": "conflito de horário", "conflicts": res["conflicts"]})
    res["view"] = service.day_view(db, body.day)      # o app desenha na hora, sem pedir o dia de novo
    return res


@router.patch("/events/{event_id}", dependencies=[Depends(require_token)])
def patch(event_id: int, body: EventPatch, db: Session = Depends(get_db)):
    try:
        res = service.update_event(db, event_id, changes=body.model_dump(exclude={"clear_time"}),
                                   clear_time=body.clear_time)
        res["view"] = service.day_view(db, date.fromisoformat(res["event"]["day"]))
        return res
    except service.NotFound as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.delete("/events/{event_id}", dependencies=[Depends(require_token)])
def remove(event_id: int, db: Session = Depends(get_db)):
    try:
        return service.delete_event(db, event_id)
    except service.NotFound as e:
        raise HTTPException(404, str(e))


@router.post("/events/{event_id}/toggle", dependencies=[Depends(require_token)])
def toggle(event_id: int, done: bool | None = None, db: Session = Depends(get_db)):
    try:
        return service.toggle_done(db, event_id, done)
    except service.NotFound as e:
        raise HTTPException(404, str(e))


@router.get("/routines", dependencies=[Depends(require_token)])
def routines(db: Session = Depends(get_db)):
    return {"routines": [service.routine_dict(r) for r in service.list_routines(db)]}


@router.post("/routines", status_code=201, dependencies=[Depends(require_token)])
def routine_create(body: RoutineIn, db: Session = Depends(get_db)):
    try:
        return service.create_routine(db, title=body.title, period=body.period, emoji=body.emoji,
                                      weekdays=body.weekdays, start=body.start, end=body.end)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.patch("/routines/{routine_id}", dependencies=[Depends(require_token)])
def routine_patch(routine_id: int, body: RoutinePatch, db: Session = Depends(get_db)):
    try:
        return service.update_routine(db, routine_id, changes=body.model_dump(exclude_unset=True))
    except service.NotFound as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.delete("/routines/{routine_id}", dependencies=[Depends(require_token)])
def routine_delete(routine_id: int, db: Session = Depends(get_db)):
    try:
        return service.delete_routine(db, routine_id)
    except service.NotFound as e:
        raise HTTPException(404, str(e))


@router.post("/routines/{routine_id}/toggle", dependencies=[Depends(require_token)])
def routine_toggle(routine_id: int, day: date, done: bool | None = None, db: Session = Depends(get_db)):
    try:
        return service.toggle_routine(db, routine_id, day, done)
    except service.NotFound as e:
        raise HTTPException(404, str(e))


@router.post("/agent/chat", dependencies=[Depends(require_token)])
def chat(body: ChatIn, request: Request, db: Session = Depends(get_db)):
    st = request.app.state
    with st.sessions.lock("app"):
        text, actions = run_agent(db, st.llm, st.sessions.history("app"), body.message,
                                  _now(request), st.settings.tz_name, source="agente")
    return {"reply": text, "actions": actions, "changed": any(a["write"] for a in actions)}


@router.post("/agent/reset", dependencies=[Depends(require_token)])
def reset(request: Request):
    request.app.state.sessions.reset("app")
    return {"ok": True}
