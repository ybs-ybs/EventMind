import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from backend.core.api import create_app
from backend.core.db import Venue, transaction
from backend.core.services import read_planning_snapshot
from backend.planning.agents.schedule.run import run

SPEC = json.loads(Path("contracts/openapi.json").read_text(encoding="utf8"))
ROOT = "/api/v1"
ACT = "/activities/act-demo-01"
INCIDENT = {"description": "场地故障", "occurredAt": "2026-01-10T10:30:00Z"}
REPORT = "VENUE_MANAGER:reportVenueIncident:act-demo-01:01ARZ3NDEKTSV4RRFFQ69G5FAV"
PLAN = "COMMANDER:createPlanningJob:act-demo-01:01ARZ3NDEKTSV4RRFFQ69G5FAV"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENTMIND_DEMO_PASSWORD", "test-only")
    return create_app(tmp_path / "test.db", {"schedule": run})


def call(client, method, path, status, token=None, body=None, key=None):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if key:
        headers["Idempotency-Key"] = key
    response = client.request(method, ROOT + path, headers=headers, json=body)
    assert response.status_code == status, response.text
    assert response.headers["X-Request-Id"]
    route = next(p for p in SPEC["paths"] if re.fullmatch(re.sub(r"{[^}]+}", "[^/]+", p), path))
    contract = SPEC["paths"][route][method.lower()]["responses"][str(status)]
    if status == 204:
        assert not response.content
        return
    data = response.json()
    schema = contract["content"]["application/json"]["schema"]
    Draft202012Validator({**schema, "components": SPEC["components"]}).validate(data)
    if status >= 400:
        assert data["requestId"] == response.headers["X-Request-Id"]
    if status == 202:
        assert response.headers["Location"] == ROOT + path + "/" + data["jobId"]
    return data


def login(client, name):
    credentials = dict(username="demo-" + name, password="test-only")
    return call(client, "POST", "/auth/login", 200, body=credentials)["accessToken"]


def plan(client, token, incident):
    payload = {"incidentId": incident}
    accepted = call(client, "POST", ACT + "/planning-jobs", 202, token, payload, PLAN)
    assert accepted == call(client, "POST", ACT + "/planning-jobs", 202, token, payload, PLAN)
    for _ in range(150):
        result = call(client, "GET", ACT + "/planning-jobs/" + accepted["jobId"], 200, token)
        if result["status"] not in ("RUNNING", "QUEUED"):
            return result
        time.sleep(0.02)
    pytest.fail("planning timed out")


def test_http_flow_and_restart(app):
    with TestClient(app) as client:
        call(client, "GET", "/health", 200)
        call(client, "GET", "/me", 401)
        manager = login(client, "venue-manager")
        commander = login(client, "commander")
        outsider = login(client, "outsider")
        call(client, "GET", ACT + "/incidents", 403, outsider)
        call(client, "POST", ACT + "/incidents", 403, commander, INCIDENT, REPORT)
        call(client, "POST", ACT + "/incidents", 400, manager, INCIDENT)
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: call(client, "POST", ACT + "/incidents",
                                                      201, manager, INCIDENT, REPORT), range(2)))
        assert responses[0] == responses[1]
        call(client, "POST", ACT + "/incidents", 409, manager, dict(INCIDENT, description="changed"), REPORT)
        assert len(call(client, "GET", ACT + "/incidents", 200, commander)["items"]) == 1
        job = plan(client, commander, responses[0]["incidentId"])
        assert job["status"] == "SUCCEEDED"
        assert job["excludedVenues"][0]["reason"] == "OCCUPIED"
        path = ACT + "/candidates/" + job["candidateIds"][0]
        candidate = call(client, "GET", path, 200, commander)
        assert candidate["toVenueId"] == "venue-b"
        assert candidate["status"] == "PENDING_REVIEW"
        assert len(candidate["agentRunIds"]) == 4
        call(client, "GET", path, 403, manager)
        assert call(client, "GET", "/activities", 200, commander)["items"][0]["publishedPlan"]["version"] == 1
    with TestClient(app) as client:
        assert call(client, "GET", path, 200, commander) == candidate
        call(client, "POST", "/auth/logout", 204, commander)
        call(client, "GET", "/me", 401, commander)


@pytest.mark.parametrize("stale", [True, False])
def test_planning_failure_paths(app, stale):
    def change_capacity():
        with transaction(app.state.engine, True) as tx:
            tx.get(Venue, "venue-b").capacity = 100

    def simulate_change(payload, ctx):
        if stale:
            change_capacity()
        raise TimeoutError("simulated")

    with TestClient(app) as client:
        app.state.worker.agents["schedule"] = simulate_change
        manager = login(client, "venue-manager")
        commander = login(client, "commander")
        if not stale:
            change_capacity()
        incident = call(client, "POST", ACT + "/incidents", 201, manager, INCIDENT, REPORT)
        job = plan(client, commander, incident["incidentId"])
        assert not job["candidateIds"]
        if stale:
            assert job["failureCode"] == "STALE_BASELINE"
        else:
            assert job["status"] == "NO_FEASIBLE_SOLUTION"
            assert job["excludedVenues"][1]["reason"] == "CAPACITY_TOO_SMALL"


def test_schedule_fixture(app):
    with TestClient(app), transaction(app.state.engine) as tx:
        snapshot = read_planning_snapshot(tx, "act-demo-01")
        result = run({"snapshot": snapshot, "exclude_venue_id": "venue-main"},
                     {"job_id": "job-demo", "model_output": None})
        assert result["searched_venue_ids"] == ["venue-a", "venue-b"]
        assert [v["feasible"] for v in result["candidates"]] == [False, True]
