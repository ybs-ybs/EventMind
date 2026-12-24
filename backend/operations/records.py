"""现场配置、投递和反馈记录。"""
from sqlalchemy import Column, Integer, JSON, String, select

from backend.core.scheduling import staff_conflict
from backend.core.db import Activity, Base, User, digest, now, uid
from backend.core.services import Problem


class Settings(Base):
    __tablename__ = "operation_settings"
    activity_id = Column(String(128), primary_key=True)
    staff_id = Column(String(128))
    qr_token = Column(String(128), nullable=False)
    opens_at = Column(String(32))
    closes_at = Column(String(32))


class Delivery(Base):
    __tablename__ = "deliveries"
    id = Column(String(128), primary_key=True)
    activity_id = Column(String(128), nullable=False, index=True)
    source_id = Column(String(128), nullable=False)
    plan_version_id = Column(String(128), nullable=False)
    recipient_id = Column(String(128), nullable=False, index=True)
    message = Column(String(500), nullable=False)
    created_at = Column(String(32), nullable=False)
    status = Column(String(16), nullable=False)
    attempts = Column(Integer, nullable=False)

    def notice(self):
        return dict(notification_id=self.id, activity_id=self.activity_id,
                    publication_id=self.source_id, plan_version_id=self.plan_version_id,
                    message=self.message, created_at=self.created_at)

    def view(self):
        return dict(self.notice(), recipient_id=self.recipient_id,
                    status=self.status, attempts=self.attempts)


class LogEntry(Base):
    __tablename__ = "operation_entries"
    id = Column(String(128), primary_key=True)
    activity_id = Column(String(128), nullable=False, index=True)
    actor_id = Column(String(128), nullable=False)
    target_id = Column(String(128), nullable=False)
    kind = Column(String(32), nullable=False)
    created_at = Column(String(32), nullable=False)
    details = Column(JSON, nullable=False)

    def view(self):
        return dict(entry_id=self.id, actor_id=self.actor_id, target_id=self.target_id,
                    kind=self.kind, created_at=self.created_at, details=self.details)


def log(tx, actor, aid, target, kind, **details):
    entry = LogEntry(id=uid("entry"), activity_id=aid, actor_id=actor.id,
                     target_id=target, kind=kind, created_at=now(), details=details)
    tx.add(entry)
    return entry.view()


def staff_for(tx, aid, staff_id=None):
    if staff_id:
        member = tx.get(User, staff_id, with_for_update=True)
        if member and member.role == "STAFF" and aid in member.activities:
            conflict = staff_conflict(tx, tx.get(Activity, aid), staff_id, lock=True)
            if conflict:
                raise Problem(409, "TASK_VERSION_CONFLICT", conflict)
            return member
        raise Problem(400, "INVALID_REQUEST", "引导员不在本活动工作人员名单内")
    config = tx.get(Settings, aid, with_for_update=True)
    if config and config.staff_id:
        return staff_for(tx, aid, config.staff_id)
    members = [u for u in tx.scalars(select(User).where(User.role == "STAFF")) if aid in u.activities]
    if len(members) != 1:
        raise Problem(503, "TEMPORARILY_UNAVAILABLE", "请先指定本活动的引导员")
    return staff_for(tx, aid, members[0].id)


def deliver(row, sender):
    if row.status == "DELIVERED":
        return
    row.attempts += 1
    try:
        # 默认站内投递。测试可注入暂时失败，失败记录随发布提交，供负责人重试。
        if sender:
            sender(row.notice(), row.recipient_id)
    except (TimeoutError, ConnectionError):
        row.status = "FAILED"
    else:
        row.status = "DELIVERED"


def notify(tx, aid, source, plan_id, recipients, message, sender):
    for recipient in set(recipients):
        item = Delivery(id=digest([source, recipient]), activity_id=aid, source_id=source,
                        plan_version_id=plan_id, recipient_id=recipient, message=message,
                        created_at=now(), attempts=0)
        deliver(item, sender)
        tx.add(item)
