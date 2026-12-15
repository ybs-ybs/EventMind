import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.core.api import create_app
from backend.core.db import StageRun, transaction
from backend.core.test_platform import ACT, call
from backend.operations.test_flow import proposal
from backend.planning.agents.impact.fixtures import MODEL, PAYLOAD
from backend.planning.agents.impact.run import run as impact
from backend.planning.model.deepseek import DeepSeek
from backend.planning.model.runner import invoke


def reply(content):
    return httpx.Response(200, json={
        "choices": [{"finish_reason": "stop", "message": {"content": content}}],
        "usage": {"prompt_tokens": 53, "completion_tokens": 17},
    })


def test_persisted_impact_and_plan(tmp_path):
    reason = "模型解释：备用场地 B 能容纳全部参与者。"
    output = dict(MODEL, affected_activities=MODEL["affected_activities"][:1])

    def respond(request):
        facts = json.loads(json.loads(request.content)["messages"][1]["content"])
        return reply(json.dumps(output if "activities" in facts else {"rationale": reason}))

    transport = httpx.MockTransport(respond)
    app = create_app(tmp_path / "deepseek.db", demo_password="test-only",
                     provider=DeepSeek("fake-key", transport=transport))
    with TestClient(app) as client:
        commander, body = proposal(client)
        candidate = call(client, "GET", ACT + "/candidates/" + body["candidateId"], 200, commander)
        assert candidate["reason"] == reason and candidate["toVenueId"] == "venue-b"
        with transaction(app.state.engine) as tx:
            impact_stage = tx.get(StageRun, candidate["agentRunIds"][1])
            assert impact_stage.stage == "IMPACT_ANALYSIS"
            assert impact_stage.status == "OK"
            assert impact_stage.data["impact"] == output
            assert impact_stage.data["model_run"]["provider"] == "deepseek"
            stage = tx.get(StageRun, candidate["agentRunIds"][-1])
            record = stage.data["model_run"]
            assert stage.status == "OK" and record["model"] == "deepseek-flash"
            assert record["tokens_in"] == 53 and record["tokens_out"] == 17
            assert "fake-key" not in str(stage.data)


def test_deepseek_impact_only_sends_related_sessions():
    requests = []

    def respond(request):
        requests.append(request)
        return reply(json.dumps(MODEL))

    model = DeepSeek("fake-key", transport=httpx.MockTransport(respond))
    value, record = invoke("IMPACT_ANALYSIS", PAYLOAD, "job", "run", model)
    request, = requests
    assert request.headers["authorization"] == "Bearer fake-key"
    body = json.loads(request.content)
    facts = json.loads(body["messages"][1]["content"])
    assert set(facts) == {"occurred_at", "activities"}
    assert [row["activity_id"] for row in facts["activities"]] == ["act-demo-01", "act-demo-02"]
    assert facts["activities"][0]["expected_attendees"] == 800
    assert "expected_attendees" not in facts["activities"][1]
    assert PAYLOAD["incident"]["description"] not in request.content.decode()
    assert record["status"] == "OK" and record["tokens_out"] == 17
    assert impact(PAYLOAD, dict(job_id="job", model_output=value)) == MODEL


@pytest.mark.parametrize("response,expected", [
    (httpx.ReadTimeout("timeout"), "TIMEOUT"),
    (httpx.Response(401), "PROVIDER_ERROR"),
    (httpx.Response(429), "PROVIDER_ERROR"),
    (reply("not json"), "INVALID_OUTPUT"),
    (reply(json.dumps(dict(MODEL, notification_targets=[dict(role="ADMIN", count=1)]))), "INVALID_OUTPUT"),
    (reply(json.dumps(dict(MODEL, affected_activities=MODEL["affected_activities"][:1]))), "RULES_MISMATCH"),
])
def test_impact_failure_preserves_local_analysis(response, expected):
    def respond(request):
        if isinstance(response, Exception):
            raise response
        return response

    model = DeepSeek("fake-key", transport=httpx.MockTransport(respond))
    value, record = invoke("IMPACT_ANALYSIS", PAYLOAD, "job", "run", model)
    assert value is None and record["status"] == expected
    assert "fake-key" not in str(record)
    fallback = impact(PAYLOAD, dict(job_id="job", model_output=value))
    assert [row["activity_id"] for row in fallback["affected_activities"]] == ["act-demo-01", "act-demo-02"]
