"""从 HTTP 到调度、审批、任务和占用记录的集成验证。"""
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.core.db import Venue, transaction
from backend.core.resources import Booking
from backend.core.test_platform import ACT, INCIDENT, REPORT, call, login, plan
from backend.operations.test_extensions import member
from backend.operations.test_field import TASK, post
from backend.operations.test_flow import APPROVE, PATH, app, proposal

EX = json.loads(Path("frontend/mocks/resources.json").read_text(encoding="utf8"))
DEVICE = EX["saveEquipment"]
NEEDS = EX["setResourceRequirements"]


def pool(c, boss):
    return call(c, "GET", ACT + "/resources", 200, boss)


def job(c, boss):
    event = call(c, "POST", ACT + "/incidents", 201, login(c, "venue-manager"), INCIDENT, REPORT)
    return plan(c, boss, event["incidentId"])


def test_multiple_staff_and_fixed_equipment(app):
    with TestClient(app) as c:
        with transaction(app.state.engine, True) as tx:
            member(tx, "other")
            member(tx, "absent")
            tx.add(Venue(id="venue-c", name="备用 C", capacity=820))
        boss = login(c, "commander")
        post(c, boss, "/availability", "setAvailability",
             dict(staffId="demo-absent", windows=[], expectedVersion=0), 200)
        eq = post(c, boss, "/equipment", "saveEquipment", dict(DEVICE, venueId="venue-b"), 200)
        post(c, boss, "/resource-requirements", "setResourceRequirements", dict(NEEDS, staffCount=2), 200)
        result = job(c, boss)
        assert len(result["candidateIds"]) == 1
        options = {o["venueId"]: o["allocation"] for o in result["resourceOptions"]}
        assert options["venue-c"]["shortages"] and options["venue-c"]["excludedEquipment"]
        key = result["candidateIds"][0]
        choice = call(c, "GET", ACT + "/candidates/" + key, 200, boss)
        allocation = choice["allocation"]
        assert choice["toVenueId"] == "venue-b" and allocation == options["venue-b"]
        assert allocation["equipment"][0]["equipmentId"] == eq["equipmentId"]
        assert allocation["excludedStaff"][0]["staffId"] == "demo-absent"
        assert not pool(c, boss)["equipment"][0]["assigned"]
        body = dict(candidateId=key, expectedPlanVersionId="plan-v1", decision="APPROVE")
        receipt = call(c, "POST", PATH, 201, boss, body, APPROVE)
        assert call(c, "POST", PATH, 201, boss, body, APPROVE) == receipt
        for role in ("other", "staff"):
            task, = call(c, "GET", "/me/tasks", 200, login(c, role))["items"]
            assert task["planVersionId"] == receipt["publishedPlanVersionId"]
        assert not call(c, "GET", "/me/tasks", 200, login(c, "absent"))["items"]
    with TestClient(app) as c:
        assert pool(c, boss)["equipment"][0]["assigned"]
        with transaction(app.state.engine) as tx:
            assert tx.scalars(select(Booking)).one().plan_version_id == receipt["publishedPlanVersionId"]


def test_no_solution_and_permissions(app):
    with TestClient(app) as c:
        boss, guest = login(c, "commander"), login(c, "participant")
        call(c, "GET", ACT + "/resources", 403, guest)
        post(c, guest, "/equipment", "saveEquipment", DEVICE, 403)
        post(c, boss, "/resource-requirements", "setResourceRequirements",
             dict(NEEDS, equipment=NEEDS["equipment"] * 2), 400)
        post(c, boss, "/resource-requirements", "setResourceRequirements", dict(NEEDS, staffCount=2), 200)
        post(c, boss, "/equipment", "saveEquipment", dict(DEVICE, available=False), 200)
        result = job(c, boss)
        assert result["status"] == "NO_FEASIBLE_SOLUTION" and not result["candidateIds"]
        option = result["resourceOptions"][-1]["allocation"]
        assert len(option["shortages"]) == 2 and option["excludedEquipment"][0]["reason"] == "设备停用"


def test_equipment_changed_and_rejected(app):
    with TestClient(app) as c:
        boss = login(c, "commander")
        item = post(c, boss, "/equipment", "saveEquipment", DEVICE, 200)
        post(c, boss, "/resource-requirements", "setResourceRequirements", NEEDS, 200)
        boss, body = proposal(c)
        edit = dict(DEVICE, equipmentId=item["equipmentId"], expectedVersion=1, available=False)
        post(c, boss, "/equipment", "saveEquipment", edit, 200, "W")
        post(c, boss, "/equipment", "saveEquipment", edit, 409, "X")
        call(c, "POST", PATH, 409, boss, body, APPROVE)
        assert not pool(c, boss)["equipment"][0]["assigned"]
        call(c, "POST", PATH, 201, boss, dict(body, decision="REJECT", comment="设备故障"), APPROVE)
        assert not call(c, "GET", "/me/tasks", 200, login(c, "staff"))["items"]


