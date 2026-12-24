"""负责人以已有活动为授权范围策划新活动。草稿不占用场地，不进入参与者视图。"""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field, model_validator
from sqlalchemy import select

from .db import Activity, Reservation, User, Venue, now, transaction, uid
from .request_helpers import Body, authenticate, once, wire
from .scheduling import (Availability, Dependency, Draft, VenueScope, check_predecessors,
                         overlaps, staff_conflict)
from .services import Problem, audit, require_access

router = APIRouter(prefix="/api/v1/activities/{activity_id}", tags=["BE-1"])
Id = Annotated[str, Field(min_length=1, max_length=128, pattern=r"\S")]
Count = Annotated[int, Field(strict=True, ge=1, le=2147483647)]
Version = Annotated[int, Field(strict=True, ge=0, le=2147483647)]
Timestamp = Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")]
Ids = Annotated[list[Id], Field(max_length=100)]


class Window(Body):
    start_at: Timestamp
    end_at: Timestamp

    @model_validator(mode="after")
    def ordered(self):
        if datetime.fromisoformat(self.start_at) >= datetime.fromisoformat(self.end_at):
            raise ValueError("结束时间必须晚于开始时间")
        return self


class DraftInput(Window):
    draft_id: Id | None = None
    expected_version: Version
    name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    expected_attendees: Count
    venue_id: Id
    member_ids: Ids
    predecessor_ids: Ids


class LaunchInput(Body):
    draft_id: Id
    expected_version: Count


class VenueInput(Body):
    venue_id: Id | None = None
    expected_version: Version
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    capacity: Count
    available: bool = Field(strict=True)


class AvailabilityInput(Body):
    staff_id: Id
    expected_version: Version
    windows: list[Window] | None = Field(max_length=100)


class DependencyInput(Body):
    expected_predecessor_ids: Ids
    predecessor_ids: Ids


def change(request, aid, op, body, action):
    with transaction(request.app.state.engine, True) as tx:
        actor, _ = authenticate(tx, request)
        require_access(actor, ["COMMANDER"], aid)
        activity = tx.get(Activity, aid, with_for_update=True)
        if not activity:
            raise Problem(404, "NOT_FOUND", "活动不存在")

        def perform():
            target, result = action(tx, actor, activity)
            audit(tx, aid, actor.id, op, target, request.state.trace)
            return result

        return wire(once(tx, request, actor, op, aid, body.model_dump(), perform))


def check_version(actual, expected):
    if actual != expected:
        raise Problem(409, "PLAN_VERSION_CONFLICT", "数据已更新，请刷新后重试")


def scoped_draft(tx, aid, key, version):
    row = tx.get(Draft, key, with_for_update=True)
    if not row or row.scope_id != aid:
        raise Problem(404, "NOT_FOUND", "找不到此活动范围内的草稿")
    check_version(row.version, version)
    return row


def roster(tx, aid, ids, venue_id, lock=False):
    if len(ids) != len(set(ids)):
        raise Problem(400, "INVALID_REQUEST", "成员重复")
    members = []
    for key in sorted(ids):
        user = tx.get(User, key, with_for_update=lock)
        if not user or aid not in user.activities or user.role == "COMMANDER":
            raise Problem(403, "FORBIDDEN", "只能选择当前活动内的非负责人账号")
        if user.role == "VENUE_MANAGER" and venue_id not in user.venues:
            raise Problem(403, "FORBIDDEN", "场地管理员未获该场地授权")
        members.append(user)
    if not any(u.role == "STAFF" for u in members):
        raise Problem(400, "INVALID_REQUEST", "至少选择一名工作人员")
    return members


def draft_view(row):
    return dict(row.data, draft_id=row.id, version=row.version)


@router.post("/drafts")
def save_draft(activity_id: str, body: DraftInput, request: Request):
    def save(tx, actor, activity):
        if body.draft_id:
            row = scoped_draft(tx, activity_id, body.draft_id, body.expected_version)
        else:
            check_version(0, body.expected_version)
            row = Draft(id=uid("draft"), scope_id=activity_id, version=0)
        if not tx.get(Venue, body.venue_id):
            raise Problem(404, "NOT_FOUND", "场地不存在")
        roster(tx, activity_id, body.member_ids, body.venue_id)
        check_predecessors(tx, actor, body.predecessor_ids, body.start_at)
        row.data = body.model_dump(exclude={"draft_id", "expected_version"})
        row.version += 1
        tx.add(row)
        return row.id, draft_view(row)
    return change(request, activity_id, "saveDraft", body, save)


