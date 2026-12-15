"""在已启动的本机课堂演示服务上发起一次换场规划，不审批发布。"""
import json
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import httpx


ACT = "/api/v1/activities/act-demo-01"


def submit(client, url, role, operation, body):
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    number = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    ulid = "".join(alphabet[(number >> shift) & 31] for shift in range(125, -1, -5))
    key = f"{role}:{operation}:act-demo-01:{ulid}"
    return client.post(url, json=body, headers={"Idempotency-Key": key}).raise_for_status().json()


def login(client, name):
    client.headers.pop("Authorization", None)
    response = client.post("/api/v1/auth/login", json={"username": name, "password": "course-demo"})
    client.headers["Authorization"] = "Bearer " + response.raise_for_status().json()["accessToken"]


def try_plan(client, db):
    login(client, "demo-venue-manager")
    incident = submit(client, ACT + "/incidents", "VENUE_MANAGER", "reportVenueIncident",
                      {"description": "主会场故障，需要换场", "occurredAt": "2026-01-10T10:30:00Z"})
    print("上报成功：", incident["incidentId"])
    login(client, "demo-commander")
    job = submit(client, ACT + "/planning-jobs", "COMMANDER", "createPlanningJob",
                 {"incidentId": incident["incidentId"]})
    path = ACT + "/planning-jobs/" + job["jobId"]
    print("任务已受理：", path)
    for _ in range(60):
        job = client.get(path).raise_for_status().json()
        if job["status"] not in ("RUNNING", "QUEUED"):
            break
        time.sleep(0.5)
    print("规划状态：", job["status"])
    if job["status"] != "SUCCEEDED":
        print(job.get("failureCode") or job.get("excludedVenues") or "请稍后查询原任务")
        return
    candidate = client.get(ACT + "/candidates/" + job["candidateIds"][0]).raise_for_status().json()
    print("候选编号：", candidate["candidateId"])
    print("换场理由：", candidate["reason"])
    for stage in ("IMPACT_ANALYSIS", "DYNAMIC_PLANNING"):
        row = db.execute("SELECT payload FROM planning_stage_runs WHERE job_id=? AND stage=?",
                         (job["jobId"], stage)).fetchone()
        if not row:
            print(stage, "当前本地库没有对应记录，无法确认是否调用 DeepSeek。")
            continue
        payload = json.loads(row[0])
        record = payload.get("model_run")
        if not record:
            print(stage, "无模型运行记录，请检查 Agent 是否已加载。")
            continue
        print(stage, "模型来源：", record["provider"], record["model"], record["status"])
        if record["error_code"]:
            print("调用异常，已回退本地规则：", record["error_code"])
        elif record["provider"] == "deepseek":
            print("调用耗时（毫秒）：", record["latency_ms"], "输入/输出 token：",
                  record["tokens_in"], record["tokens_out"])
        if stage == "IMPACT_ANALYSIS":
            print("影响分析：", json.dumps(payload.get("impact"), ensure_ascii=False))


if __name__ == "__main__":
    path = Path("build/course-demo.db").resolve()
    if not path.is_file():
        raise SystemExit("请从仓库根目录启动课堂演示服务。")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False) as client:
                try_plan(client, db)
    except httpx.HTTPStatusError as exc:
        raise SystemExit(f"请求失败 {exc.response.status_code}：{exc.response.text}") from None
    except httpx.RequestError:
        raise SystemExit("无法连接 127.0.0.1:8000，请保持课堂演示服务运行。") from None
