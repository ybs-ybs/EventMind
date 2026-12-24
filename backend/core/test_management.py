"""通过正式接口和共享契约验证 BE-1 管理能力。"""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from backend.core.db import transaction
from backend.core.test_platform import ACT, call, login
from backend.operations.test_extensions import member
from backend.operations.test_field import TASK, post
from backend.operations.test_flow import APPROVE, PATH, app, proposal

EX = json.loads(Path("frontend/mocks/management.json").read_text(encoding="utf8"))
DRAFT = EX["saveDraft"]
CAL = EX["setAvailability"]


def view(c, token, aid=ACT):
    return call(c, "GET", aid + "/management", 200, token)


def launch(c, boss, draft, status=201, suffix="V"):
    body = dict(draftId=draft["draftId"], expectedVersion=draft["version"])
    return post(c, boss, "/drafts/publish", "publishDraft", body, status, suffix)


def test_create_update_publish_restart(app):
    with TestClient(app) as c:
        boss, guest = login(c, "commander"), login(c, "participant")
        for token in (guest, login(c, "outsider")):
            call(c, "GET", ACT + "/management", 403, token)
            post(c, token, "/drafts", "saveDraft", DRAFT, 403)
        assert any(r["activityId"] is None for r in view(c, boss)["reservations"])
        draft = post(c, boss, "/drafts", "saveDraft", DRAFT, 200)
        assert view(c, boss)["drafts"] == [draft]
        assert len(call(c, "GET", "/activities", 200, guest)["items"]) == 1
        edit = dict(DRAFT, draftId=draft["draftId"], expectedVersion=1, name="交流会")
        revised = post(c, boss, "/drafts", "saveDraft", edit, 200, "W")
        launch(c, boss, draft, 409)
        new = launch(c, boss, revised)
        assert launch(c, boss, revised) == new
        assert new["activity"]["name"] == "交流会"
        aid = new["activity"]["activityId"]
        assert view(c, boss)["successorIds"] == [aid]
        assert view(c, boss)["drafts"] == []
        path = "/activities/" + aid
        assert view(c, boss, path)["predecessorIds"] == ["act-demo-01"]
        assert new in call(c, "GET", "/activities", 200, guest)["items"]
        reverse = dict(expectedPredecessorIds=[], predecessorIds=[aid])
        post(c, boss, "/dependencies", "setDependencies", reverse, 422)
        clear = dict(expectedPredecessorIds=["act-demo-01"], predecessorIds=[])
        post(c, boss, "/dependencies", "setDependencies", clear, 200, aid=path)
        post(c, boss, "/dependencies", "setDependencies", clear, 409, "W", path)
        post(c, boss, "/dependencies", "setDependencies", EX["setDependencies"], 200, "X", path)
    with TestClient(app) as c:
        assert view(c, boss, path)["predecessorIds"] == ["act-demo-01"]


def test_venue_and_competing_drafts(app):
    with TestClient(app) as c:
        boss = login(c, "commander")
        data = EX["saveVenue"]
        venue = post(c, boss, "/venues", "saveVenue", data, 200)
        edit = dict(data, venueId=venue["venueId"], expectedVersion=1, capacity=90)
        post(c, boss, "/venues", "saveVenue", dict(edit, venueId="venue-a"), 403, "W")
        post(c, boss, "/venues", "saveVenue", edit, 200, "W")
        post(c, boss, "/venues", "saveVenue", edit, 409, "X")
        raw = dict(DRAFT, venueId=venue["venueId"], memberIds=["demo-staff"])
        draft = post(c, boss, "/drafts", "saveDraft", raw, 200)
        launch(c, boss, draft, 422)
        post(c, boss, "/venues", "saveVenue", dict(edit, expectedVersion=2, capacity=100), 200, "X")
        second = post(c, boss, "/drafts", "saveDraft", raw, 200, "W")

        def publish(row):
            key = "COMMANDER:publishDraft:act-demo-01:" + APPROVE.split(":")[-1][:-1] + row[0]
            return c.post("/api/v1" + ACT + "/drafts/publish", headers={
                "Authorization": "Bearer " + boss, "Idempotency-Key": key},
                json=dict(draftId=row[1]["draftId"], expectedVersion=1)).status_code

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(publish, [("X", draft), ("Y", second)])) == [201, 422]
        remaining, = view(c, boss)["drafts"]
        remove = dict(draftId=remaining["draftId"], expectedVersion=1)
        post(c, boss, "/drafts/discard", "discardDraft", remove, 200)
        assert not view(c, boss)["drafts"]
        post(c, boss, "/venues", "saveVenue", dict(edit, expectedVersion=3), 422, "Y")


