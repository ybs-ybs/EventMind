from backend.core.allocation import allocate
from backend.core.services import validate_venue
from backend.planning.contracts import AgentContext, ScheduleInput, ScheduleOutput


def run(payload: ScheduleInput, ctx: AgentContext) -> ScheduleOutput:
    snapshot = payload["snapshot"]
    plan = snapshot["plan"]
    results = []
    for venue in sorted(snapshot["venues"], key=lambda v: v["venue_id"]):
        key = venue["venue_id"]
        if key == payload["exclude_venue_id"]:
            continue
        proposal = dict(to_venue_id=key, start_at=plan["start_at"], end_at=plan["end_at"])
        check = validate_venue(snapshot, proposal)
        item = dict(venue_id=key, feasible=check["passed"], rank=len(results) + 1)
        if not check["passed"]:
            item["exclusion_reason"] = check["violations"][0]["rule_id"]
        if "resources" in snapshot:
            item["allocation"] = allocate(snapshot["resources"], key)
            if item["feasible"] and item["allocation"]["shortages"]:
                item.update(feasible=False, exclusion_reason="UNAVAILABLE")
        results.append(item)
    return dict(candidates=results, searched_venue_ids=[v["venue_id"] for v in results],
                no_solution=not any(v["feasible"] for v in results))
