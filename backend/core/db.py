import hashlib
import json
import os
import secrets
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import (JSON, Boolean, CheckConstraint, Column, Index, Integer, String,
                        UniqueConstraint, create_engine, event, select)
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, declarative_base

Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(String(128), primary_key=True)
    role = Column(String(128), nullable=False)
    activities = Column(JSON, nullable=False)
    venues = Column(JSON, nullable=False)
    password_hash = Column(String(192), nullable=False)


class Token(Base):
    __tablename__ = "sessions"
    digest = Column(String(128), primary_key=True)
    user_id = Column(String(128), nullable=False)
    expires = Column(Integer, nullable=False, index=True)


class Activity(Base):
    __tablename__ = "activities"
    id = Column(String(128), primary_key=True)
    info = Column(JSON, nullable=False)
    published = Column(JSON, nullable=False)
    rules = Column(String(128), nullable=False)


class Venue(Base):
    __tablename__ = "venues"
    __table_args__ = (CheckConstraint("capacity >= 0", name="ck_capacity"),)
    id = Column(String(128), primary_key=True)
    name = Column(String(128), nullable=False)
    capacity = Column(Integer, nullable=False)
    available = Column(Boolean, nullable=False, default=True)
    version = Column(Integer, nullable=False, default=1)


class Reservation(Base):
    __tablename__ = "reservations"
    __table_args__ = (Index("ix_venue_window", "venue_id", "start_at", "end_at"),)
    activity_id = Column(String(128), primary_key=True)
    venue_id = Column(String(128), primary_key=True)
    start_at = Column(String(128), primary_key=True)
    end_at = Column(String(128), nullable=False)


class Projection:
    """Persist indexed fields as columns and the remaining response as JSON."""
    id = Column(String(128), primary_key=True)
    activity_id = Column(String(128), nullable=False)
    payload = Column(JSON, nullable=False)
    fields = ()
    include_activity = True

    @property
    def data(self):
        result = dict(self.payload)
        if self.include_activity:
            result["activity_id"] = self.activity_id
        if self.id_field:
            result[self.id_field] = self.id
        result.update({key: getattr(self, key) for key in self.fields})
        return result

    @data.setter
    def data(self, value):
        payload = dict(value)
        if self.include_activity:
            self.activity_id = payload.pop("activity_id")
        if self.id_field:
            self.id = payload.pop(self.id_field)
        for key in self.fields:
            setattr(self, key, payload.pop(key))
        self.payload = payload


class IncidentRow(Projection, Base):
    __tablename__ = "incidents"
    __table_args__ = (Index("ix_incident_activity_time", "activity_id", "reported_at"),)
    id_field = "incident_id"
    fields = ("venue_id", "reported_by", "reported_at", "risk_severity")
    venue_id = Column(String(128), nullable=False)
    reported_by = Column(String(128), nullable=False)
    reported_at = Column(String(32), nullable=False)
    risk_severity = Column(String(16), nullable=False)


class PlanningJob(Projection, Base):
    __tablename__ = "planning_jobs"
    __table_args__ = (Index("ix_jobs_activity_incident", "activity_id", "incident_id"),
                      CheckConstraint("status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','NO_FEASIBLE_SOLUTION')",
                                      name="ck_job_status"))
    id_field = "job_id"
    fields = ("incident_id", "base_plan_version_id", "status")
    incident_id = Column(String(128), nullable=False)
    base_plan_version_id = Column(String(128), nullable=False)
    status = Column(String(32), nullable=False, index=True)
    snapshot = Column(JSON, nullable=False)


class Candidate(Projection, Base):
    __tablename__ = "candidates"
    __table_args__ = (Index("ix_candidates_scope", "activity_id", "status"),
                      UniqueConstraint("job_id", "to_venue_id", name="uq_job_venue"),
                      CheckConstraint("status IN ('PENDING_REVIEW','APPROVED','REJECTED')",
                                      name="ck_candidate_status"))
    id_field = "candidate_id"
    fields = ("job_id", "base_plan_version_id", "to_venue_id", "status")
    job_id = Column(String(128), nullable=False)
    base_plan_version_id = Column(String(128), nullable=False)
    to_venue_id = Column(String(128), nullable=False)
    status = Column(String(24), nullable=False)


