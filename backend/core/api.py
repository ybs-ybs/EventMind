import hmac
import secrets
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import AwareDatetime, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.planning.worker import Worker, available_agents
from backend.planning.model.deepseek import DeepSeek
from backend.operations.api import router as operations
from .db import (Activity, IncidentRow, PlanningJob, Token, User, Venue, database, digest, initialize,
                 now, password_digest, transaction, uid)
from .management import router as management
from .resources import Booking, Equipment, Requirements, router as resources
from .scheduling import Availability, Dependency, Draft, VenueScope
from .request_helpers import Body, authenticate, once, wire
from .services import Problem, audit, read_planning_snapshot, record, require_access

router = APIRouter(prefix="/api/v1")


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


def profile(user):
    return dict(user_id=user.id, display_name=user.id, role=user.role, activity_ids=user.activities)


@router.get("/health")
def health(request: Request):
    with transaction(request.app.state.engine) as tx:
        for model in (Activity, Draft, Availability, Dependency, VenueScope, Equipment, Requirements, Booking):
            tx.execute(select(model).limit(0))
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


def create_app(path=None, agents=None, clock=now, provider=None, demo_password=None):
    @asynccontextmanager
    async def lifespan(app):
        engine = database(path)
        initialize(engine, demo_password)
        app.state.engine = engine
        worker = Worker(engine, available_agents() if agents is None else agents, provider)
        app.state.worker = worker
        worker.thread.start()
        try:
            yield
        finally:
            worker.close()
            engine.dispose()

    app = FastAPI(title="EventMind", lifespan=lifespan)
    app.state.clock = clock
    app.include_router(router)
    app.include_router(operations)
    app.include_router(management)
    app.include_router(resources)

    def error(request, status, code, message, details=None):
        body = dict(code=code, message=message, requestId=request.state.trace)
        if details:
            body["details"] = wire(details)
        return JSONResponse(body, status)

    @app.middleware("http")
    async def trace(request, call_next):
        request.state.trace = uid("req")
        response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.trace
        return response

    @app.exception_handler(Problem)
    async def problem(request, exc):
        return error(request, exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(request, 400, "INVALID_REQUEST", "请求字段不正确")

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, exc):
        return error(request, 503, "TEMPORARILY_UNAVAILABLE", "数据库暂不可用")

    return app


app = create_app(provider=DeepSeek.from_env())
