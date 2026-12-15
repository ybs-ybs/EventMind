"""影响分析只提供解释和通知建议，实际接收人由发布规则决定。"""
from collections.abc import Mapping
from typing import get_args, get_type_hints

from backend.planning.contracts import (
    AffectedActivity, AgentContext, ImpactInput, ImpactOutput, NotificationTarget,
)

_ROLES = get_args(get_type_hints(NotificationTarget)["role"])


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def parse_impact(value: object, known: set[str]) -> ImpactOutput | None:
    if not isinstance(value, Mapping):
        return None
    activities = value.get("affected_activities")
    targets = value.get("notification_targets")
    if not isinstance(activities, list) or not isinstance(targets, list):
        return None

    if not activities and targets:
        return None
    affected: list[AffectedActivity] = []
    for item in activities:
        if not isinstance(item, Mapping):
            return None
        aid, relation, reason = item.get("activity_id"), item.get("relation"), item.get("reason")
        if not (_text(aid) and aid in known and _text(relation) and _text(reason)):
            return None
        affected.append(dict(activity_id=aid, relation=relation, reason=reason))

    suggestions: list[NotificationTarget] = []
    for item in targets:
        if not isinstance(item, Mapping):
            return None
        role, count = item.get("role"), item.get("count")
        if role not in _ROLES or type(count) is not int or count < 0:
            return None
        suggestions.append(dict(role=role, count=count))
    return dict(affected_activities=affected, notification_targets=suggestions)


def run(payload: ImpactInput, ctx: AgentContext) -> ImpactOutput:
    """优先使用快照内可追溯的模型证据，缺失时按故障场地保守估计。"""
    empty: ImpactOutput = dict(affected_activities=[], notification_targets=[])
    if not isinstance(payload, Mapping):
        return empty
    incident, snapshot = payload.get("incident"), payload.get("snapshot")
    if not isinstance(incident, Mapping) or not isinstance(snapshot, Mapping):
        return empty
    venue = incident.get("venue_id")
    if not _text(venue):
        return empty

    plan = snapshot.get("plan")
    reservations = snapshot.get("reservations")
    known: set[str] = set()
    direct: dict[str, AffectedActivity] = {}
    attendees = 0
    for row in [plan, *(reservations if isinstance(reservations, list) else [])]:
        if not isinstance(row, Mapping):
            continue
        aid = row.get("activity_id")
        if not _text(aid):
            continue
        known.add(aid)
        if row.get("venue_id") != venue or aid in direct:
            continue
        source = "当前计划" if row is plan else "场地预约"
        direct[aid] = dict(activity_id=aid, relation="DIRECT",
                           reason=f"{source}使用故障场地 {venue}，需核实安排。")
        if row is plan:
            count = row.get("expected_attendees")
            if type(count) is int and count > 0:
                attendees = count

    if isinstance(ctx, Mapping):
        result = parse_impact(ctx.get("model_output"), known)
        if result is not None:
            return result
    if not direct:
        return empty

    # 每次故障建议通知一名场地管理员和一名指挥负责人。预约不含人数。
    targets: list[NotificationTarget] = [
        dict(role="VENUE_MANAGER", count=1),
        dict(role="COMMANDER", count=1),
    ]
    if attendees:
        targets.append(dict(role="PARTICIPANT", count=attendees))
    return dict(affected_activities=list(direct.values()), notification_targets=targets)