@router.post("/drafts/discard")
def discard_draft(activity_id: str, body: LaunchInput, request: Request):
    def discard(tx, actor, activity):
        row = scoped_draft(tx, activity_id, body.draft_id, body.expected_version)
        tx.delete(row)
        return row.id, dict(draft_id=row.id)
    return change(request, activity_id, "discardDraft", body, discard)


@router.post("/drafts/publish", status_code=201)
def publish_draft(activity_id: str, body: LaunchInput, request: Request):
    def publish(tx, actor, activity):
        row = scoped_draft(tx, activity_id, body.draft_id, body.expected_version)
        data = row.data
        check_predecessors(tx, actor, data["predecessor_ids"], data["start_at"])
        members = roster(tx, activity_id, data["member_ids"], data["venue_id"], True)
        venue = tx.get(Venue, data["venue_id"], with_for_update=True)
        if not venue or not venue.available or venue.capacity < data["expected_attendees"]:
            raise Problem(422, "RULE_VIOLATION", "场地不可用或容量不足")
        bookings = select(Reservation).where(Reservation.venue_id == venue.id).with_for_update()
        if any(overlaps(data, dict(start_at=r.start_at, end_at=r.end_at)) for r in tx.scalars(bookings)):
            raise Problem(422, "RULE_VIOLATION", "场地已有同时段活动")
        aid = uid("act")
        info = dict(activity_id=aid, name=data["name"], time_zone=activity.info["time_zone"],
                    start_at=data["start_at"], end_at=data["end_at"],
                    expected_attendees=data["expected_attendees"])
        plan = dict(plan_version_id=uid("plan"), version=1, published_at=now(),
                    venue=dict(venue_id=venue.id, name=venue.name), announcement="活动安排已发布")
        tx.add(Activity(id=aid, info=info, published=plan, rules=activity.rules))
        tx.add(Reservation(activity_id=aid, venue_id=venue.id,
                           start_at=data["start_at"], end_at=data["end_at"]))
        for user in [actor, *members]:
            user.activities = [*user.activities, aid]
        for key in data["predecessor_ids"]:
            tx.add(Dependency(activity_id=aid, predecessor_id=key))
        tx.delete(row)
        audit(tx, aid, actor.id, "initialPublication", row.id, request.state.trace)
        return aid, dict(activity=info, published_plan=plan)
    return change(request, activity_id, "publishDraft", body, publish)


def venue_view(venue):
    return dict(venue_id=venue.id, name=venue.name, capacity=venue.capacity,
                available=venue.available, version=venue.version)


@router.post("/venues")
def save_venue(activity_id: str, body: VenueInput, request: Request):
    def save(tx, actor, activity):
        if body.venue_id:
            venue = tx.get(Venue, body.venue_id, with_for_update=True)
            if not venue:
                raise Problem(404, "NOT_FOUND", "场地不存在")
            scope = tx.get(VenueScope, venue.id)
            allowed = (scope.scope_id in actor.activities if scope else
                       activity.published["venue"]["venue_id"] == venue.id)
            if not allowed:
                raise Problem(403, "FORBIDDEN", "只能维护本活动当前场地或自己负责的资源")
            if not scope:
                tx.add(VenueScope(venue_id=venue.id, scope_id=activity_id))
            check_version(venue.version, body.expected_version)
            bookings = select(Reservation).where(Reservation.venue_id == venue.id).with_for_update()
            for r in tx.scalars(bookings):
                if r.activity_id not in actor.activities:
                    raise Problem(403, "FORBIDDEN", "场地已被其他授权范围的活动使用")
                other = tx.get(Activity, r.activity_id)
                if (not other or body.name != venue.name or body.capacity < other.info["expected_attendees"]
                        or (venue.available and not body.available)):
                    raise Problem(422, "RULE_VIOLATION", "不能破坏已发布的场地安排，故障请上报异常")
        else:
            check_version(0, body.expected_version)
            venue = Venue(id=uid("venue"), version=0)
            tx.add(VenueScope(venue_id=venue.id, scope_id=activity_id))
        venue.name, venue.capacity, venue.available = body.name, body.capacity, body.available
        venue.version += 1
        tx.add(venue)
        return venue.id, venue_view(venue)
    return change(request, activity_id, "saveVenue", body, save)