class StageRun(Projection, Base):
    __tablename__ = "planning_stage_runs"
    __table_args__ = (UniqueConstraint("job_id", "stage", name="uq_job_stage"),)
    id_field = "run_id"
    include_activity = False
    fields = ("job_id", "stage", "status", "started_at", "finished_at")
    job_id = Column(String(128), nullable=False)
    stage = Column(String(32), nullable=False)
    status = Column(String(16), nullable=False)
    started_at = Column(String(32), nullable=False)
    finished_at = Column(String(32), nullable=False)


class Audit(Projection, Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_scope", "activity_id", "created_at"),)
    id_field = None
    include_activity = False
    fields = ("actor_id", "action", "target", "request_id", "created_at")
    actor_id = Column(String(128), nullable=False)
    action = Column(String(64), nullable=False)
    target = Column(String(128), nullable=False)
    request_id = Column(String(128), nullable=False, index=True)
    created_at = Column(String(32), nullable=False)


class Replay(Base):
    __tablename__ = "replays"
    key = Column(String(128), primary_key=True)
    body = Column(JSON, nullable=False)
    result = Column(JSON, nullable=False)


def now():
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def uid(prefix):
    return f"{prefix}-{uuid4().hex}"


def password_digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()


def mysql_url():
    return URL.create(
        "mysql+pymysql", username=os.getenv("EVENTMIND_MYSQL_USER", "eventmind"),
        password=os.environ["EVENTMIND_MYSQL_PASSWORD"],
        host=os.getenv("EVENTMIND_MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("EVENTMIND_MYSQL_PORT", "3306")),
        database=os.getenv("EVENTMIND_MYSQL_DATABASE", "eventmind"),
        query={"charset": "utf8mb4"},
    )


def database(path=None):
    if path is None or isinstance(path, URL):
        return create_engine(path or mysql_url(), pool_pre_ping=True, pool_recycle=1800,
                             isolation_level="REPEATABLE READ", hide_parameters=True)
    # Explicit filesystem paths are reserved for isolated test fixtures.
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine("sqlite:///" + str(path.resolve()), connect_args={"timeout": 10})

    @event.listens_for(engine, "connect")
    def set_mode(connection, _):
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def begin(connection):
        # Acquire the writer lock before checking versions or replay keys.
        mode = "BEGIN IMMEDIATE" if connection.get_execution_options().get("write") else "BEGIN"
        connection.exec_driver_sql(mode)

    return engine


@contextmanager
def transaction(engine, write=False):
    with Session(engine.execution_options(write=write), expire_on_commit=False, info={"write": write}) as tx:
        with tx.begin():
            yield tx


def initialize(engine):
    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
    with transaction(engine, True) as tx:
        if tx.scalar(select(User.id).limit(1)):
            return
        password = os.environ.get("EVENTMIND_DEMO_PASSWORD")
        if not password:
            raise RuntimeError("First launch requires EVENTMIND_DEMO_PASSWORD")
        aid = "act-demo-01"
        for role in ("VENUE_MANAGER", "COMMANDER", "STAFF", "PARTICIPANT", "OUTSIDER"):
            salt = secrets.token_hex(16)
            tx.add(User(id="demo-" + role.lower().replace("_", "-"),
                        role="COMMANDER" if role == "OUTSIDER" else role,
                        activities=[] if role == "OUTSIDER" else [aid],
                        venues=["venue-main"] if role == "VENUE_MANAGER" else [],
                        password_hash=salt + ":" + password_digest(password, salt)))
        start, end = "2026-01-10T11:00:00Z", "2026-01-10T13:00:00Z"
        info = dict(activity_id=aid, name="校园晚会（演示）", time_zone="Asia/Shanghai",
                    start_at=start, end_at=end, expected_attendees=800)
        published = dict(plan_version_id="plan-v1", version=1, published_at="2026-01-09T08:00:00Z",
                         venue=dict(venue_id="venue-main", name="主会场"), announcement="原定主会场")
        tx.add(Activity(id=aid, info=info, published=published, rules="rules-v1"))
        for key, name in [("main", "主会场"), ("a", "备用场地 A"), ("b", "备用场地 B")]:
            tx.add(Venue(id="venue-" + key, name=name, capacity=1000))
        lecture = dict(info, activity_id="act-lecture", name="同期讲座")
        lecture_plan = dict(published, plan_version_id="plan-lecture-v1",
                            venue=dict(venue_id="venue-a", name="备用场地 A"))
        tx.add(Activity(id="act-lecture", info=lecture, published=lecture_plan, rules="rules-v1"))
        for activity, venue in [(aid, "venue-main"), ("act-lecture", "venue-a")]:
            tx.add(Reservation(activity_id=activity, venue_id=venue, start_at=start, end_at=end))


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
