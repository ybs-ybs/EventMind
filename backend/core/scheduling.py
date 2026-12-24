"""活动间的时间约束。未配置人员日历的旧活动继续使用原名单。"""
from datetime import datetime

from sqlalchemy import JSON, Column, Integer, String, select

from .db import Activity, Base, User
from .services import Problem


class Draft(Base):
    __tablename__ = "activity_drafts"
    id = Column(String(128), primary_key=True)
    scope_id = Column(String(128), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    data = Column(JSON, nullable=False)


class Availability(Base):
    __tablename__ = "staff_availability"
    activity_id = Column(String(128), primary_key=True)
    staff_id = Column(String(128), primary_key=True)
    version = Column(Integer, nullable=False)
    windows = Column(JSON, nullable=False)


class Dependency(Base):
    __tablename__ = "activity_dependencies"
    activity_id = Column(String(128), primary_key=True)
    predecessor_id = Column(String(128), primary_key=True, index=True)


class VenueScope(Base):
    __tablename__ = "venue_scopes"
    venue_id = Column(String(128), primary_key=True)
    scope_id = Column(String(128), nullable=False, index=True)


def overlaps(a, b):
    parse = datetime.fromisoformat
    return (parse(a["start_at"]) < parse(b["end_at"])
            and parse(b["start_at"]) < parse(a["end_at"]))


def covers(windows, info):
    parse = datetime.fromisoformat
    if windows is None:
        return True
    # 相邻区间可以连续覆盖整场活动。
    cursor = parse(info["start_at"])
    for w in windows:
        if parse(w["start_at"]) > cursor:
            break
        cursor = max(cursor, parse(w["end_at"]))
    return cursor >= parse(info["end_at"])


def staff_status(tx, activity, staff_id, *, lock=False):
    """派单、替补和 AG-SCHED 共用同一种可用性判定。"""
    from backend.operations.models import Task

    if lock:
        tx.get(User, staff_id, with_for_update=True)
    calendar = tx.get(Availability, (activity.id, staff_id), with_for_update=lock)
    reason, assigned = None, False
    if calendar and not covers(calendar.windows, activity.info):
        reason = "工作人员可用时间未覆盖活动时段"
    query = select(Task).where(Task.staff_id == staff_id, Task.status != "COMPLETED")
    for task in tx.scalars(query.with_for_update() if lock else query):
        other = tx.get(Activity, task.activity_id, with_for_update=lock)
        if (not other or task.plan_version_id != other.published["plan_version_id"]
                or not overlaps(activity.info, other.info)):
            continue
        if task.status == "REASSIGNED":
            reason = "同时段已登记缺席"
            break
        if other.id != activity.id:
            reason = "工作人员在其他活动已有同时段任务"
        else:
            assigned = True
    return dict(staff_id=staff_id, assigned=assigned, version=calendar.version if calendar else 0,
                reason=reason)


def staff_conflict(tx, activity, staff_id, *, lock=False):
    return staff_status(tx, activity, staff_id, lock=lock)["reason"]


def check_predecessors(tx, actor, ids, start_at, activity_id=None):
    if len(ids) != len(set(ids)) or activity_id in ids:
        raise Problem(400, "INVALID_REQUEST", "前置活动不能重复或包含自身")
    for key in sorted(ids):
        if key not in actor.activities:
            raise Problem(403, "FORBIDDEN", "无权关联该前置活动")
        prior = tx.get(Activity, key)
        if not prior:
            raise Problem(404, "NOT_FOUND", "前置活动不存在")
        # 已发布的活动时段不可变。严格正时长且每条边向时间前方延伸，因而不可能成环。
        if datetime.fromisoformat(prior.info["end_at"]) > datetime.fromisoformat(start_at):
            raise Problem(422, "RULE_VIOLATION", "活动开始前，前置活动必须已结束")
