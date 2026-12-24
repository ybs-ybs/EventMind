from datetime import datetime

from sqlalchemy import select

from .db import Activity, Audit, Candidate, IncidentRow, PlanningJob, Reservation, Venue, digest, now, uid


class Problem(Exception):
    def __init__(self, status, code, message, details=None):
        self.details = details
        self.status, self.code, self.message = status, code, message


def require_access(actor, roles, activity_id, venue_id=None):
    if (actor.role not in roles or activity_id not in actor.activities
            or (venue_id and venue_id not in actor.venues)):
        raise Problem(403, "FORBIDDEN", "无权访问该活动或场地")
    return actor


def record(tx, kind, activity_id, key):
    model = {"incident": IncidentRow, "job": PlanningJob, "candidate": Candidate}[kind]
    row = tx.get(model, key, with_for_update=tx.info["write"])
    if not row or row.activity_id != activity_id:
        raise Problem(404, "NOT_FOUND", "当前活动下找不到该记录")
    return row


def audit(tx, activity_id, actor_id, action, target, request_id):
    tx.add(Audit(id=uid("audit"), activity_id=activity_id,
                  data=dict(actor_id=actor_id, action=action, target=target,
                            request_id=request_id, created_at=now())))


def read_planning_snapshot(tx, activity_id):
    item = tx.get(Activity, activity_id, with_for_update=tx.info["write"])
    if not item:
        raise Problem(404, "NOT_FOUND", "活动不存在")
    venue_query = select(Venue).order_by(Venue.id)
    venues = list(tx.scalars(venue_query.with_for_update() if tx.info["write"] else venue_query))
    query = (select(Reservation).where(Reservation.activity_id != activity_id)
                              .order_by(Reservation.activity_id, Reservation.venue_id, Reservation.start_at))
    reservations = tx.scalars(query.with_for_update() if tx.info["write"] else query)
    info = item.info
    snapshot = dict(
        plan=dict(activity_id=activity_id, plan_version_id=item.published["plan_version_id"],
                  venue_id=item.published["venue"]["venue_id"], start_at=info["start_at"],
                  end_at=info["end_at"], expected_attendees=info["expected_attendees"]),
        rule_version_id=item.rules,
        venues=[dict(venue_id=v.id, name=v.name, capacity=v.capacity, available=v.available) for v in venues],
        reservations=[dict(activity_id=r.activity_id, venue_id=r.venue_id, start_at=r.start_at,
                           end_at=r.end_at) for r in reservations])
    from .resources import resource_pool
    snapshot["resources"] = resource_pool(tx, item)
    snapshot["resource_snapshot_id"] = "snap-" + digest([snapshot, [v.version for v in venues]])
    return snapshot


def validate_venue(snapshot, proposal):
    plan = snapshot["plan"]
    key = proposal["to_venue_id"]
    venue = next((v for v in snapshot["venues"] if v["venue_id"] == key), None)
    issues = []

    def reject(rule, field, message):
        issues.append(dict(rule_id=rule, rule_version_id=snapshot["rule_version_id"],
                           field=field, reason=message))

    if any(proposal[k] != plan[k] for k in ("start_at", "end_at")):
        reject("FIXED_TIME", "startAt", "换场须保留原时段")
    if not venue or not venue["available"] or key == plan["venue_id"]:
        reject("UNAVAILABLE", "toVenueId", "场地不可用")
    elif venue["capacity"] < plan["expected_attendees"]:
        reject("CAPACITY_TOO_SMALL", "toVenueId", "场地容量不足")
    parse = datetime.fromisoformat
    for r in snapshot["reservations"]:
        if (r["venue_id"] == key and parse(r["start_at"]) < parse(proposal["end_at"])
                and parse(proposal["start_at"]) < parse(r["end_at"])):
            reject("OCCUPIED", "toVenueId", f"与 {r['activity_id']} 的占用时段重叠")
    return dict(passed=not issues, violations=issues)


def get_candidate_for_decision(tx, activity_id, candidate_id):
    return record(tx, "candidate", activity_id, candidate_id).data


def record_candidate_decision(tx, activity_id, candidate_id, expected_status, decision):
    row = record(tx, "candidate", activity_id, candidate_id)
    if expected_status != "PENDING_REVIEW" or row.data["status"] != expected_status:
        raise Problem(409, "CANDIDATE_ALREADY_DECIDED", "候选已处理")
    status = {"APPROVE": "APPROVED", "REJECT": "REJECTED"}[decision]
    row.data = {**row.data, "status": status}
    return row.data
