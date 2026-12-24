from datetime import datetime

from sqlalchemy import select

from backend.core.db import Activity, Reservation, User, digest, now, uid
from backend.core.services import (Problem, audit, get_candidate_for_decision, read_planning_snapshot,
                                   record_candidate_decision, validate_venue)
from backend.core.allocation import verify_allocation
from backend.core.resources import reserve
from .records import log, notify
from .models import Approval, Publication, Task


def notify_shared_venue(tx, snapshot, publication, sender):
    """同一故障场地、交叠时段的其他活动只提醒负责人核实，不公开内部换场内容。"""
    plan = snapshot["plan"]
    parse = datetime.fromisoformat
    affected = {r["activity_id"] for r in snapshot["reservations"]
                if r["venue_id"] == plan["venue_id"]
                and parse(r["start_at"]) < parse(plan["end_at"])
                and parse(plan["start_at"]) < parse(r["end_at"])}
    if not affected:
        return
    commanders = list(tx.scalars(select(User).where(User.role == "COMMANDER")))
    for aid in sorted(affected):
        other = tx.get(Activity, aid)
        if not other or other.published["venue"]["venue_id"] != plan["venue_id"]:
            continue
        notify(tx, aid, digest([publication.id, aid]), other.published["plan_version_id"],
               [u.id for u in commanders if aid in u.activities],
               "共用场地出现异常，请核对本活动场地及日程。当前安排未自动变更。", sender)


def publish(tx, activity_id, snapshot, proposal, approval, sender, allocation, actor):
    """使用调用方的事务，版本、占用、发布和派单一并提交。"""
    activity = tx.get(Activity, activity_id)
    plan = snapshot["plan"]
    venue_id = proposal["to_venue_id"]
    venue = next(v for v in snapshot["venues"] if v["venue_id"] == venue_id)
    reservation = tx.get(Reservation, (activity_id, plan["venue_id"], plan["start_at"]),
                         with_for_update=True)
    if not reservation or reservation.end_at != plan["end_at"]:
        raise Problem(409, "PLAN_VERSION_CONFLICT", "原场地占用已改变")
    reservation.venue_id = venue_id
    previous = activity.published
    current = dict(plan_version_id=uid("plan"), version=previous["version"] + 1,
                   venue=dict(venue_id=venue_id, name=venue["name"]), published_at=approval.decided_at,
                   announcement=f"活动已换场，请前往{venue['name']}")
    activity.published = current
    staff_ids = [item["staff_id"] for item in allocation["staff"]]
    reserve(tx, activity_id, plan, current["plan_version_id"],
            [item["equipment_id"] for item in allocation["equipment"]])
    guests = tx.scalars(select(User).where(User.role == "PARTICIPANT"))
    recipients = staff_ids + [u.id for u in guests if activity_id in u.activities]
    publication = Publication(id=uid("pub"), activity_id=activity_id, approval_id=approval.id,
                              version=current["version"], previous=previous, published=current,
                              recipients=recipients)
    tx.add(publication)
    notify(tx, activity_id, publication.id, current["plan_version_id"], recipients,
           current["announcement"], sender)
    if any(v["venue_id"] == plan["venue_id"] and not v["available"] for v in snapshot["venues"]):
        notify_shared_venue(tx, snapshot, publication, sender)
    for index, staff_id in enumerate(staff_ids):
        task_id, source = uid("task"), publication.id
        title = f"到{venue['name']}引导入场"
        if index:
            # tasks.publication_id 唯一，增派任务沿用主动派单来源，保留与本次发布的关联。
            entry = log(tx, actor, activity_id, task_id, "DISPATCH", staff_id=staff_id,
                        title=title, plan_version_id=current["plan_version_id"], publication_id=publication.id)
            source = entry["entry_id"]
        tx.add(Task(id=task_id, publication_id=source, activity_id=activity_id,
                    staff_id=staff_id, plan_version_id=current["plan_version_id"], venue_id=venue_id,
                    title=title, status="ASSIGNED", version=1))
    return dict(publication_id=publication.id, published_plan_version_id=current["plan_version_id"])


def decide(tx, actor, activity_id, body, trace, sender=None):
    candidate = get_candidate_for_decision(tx, activity_id, body.candidate_id)
    if candidate["status"] != "PENDING_REVIEW":
        raise Problem(409, "CANDIDATE_ALREADY_DECIDED", "候选已处理")
    snapshot = read_planning_snapshot(tx, activity_id)
    if not (body.expected_plan_version_id == candidate["base_plan_version_id"]
            == snapshot["plan"]["plan_version_id"]):
        raise Problem(409, "PLAN_VERSION_CONFLICT", "计划已更新，请刷新")
    approval = Approval(id=uid("appr"), activity_id=activity_id, actor_id=actor.id,
                        candidate_id=body.candidate_id, decision=body.decision,
                        comment=body.comment, decided_at=now())
    result = dict(approval_id=approval.id, candidate_id=body.candidate_id,
                  decision=body.decision, decided_at=approval.decided_at)
    if body.decision == "APPROVE":
        proposal = {k: candidate[k] for k in ("to_venue_id", "start_at", "end_at")}
        check = validate_venue(snapshot, proposal)
        if not check["passed"]:
            raise Problem(422, "RULE_VIOLATION", "场地条件已变化，请重新规划",
                          {"violations": check["violations"]})
        if candidate["rule_version_id"] != snapshot["rule_version_id"]:
            raise Problem(409, "PLAN_VERSION_CONFLICT", "校规版本已更新，请重新规划")
        allocation = verify_allocation(snapshot["resources"], proposal["to_venue_id"],
                                       candidate.get("allocation"))
        result.update(publish(tx, activity_id, snapshot, proposal, approval, sender, allocation, actor))
    record_candidate_decision(tx, activity_id, body.candidate_id, "PENDING_REVIEW", body.decision)
    tx.add(approval)
    audit(tx, activity_id, actor.id, body.decision, approval.id, trace)
    return result
