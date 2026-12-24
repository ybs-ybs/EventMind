"""共享设备台账、活动需求和换场时段的人员/设备快照。"""
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from pydantic import Field, model_validator
from sqlalchemy import JSON, Boolean, Column, Integer, String, select

from .db import Activity, Base, User, Venue, now, transaction, uid
from .management import Count, Id, Version, change, check_version
from .request_helpers import Body, authenticate, wire
from .scheduling import overlaps, staff_status
from .services import Problem, require_access

router = APIRouter(prefix="/api/v1/activities/{activity_id}", tags=["BE-1"])


class Equipment(Base):
    __tablename__ = "equipment"
    id = Column(String(128), primary_key=True)
    scope_id = Column(String(128), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    kind = Column(String(64), nullable=False)
    venue_id = Column(String(128))
    available = Column(Boolean, nullable=False)
    version = Column(Integer, nullable=False)
    effective_at = Column(String(32), nullable=False)


class Requirements(Base):
    __tablename__ = "resource_requirements"
    activity_id = Column(String(128), primary_key=True)
    version = Column(Integer, nullable=False)
    staff_count = Column(Integer, nullable=False)
    equipment = Column(JSON, nullable=False)
    effective_at = Column(String(32), nullable=False)


class Booking(Base):
    __tablename__ = "equipment_bookings"
    equipment_id = Column(String(128), primary_key=True)
    plan_version_id = Column(String(128), primary_key=True)
    activity_id = Column(String(128), nullable=False, index=True)
    start_at = Column(String(32), nullable=False)
    end_at = Column(String(32), nullable=False)
    released_at = Column(String(32))


class EquipmentKind(Body):
    kind: str = Field(min_length=1, max_length=64, pattern=r"^\S(?:.*\S)?$")


class EquipmentInput(EquipmentKind):
    equipment_id: Id | None = None
    expected_version: Version
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    venue_id: Id | None = None
    available: bool = Field(strict=True)


class EquipmentNeed(EquipmentKind):
    count: Count


class RequirementsInput(Body):
    expected_version: Version
    staff_count: Count
    equipment: list[EquipmentNeed] = Field(max_length=100)

    @model_validator(mode="after")
    def distinct(self):
        if len({item.kind for item in self.equipment}) != len(self.equipment):
            raise ValueError("设备类别重复")
        return self


def device(row):
    return dict(equipment_id=row.id, name=row.name, kind=row.kind, venue_id=row.venue_id,
                available=row.available, version=row.version, effective_at=row.effective_at)


def needs(row):
    if not row:
        return dict(version=0, staff_count=1, equipment=[], effective_at=None)
    return dict(version=row.version, staff_count=row.staff_count, equipment=row.equipment,
                effective_at=row.effective_at)


@router.post("/equipment")
def save_equipment(activity_id: str, body: EquipmentInput, request: Request):
    def save(tx, actor, activity):
        if body.venue_id and not tx.get(Venue, body.venue_id):
            raise Problem(404, "NOT_FOUND", "固定场地不存在")
        if body.equipment_id:
            row = tx.get(Equipment, body.equipment_id, with_for_update=True)
            if not row:
                raise Problem(404, "NOT_FOUND", "设备不存在")
            require_access(actor, ["COMMANDER"], row.scope_id)
            check_version(row.version, body.expected_version)
            if row.kind != body.kind or row.venue_id != body.venue_id:
                used = select(Booking).where(Booking.equipment_id == row.id,
                                             Booking.released_at.is_(None)).with_for_update()
                if any(datetime.fromisoformat(r.end_at) > datetime.now(UTC) for r in tx.scalars(used)):
                    raise Problem(422, "RULE_VIOLATION", "已占用设备不可变更类别或固定场地")
        else:
            check_version(0, body.expected_version)
            row = Equipment(id=uid("eq"), scope_id=activity_id, version=0)
        row.name, row.kind = body.name, body.kind
        row.venue_id, row.available = body.venue_id, body.available
        row.version += 1
        row.effective_at = now()
        tx.add(row)
        return row.id, device(row)
    return change(request, activity_id, "saveEquipment", body, save)


@router.post("/resource-requirements")
def configure_resources(activity_id: str, body: RequirementsInput, request: Request):
    def save(tx, actor, activity):
        row = tx.get(Requirements, activity_id, with_for_update=True)
        if not row:
            row = Requirements(activity_id=activity_id, version=0)
        check_version(row.version, body.expected_version)
        row.version += 1
        row.staff_count = body.staff_count
        row.equipment = [item.model_dump() for item in sorted(body.equipment, key=lambda d: d.kind)]
        row.effective_at = now()
        tx.add(row)
        return activity_id, needs(row)
    return change(request, activity_id, "setResourceRequirements", body, save)


def personnel(tx, activity):
    from backend.operations.models import Task
    from backend.operations.records import LogEntry, Settings

    lock = tx.info["write"]
    cfg = tx.get(Settings, activity.id, with_for_update=lock)
    # 缺席登记之后，即使替补尚未批准，也不能再推荐原执行人。
    entries = select(LogEntry).where(LogEntry.activity_id == activity.id,
                                     LogEntry.kind.in_(["SUBSTITUTION_PROPOSED", "NO_SUBSTITUTE",
                                                        "SUBSTITUTION_REJECTED"]))
    history = list(tx.scalars(entries.with_for_update() if lock else entries))
    rejected = {e.target_id for e in history if e.kind == "SUBSTITUTION_REJECTED"}
    latest = {}
    for entry in sorted(history, key=lambda e: (e.created_at, e.id)):
        if entry.kind != "SUBSTITUTION_REJECTED":
            latest[entry.target_id] = entry
    absent = set()
    for key, entry in latest.items():
        if entry.id in rejected or entry.details["plan_version_id"] != activity.published["plan_version_id"]:
            continue
        task = tx.get(Task, key, with_for_update=lock)
        if task and task.status in ("ASSIGNED", "ACCEPTED"):
            absent.add(task.staff_id)
    members = tx.scalars(select(User).where(User.role == "STAFF").order_by(User.id))
    rows = []
    for member in members:
        if activity.id not in member.activities:
            continue
        if lock:
            member = tx.get(User, member.id, with_for_update=True, populate_existing=True)
            if not member or member.role != "STAFF" or activity.id not in member.activities:
                continue
        status = staff_status(tx, activity, member.id, lock=lock)
        if member.id in absent:
            status["reason"] = "已登记缺席"
        rows.append(dict(status, preferred=bool(cfg and cfg.staff_id == member.id)))
    return rows


def resource_pool(tx, activity):
    lock = tx.info["write"]
    demand = needs(tx.get(Requirements, activity.id, with_for_update=lock))
    devices = select(Equipment).order_by(Equipment.id)
    inventory = list(tx.scalars(devices.with_for_update() if lock else devices))
    query = select(Booking).where(Booking.released_at.is_(None))
    own, busy = set(), set()
    for row in tx.scalars(query.with_for_update() if lock else query):
        if overlaps(activity.info, dict(start_at=row.start_at, end_at=row.end_at)):
            (own if row.activity_id == activity.id else busy).add(row.equipment_id)
    return dict(requirements=demand, staff=personnel(tx, activity),
                equipment=[dict(device(d), assigned=d.id in own, busy=d.id in busy) for d in inventory])


@router.get("/resources")
def resources(activity_id: str, request: Request):
    with transaction(request.app.state.engine) as tx:
        actor, _ = authenticate(tx, request)
        require_access(actor, ["COMMANDER"], activity_id)
        activity = tx.get(Activity, activity_id)
        if not activity:
            raise Problem(404, "NOT_FOUND", "活动不存在")
        return wire(resource_pool(tx, activity))


def reserve(tx, activity_id, plan, new_version, equipment_ids):
    # 调用方已按编号锁定设备并用最新快照核验候选，旧版本占用保留作追溯。
    query = select(Booking).where(Booking.activity_id == activity_id, Booking.released_at.is_(None))
    for row in tx.scalars(query.with_for_update()):
        row.released_at = now()
    for key in equipment_ids:
        tx.add(Booking(equipment_id=key, activity_id=activity_id, plan_version_id=new_version,
                       start_at=plan["start_at"], end_at=plan["end_at"]))