def test_windows_and_approval_rollback(app):
    with TestClient(app) as c:
        boss, approval = proposal(c)
        post(c, boss, "/availability", "setAvailability", dict(CAL, windows=CAL["windows"] * 2), 400)
        result = post(c, boss, "/availability", "setAvailability", dict(CAL, windows=[]), 200)
        assert not result["available"]
        post(c, boss, "/tasks", "dispatchTask", TASK, 409)
        call(c, "POST", PATH, 409, boss, approval, APPROVE)
        assert call(c, "GET", "/activities", 200, boss)["items"][0]["publishedPlan"]["version"] == 1
        post(c, boss, "/availability", "setAvailability", dict(CAL, expectedVersion=1), 200, "W")
        call(c, "POST", PATH, 201, boss, approval, APPROVE)


def test_cross_event_and_substitute_recheck(app):
    with TestClient(app) as c:
        with transaction(app.state.engine, True) as tx:
            member(tx, "backup")
        boss = login(c, "commander")
        raw = dict(DRAFT, venueId="venue-b", memberIds=["demo-staff"],
                   predecessorIds=[], **CAL["windows"][0])
        draft = post(c, boss, "/drafts", "saveDraft", raw, 200)
        other = launch(c, boss, draft)
        task = post(c, boss, "/tasks", "dispatchTask", TASK)
        path = "/activities/" + other["activity"]["activityId"]
        assert not view(c, boss, path)["availability"][0]["available"]
        post(c, boss, "/tasks", "dispatchTask",
             dict(TASK, expectedPlanVersionId=other["publishedPlan"]["planVersionId"]), 409, aid=path)
        absent = dict(taskId=task["taskId"], expectedVersion=1, comment="临时缺席")
        suggestion = post(c, boss, "/substitutions", "suggestSubstitute", absent)
        post(c, boss, "/availability", "setAvailability", dict(CAL, staffId="demo-backup", windows=[]), 200)
        post(c, boss, "/substitutions/decisions", "reviewSubstitute",
             dict(entryId=suggestion["entryId"], decision="APPROVE"), 409)
        assert post(c, boss, "/substitutions", "suggestSubstitute", absent, 201, "W")["kind"] == "NO_SUBSTITUTE"


def test_invalid_scope_intervals_and_versions(app):
    with TestClient(app) as c:
        boss = login(c, "commander")
        post(c, boss, "/drafts", "saveDraft", dict(DRAFT, endAt=DRAFT["startAt"]), 400)
        post(c, boss, "/drafts", "saveDraft", dict(DRAFT, predecessorIds=["act-lecture"]), 403)
        post(c, boss, "/drafts", "saveDraft", dict(DRAFT, memberIds=["demo-outsider"]), 403)
        post(c, boss, "/dependencies", "setDependencies", EX["setDependencies"], 400)
        post(c, boss, "/availability", "setAvailability", dict(CAL, staffId="demo-participant"), 403)
        window = CAL["windows"][0]
        noon = "2026-01-10T12:00:00Z"
        windows = [dict(window, startAt=noon), dict(window, endAt=noon)]
        result = post(c, boss, "/availability", "setAvailability", dict(CAL, windows=windows), 200)
        assert result["available"]
        post(c, boss, "/availability", "setAvailability", CAL, 409, "W")
        restored = post(c, boss, "/availability", "setAvailability",
                        dict(CAL, windows=None, expectedVersion=1), 200, "W")
        assert restored["windows"] is None and restored["available"]