def calendar_view(tx, activity, staff_id, calendar):
    conflict = staff_conflict(tx, activity, staff_id)
    return dict(staff_id=staff_id, version=calendar.version if calendar else 0,
                windows=calendar.windows if calendar else None, available=not conflict, reason=conflict)


@router.post("/availability")
def availability(activity_id: str, body: AvailabilityInput, request: Request):
    def save(tx, actor, activity):
        user = tx.get(User, body.staff_id, with_for_update=True)
        if not user or user.role != "STAFF" or activity_id not in user.activities:
            raise Problem(403, "FORBIDDEN", "非本活动工作人员")
        row = tx.get(Availability, (activity_id, user.id), with_for_update=True)
        check_version(row.version if row else 0, body.expected_version)
        windows = body.model_dump()["windows"]
        if windows:
            windows.sort(key=lambda w: w["start_at"])
            if any(overlaps(a, b) for a, b in zip(windows, windows[1:])):
                raise Problem(400, "INVALID_REQUEST", "可用时间段不能重叠")
        if not row:
            row = Availability(activity_id=activity_id, staff_id=user.id, version=0)
        row.windows = windows
        row.version += 1
        tx.add(row)
        tx.flush()
        return user.id, calendar_view(tx, activity, user.id, row)
    return change(request, activity_id, "setAvailability", body, save)


@router.post("/dependencies")
def dependencies(activity_id: str, body: DependencyInput, request: Request):
    def save(tx, actor, activity):
        check_predecessors(tx, actor, body.predecessor_ids, activity.info["start_at"], activity_id)
        query = select(Dependency).where(Dependency.activity_id == activity_id).with_for_update()
        existing = {d.predecessor_id: d for d in tx.scalars(query)}
        if not set(existing).issubset(actor.activities):
            raise Problem(403, "FORBIDDEN", "无权修改其他范围的依赖")
        check_version(sorted(existing), sorted(body.expected_predecessor_ids))
        for key in existing.keys() - set(body.predecessor_ids):
            tx.delete(existing[key])
        for key in set(body.predecessor_ids) - existing.keys():
            tx.add(Dependency(activity_id=activity_id, predecessor_id=key))
        return activity_id, dict(predecessor_ids=sorted(body.predecessor_ids))
    return change(request, activity_id, "setDependencies", body, save)


@router.get("/management")
def management(activity_id: str, request: Request):
    with transaction(request.app.state.engine) as tx:
        actor, _ = authenticate(tx, request)
        require_access(actor, ["COMMANDER"], activity_id)
        activity = tx.get(Activity, activity_id)
        if not activity:
            raise Problem(404, "NOT_FOUND", "活动不存在")
        members = [u for u in tx.scalars(select(User).order_by(User.id))
                   if activity_id in u.activities and u.role != "COMMANDER"]
        drafts = tx.scalars(select(Draft).where(Draft.scope_id == activity_id).order_by(Draft.id))
        edges = select(Dependency).where(Dependency.activity_id.in_(actor.activities),
                                        Dependency.predecessor_id.in_(actor.activities))
        links = list(tx.scalars(edges))
        bookings = select(Reservation).order_by(Reservation.venue_id, Reservation.start_at)
        return wire(dict(
            drafts=[draft_view(d) for d in drafts],
            members=[dict(user_id=u.id, role=u.role, venue_ids=u.venues) for u in members],
            availability=[calendar_view(tx, activity, u.id, tx.get(Availability, (activity_id, u.id)))
                          for u in members if u.role == "STAFF"],
            venues=[venue_view(v) for v in tx.scalars(select(Venue).order_by(Venue.id))],
            reservations=[dict(venue_id=r.venue_id, start_at=r.start_at, end_at=r.end_at,
                               activity_id=r.activity_id if r.activity_id in actor.activities else None)
                          for r in tx.scalars(bookings)],
            predecessor_ids=sorted(d.predecessor_id for d in links if d.activity_id == activity_id),
            successor_ids=sorted(d.activity_id for d in links if d.predecessor_id == activity_id)))
