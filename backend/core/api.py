import hmac
import re
import secrets
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.planning.worker import Worker, available_agents
from .db import (Activity, IncidentRow, PlanningJob, Replay, Token, User, Venue, database, digest, initialize,
                 now, password_digest, transaction, uid)
from .services import Problem, audit, read_planning_snapshot, record, require_access

router = APIRouter(prefix="/api/v1")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel)


class Login(Body):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class Incident(Body):
    description: str = Field(min_length=1, max_length=500)
    occurred_at: AwareDatetime

    @field_validator("occurred_at", mode="before")
    @classmethod
    def utc_string(cls, value):
        if not isinstance(value, str) or not value.endswith("Z"):
            raise ValueError("Expected UTC timestamp")
        return value


class Job(Body):
    incident_id: str = Field(min_length=1, max_length=128)


def wire(value):
    if isinstance(value, dict):
        return {to_camel(k): wire(v) for k, v in value.items()}
    if isinstance(value, list):
        return [wire(v) for v in value]
    return value


def profile(user):
    return dict(user_id=user.id, display_name=user.id, role=user.role, activity_ids=user.activities)


def authenticate(tx, request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    session = tx.get(Token, digest(token)) if scheme.lower() == "bearer" and token else None
    if not session or session.expires <= time.time():
        raise Problem(401, "UNAUTHENTICATED", "请重新登录")
    user = tx.get(User, session.user_id, with_for_update=tx.info["write"])
    if not user:
        raise Problem(401, "UNAUTHENTICATED", "账号不存在")
    return user, session


def once(tx, request, actor, operation, resource, body, perform):
    key = request.headers.get("idempotency-key", "")
    prefix = f"{actor.role}:{operation}:{resource}:"
    if len(key) > 256 or not re.fullmatch(re.escape(prefix) + "[0-7][0-9A-HJKMNP-TV-Z]{25}", key):
        raise Problem(400, "INVALID_REQUEST", "幂等键格式或作用域无效")
    scope = digest([actor.id, request.url.path, key])
    previous = tx.get(Replay, scope, with_for_update=True)
    if previous:
        if previous.body != body:
            raise Problem(409, "IDEMPOTENCY_CONFLICT", "同一请求键的内容已变化")
        return previous.result
    result = perform()
    tx.add(Replay(key=scope, body=body, result=result))
    return result


@router.get("/health")
def health(request: Request):
    with transaction(request.app.state.engine) as tx:
        tx.scalar(select(Activity.id).limit(1))
    return {"status": "OK"}


@router.post("/auth/login")
def login(body: Login, request: Request):
    engine = request.app.state.engine
    with transaction(engine) as tx:
        user = tx.get(User, body.username)
        salt, expected = user.password_hash.split(":") if user else ("unused", "")
        if not hmac.compare_digest(password_digest(body.password, salt), expected):
            raise Problem(401, "INVALID_CREDENTIALS", "账号或密码错误")
        result = profile(user)
    token = secrets.token_urlsafe(32)
    expires = int(time.time()) + 28800
    with transaction(engine, True) as tx:
        tx.add(Token(digest=digest(token), user_id=body.username, expires=expires))
    return wire(dict(access_token=token, token_type="Bearer",
                     expires_at=datetime.fromtimestamp(expires, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     user=result))


@router.post("/auth/logout", status_code=204)
def logout(request: Request):
    with transaction(request.app.state.engine, True) as tx:
        _, session = authenticate(tx, request)
        tx.delete(session)
    return Response(status_code=204)


@router.get("/me")
def me(request: Request):
    with transaction(request.app.state.engine) as tx:
        user, _ = authenticate(tx, request)
        return wire(profile(user))


@router.get("/activities")
def activities(request: Request):
    with transaction(request.app.state.engine) as tx:
        user, _ = authenticate(tx, request)
        rows = tx.scalars(select(Activity).where(Activity.id.in_(user.activities))
                          .order_by(Activity.info["start_at"].as_string(), Activity.id))
        return wire(dict(items=[dict(activity=row.info, published_plan=row.published) for row in rows]))


@router.post("/activities/{activity_id}/incidents", status_code=201)
def report(activity_id: str, body: Incident, request: Request):
    with transaction(request.app.state.engine, True) as tx:
        actor, _ = authenticate(tx, request)
        require_access(actor, ["VENUE_MANAGER"], activity_id)
        data = body.model_dump(mode="json")

        def create():
            venue_id = tx.get(Activity, activity_id, with_for_update=True).published["venue"]["venue_id"]
            require_access(actor, ["VENUE_MANAGER"], activity_id, venue_id)
            venue = tx.get(Venue, venue_id, with_for_update=True)
            if venue.available:
                venue.available = False
                venue.version += 1
            key = uid("incident")
            item = dict(incident_id=key, activity_id=activity_id, type="VENUE_UNAVAILABLE",
                        venue_id=venue_id, description=body.description, reported_by=actor.id,
                        occurred_at=body.occurred_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                        reported_at=now(), risk_severity="UNKNOWN", risk_tags=[])
            tx.add(IncidentRow(data=item))
            audit(tx, activity_id, actor.id, "reportVenueIncident", key, request.state.trace)
            return item

        return wire(once(tx, request, actor, "reportVenueIncident", activity_id, data, create))


@router.get("/activities/{activity_id}/incidents")
def incidents(activity_id: str, request: Request):
    with transaction(request.app.state.engine) as tx:
        actor, _ = authenticate(tx, request)
        require_access(actor, ["VENUE_MANAGER", "COMMANDER"], activity_id)
        query = select(IncidentRow).where(IncidentRow.activity_id == activity_id)
        rows = tx.scalars(query.order_by(IncidentRow.reported_at.desc(), IncidentRow.id))
        return wire(dict(items=[r.data for r in rows if actor.role == "COMMANDER"
                                or r.data["venue_id"] in actor.venues]))


@router.post("/activities/{activity_id}/planning-jobs", status_code=202)
def enqueue(activity_id: str, body: Job, request: Request):
    with transaction(request.app.state.engine, True) as tx:
        actor, _ = authenticate(tx, request)
        require_access(actor, ["COMMANDER"], activity_id)

        def create():
            record(tx, "incident", activity_id, body.incident_id)
            snapshot = read_planning_snapshot(tx, activity_id)
            key = uid("job")
            accepted = dict(job_id=key, incident_id=body.incident_id, status="QUEUED",
                            base_plan_version_id=snapshot["plan"]["plan_version_id"])
            data = dict(accepted, activity_id=activity_id, candidate_ids=[], excluded_venues=[])
            tx.add(PlanningJob(data=data, snapshot=snapshot))
            audit(tx, activity_id, actor.id, "createPlanningJob", key, request.state.trace)
            return accepted

        result = once(tx, request, actor, "createPlanningJob", activity_id, body.model_dump(), create)
    request.app.state.worker.wake.set()
    return JSONResponse(wire(result), 202, headers={"Location": request.url.path + "/" + result["job_id"]})


def detail(request, activity_id, kind, key):
    with transaction(request.app.state.engine) as tx:
        actor, _ = authenticate(tx, request)
        require_access(actor, ["COMMANDER"], activity_id)
        return wire(record(tx, kind, activity_id, key).data)


@router.get("/activities/{activity_id}/planning-jobs/{job_id}")
def job(activity_id: str, job_id: str, request: Request):
    return detail(request, activity_id, "job", job_id)


@router.get("/activities/{activity_id}/candidates/{candidate_id}")
def candidate(activity_id: str, candidate_id: str, request: Request):
    return detail(request, activity_id, "candidate", candidate_id)


def create_app(path=None, agents=None):
    @asynccontextmanager
    async def lifespan(app):
        engine = database(path)
        initialize(engine)
        app.state.engine = engine
        worker = Worker(engine, available_agents() if agents is None else agents)
        app.state.worker = worker
        worker.thread.start()
        try:
            yield
        finally:
            worker.close()
            engine.dispose()

    app = FastAPI(title="EventMind BE-1", lifespan=lifespan)
    app.include_router(router)

    def error(request, status, code, message):
        return JSONResponse(dict(code=code, message=message, requestId=request.state.trace), status)

    @app.middleware("http")
    async def trace(request, call_next):
        request.state.trace = uid("req")
        response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.trace
        return response

    @app.exception_handler(Problem)
    async def problem(request, exc):
        return error(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(request, 400, "INVALID_REQUEST", "请求字段不正确")

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, exc):
        return error(request, 503, "TEMPORARILY_UNAVAILABLE", "数据库暂不可用")

    return app


app = create_app()
