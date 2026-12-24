"""AG-SCHED 与审批共用的确定性分配规则。输入仅为某一时段的不可变快照。"""
from backend.planning.contracts import Allocation, ResourcePool


def allocate(pool: ResourcePool, venue_id: str) -> Allocation:
    demand = pool["requirements"]
    staff = sorted(pool["staff"], key=lambda u: (not u["preferred"], not u["assigned"], u["staff_id"]))
    chosen = [s for s in staff if not s["reason"]][:demand["staff_count"]]
    devices = sorted(pool["equipment"],
                     key=lambda d: (not d["assigned"], d["venue_id"] is None, d["equipment_id"]))
    selected, rejected, gaps = [], [], []
    missing = demand["staff_count"] - len(chosen)
    if missing:
        gaps.append(f"工作人员缺 {missing} 人")
    for need in demand["equipment"]:
        remaining = need["count"]
        for item in devices:
            if item["kind"] != need["kind"]:
                continue
            if not item["available"]:
                reason = "设备停用"
            elif item["busy"]:
                reason = "其他活动同时段已占用"
            elif item["venue_id"] not in (None, venue_id):
                reason = "固定在其他场地"
            elif remaining:
                selected.append(item)
                remaining -= 1
                continue
            else:
                continue
            rejected.append(dict(equipment_id=item["equipment_id"], reason=reason))
        if remaining:
            gaps.append(f"{need['kind']}缺 {remaining} 台")
    return dict(requirements_version=demand["version"],
                staff=[dict(staff_id=s["staff_id"], version=s["version"]) for s in chosen],
                equipment=[dict(equipment_id=d["equipment_id"], version=d["version"],
                                kind=d["kind"], name=d["name"]) for d in selected],
                excluded_staff=[dict(staff_id=s["staff_id"], reason=s["reason"])
                                for s in staff if s["reason"]],
                excluded_equipment=rejected, shortages=gaps)


def verify_allocation(pool: ResourcePool, venue_id: str, previous: Allocation | None) -> Allocation:
    from .services import Problem

    current = allocate(pool, venue_id)
    if previous is None:
        # 旧候选未展示任何人员或设备，不能默默扩大审批范围。
        raise Problem(409, "PLAN_VERSION_CONFLICT", "旧候选缺少资源明细，请重新规划")
    if not pool["staff"]:
        raise Problem(503, "TEMPORARILY_UNAVAILABLE", "活动工作人员名单为空，请先配置人员")
    # 兼容原现场配置流程。没有自定义资源需求时，负责人显式指定的新引导员优先。
    # 日历更新后以最新覆盖结果为准。人员不变且仍可用时，允许恢复审批。
    selected = [s["staff_id"] for s in current["staff"]]
    original = [s["staff_id"] for s in previous["staff"]]
    override = (not current["requirements_version"]
                and any(s["preferred"] and s["staff_id"] in selected for s in pool["staff"]))
    if (current["shortages"] or current["requirements_version"] != previous["requirements_version"]
            or current["equipment"] != previous["equipment"]
            or (not override and selected != original)):
        raise Problem(409, "PLAN_VERSION_CONFLICT", "设备、人员或需求发生变化，请重新规划",
                      {"shortages": current["shortages"]})
    return current