def test_other_activity_conflicts_and_adjacent_window(app):
    with TestClient(app) as c:
        boss = login(c, "commander")
        eq = post(c, boss, "/equipment", "saveEquipment", DEVICE, 200)
        post(c, boss, "/resource-requirements", "setResourceRequirements", NEEDS, 200)
        with transaction(app.state.engine, True) as tx:
            tx.add(Booking(equipment_id=eq["equipmentId"], activity_id="act-lecture",
                           plan_version_id="plan-lecture-v1", start_at="2026-01-10T10:00:00Z",
                           end_at="2026-01-10T11:00:00Z"))
        assert not pool(c, boss)["equipment"][0]["busy"]
        boss, body = proposal(c)
        with transaction(app.state.engine, True) as tx:
            tx.scalars(select(Booking)).one().end_at = "2026-01-10T11:00:01Z"
        assert pool(c, boss)["equipment"][0]["busy"]
        call(c, "POST", PATH, 409, boss, body, APPROVE)
        with transaction(app.state.engine, True) as tx:
            member(tx, "manager2", "COMMANDER", "act-lecture")
        edit = dict(DEVICE, equipmentId=eq["equipmentId"], expectedVersion=1)
        post(c, login(c, "manager2"), "/equipment", "saveEquipment", edit, 403, aid="/activities/act-lecture")


def test_pending_absence_and_fallback(app):
    with TestClient(app) as c:
        with transaction(app.state.engine, True) as tx:
            member(tx, "z")
        boss = login(c, "commander")
        task = post(c, boss, "/tasks", "dispatchTask", TASK)
        post(c, boss, "/substitutions", "suggestSubstitute",
             dict(taskId=task["taskId"], expectedVersion=1, comment="临时缺席"))
        app.state.worker.agents["schedule"] = lambda *_: dict(candidates=[], no_solution=True)
        boss, body = proposal(c)
        choice = call(c, "GET", ACT + "/candidates/" + body["candidateId"], 200, boss)
        assert choice["allocation"]["staff"][0]["staffId"] == "demo-z"
        assert choice["allocation"]["excludedStaff"][0]["staffId"] == "demo-staff"
        history = call(c, "GET", ACT + "/history", 200, boss)
        assert any(s.get("errorCode") == "RULES_MISMATCH" for s in history["stages"])
        call(c, "POST", PATH, 201, boss, body, APPROVE)
        assert len(call(c, "GET", "/me/tasks", 200, login(c, "z"))["items"]) == 1


def test_direct_agent_fixture(app):
    from backend.core.request_helpers import wire
    from backend.planning.agents.schedule.run import run

    payload = json.loads(Path("backend/planning/agents/schedule/fixture.json").read_text(encoding="utf8"))
    ctx = dict(job_id="job-demo", model_output=None)
    result = run(payload, ctx)
    assert wire(result["candidates"][-1]["allocation"]) == EX["allocation"]
    payload["snapshot"]["resources"]["equipment"][0]["busy"] = True
    assert run(payload, ctx)["no_solution"]


def test_concurrent_approvals_share_one_device(app):
    from concurrent.futures import ThreadPoolExecutor
    from time import sleep
    from backend.core.db import User
    from backend.core.test_platform import PLAN

    with TestClient(app) as c:
        with transaction(app.state.engine, True) as tx:
            member(tx, "other", "COMMANDER", "act-lecture")
            member(tx, "helper", "STAFF", "act-lecture")
            member(tx, "manager2", "VENUE_MANAGER", "act-lecture")
            tx.flush()
            tx.get(User, "demo-manager2").venues = ["venue-a"]
            tx.add(Venue(id="venue-c", name="备用 C", capacity=950))
        boss, other = login(c, "commander"), login(c, "other")
        post(c, boss, "/equipment", "saveEquipment", DEVICE, 200)
        requests = []
        for aid, token, manager, target in [
            ("act-demo-01", boss, "venue-manager", "venue-b"),
            ("act-lecture", other, "manager2", "venue-c"),
        ]:
            path = "/activities/" + aid
            post(c, token, "/resource-requirements", "setResourceRequirements", NEEDS, 200, aid=path)
            incident = call(c, "POST", path + "/incidents", 201, login(c, manager), INCIDENT,
                            REPORT.replace("act-demo-01", aid))
            accepted = call(c, "POST", path + "/planning-jobs", 202, token,
                            dict(incidentId=incident["incidentId"]), PLAN.replace("act-demo-01", aid))
            for _ in range(150):
                result = call(c, "GET", path + "/planning-jobs/" + accepted["jobId"], 200, token)
                if result["status"] == "SUCCEEDED":
                    break
                sleep(.02)
            choices = [call(c, "GET", path + "/candidates/" + key, 200, token)
                       for key in result["candidateIds"]]
            picked = next(item for item in choices if item["toVenueId"] == target)
            requests.append((path, token, APPROVE.replace("act-demo-01", aid),
                             dict(candidateId=picked["candidateId"], decision="APPROVE",
                                  expectedPlanVersionId=picked["basePlanVersionId"])))

        def approve(args):
            path, token, key, body = args
            return c.post("/api/v1" + path + "/approvals", json=body, headers={
                "Authorization": "Bearer " + token, "Idempotency-Key": key}).status_code

        with ThreadPoolExecutor(2) as workers:
            assert sorted(workers.map(approve, requests)) == [201, 409]
        with transaction(app.state.engine) as tx:
            assert tx.scalars(select(Booking)).one().released_at is None
