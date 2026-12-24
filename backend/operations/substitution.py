"""按活动时段筛查替补人选，负责人批准时重新检查。"""
from datetime import datetime

from sqlalchemy import select

from backend.core.db import Activity, User, uid
from backend.core.scheduling import staff_conflict
from backend.core.services import Problem
from .models import Task
from .records import LogEntry, Settings, log, notify


def current_task(tx, activity, task_id, version):
    task = tx.get(Task, task_id, with_for_update=True)
    if not task or task.activity_id != activity.id:
        raise Problem(404, "NOT_FOUND", "未找到本活动任务")
    if task.version != version or task.plan_version_id != activity.published["plan_version_id"]:
        raise Problem(409, "TASK_VERSION_CONFLICT", "任务或计划已更新，请重新选择")
    if task.status not in ("ASSIGNED", "ACCEPTED"):
        raise Problem(409, "INVALID_TASK_TRANSITION", "只能替换尚未到岗的任务")
    return task


def shortlist(tx, activity, task):
    parse = datetime.fromisoformat
    start, end = (parse(activity.info[k]) for k in ("start_at", "end_at"))
    busy = set()
    absent = {task.staff_id}
    for item, other in tx.execute(select(Task, Activity).join(Activity, Task.activity_id == Activity.id)):
        if item.plan_version_id != other.published["plan_version_id"]:
            continue
        if parse(other.info["start_at"]) >= end or parse(other.info["end_at"]) <= start:
            continue
        if item.status == "REASSIGNED":
            absent.add(item.staff_id)
        elif item.status != "COMPLETED":
            busy.add(item.staff_id)
    eligible, excluded = [], []
    for staff in tx.scalars(select(User).where(User.role == "STAFF").order_by(User.id)):
        if activity.id not in staff.activities:
            continue
        conflict = staff_conflict(tx, activity, staff.id)
        if conflict:
            excluded.append(dict(staff_id=staff.id, reason=conflict))
        elif staff.id in absent or staff.id in busy:
            excluded.append(dict(staff_id=staff.id, reason="缺席" if staff.id in absent else "已有同时段任务"))
        else:
            eligible.append(staff.id)
    return eligible, excluded


def propose(tx, actor, activity, body):
    task = current_task(tx, activity, body.task_id, body.expected_version)
    eligible, excluded = shortlist(tx, activity, task)
    return log(tx, actor, activity.id, task.id, "SUBSTITUTION_PROPOSED" if eligible else "NO_SUBSTITUTE",
               version=task.version, previous_staff_id=task.staff_id, comment=body.comment,
               plan_version_id=task.plan_version_id, eligible=eligible, excluded=excluded,
               recommended=eligible[0] if eligible else None,
               reason="属于本活动且时段空闲，同条件按人员编号排序" if eligible else "没有空闲替补，需人工协调")


def decide_substitution(tx, actor, activity, body, sender):
    entry = tx.get(LogEntry, body.entry_id, with_for_update=True)
    if not entry or entry.activity_id != activity.id or entry.kind != "SUBSTITUTION_PROPOSED":
        raise Problem(404, "NOT_FOUND", "未找到本活动替补建议")
    earlier = tx.scalar(select(LogEntry).where(LogEntry.target_id == entry.id,
                        LogEntry.kind.in_(["SUBSTITUTION_APPROVED", "SUBSTITUTION_REJECTED"])).with_for_update())
    if earlier:
        raise Problem(409, "CANDIDATE_ALREADY_DECIDED", "替补建议已处理")
    if body.decision == "REJECT":
        if not (body.comment or "").strip():
            raise Problem(400, "INVALID_REQUEST", "请填写驳回意见")
        return log(tx, actor, activity.id, entry.id, "SUBSTITUTION_REJECTED", comment=body.comment)
    staff_id = body.staff_id or entry.details["recommended"]
    if staff_id not in entry.details["eligible"]:
        raise Problem(400, "INVALID_REQUEST", "请选择建议中的可用人员")
    tx.get(User, staff_id, with_for_update=True)
    task = current_task(tx, activity, entry.target_id, entry.details["version"])
    if (staff_conflict(tx, activity, staff_id, lock=True)
            or staff_id not in shortlist(tx, activity, task)[0]):
        raise Problem(409, "TASK_VERSION_CONFLICT", "替补人员已不可用，请重新筛选")
    task.status = "REASSIGNED"
    task.version += 1
    key = uid("task")
    command = log(tx, actor, activity.id, key, "DISPATCH", staff_id=staff_id,
                  plan_version_id=task.plan_version_id, title=task.title, replaces=task.id)
    tx.add(Task(id=key, activity_id=activity.id, staff_id=staff_id, title=task.title,
                plan_version_id=task.plan_version_id, venue_id=task.venue_id,
                publication_id=command["entry_id"], version=1, status="ASSIGNED"))
    cfg = tx.get(Settings, activity.id)
    if cfg and cfg.staff_id == task.staff_id:
        cfg.staff_id = staff_id
    notify(tx, activity.id, command["entry_id"], task.plan_version_id, [staff_id],
           "请替补执行任务：" + task.title, sender)
    notify(tx, activity.id, command["entry_id"], task.plan_version_id, [task.staff_id],
           "原任务已改派，无需到岗：" + task.title, sender)
    return log(tx, actor, activity.id, entry.id, "SUBSTITUTION_APPROVED", previous_task_id=task.id,
               task_id=key, staff_id=staff_id, comment=body.comment)
