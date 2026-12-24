"""从仓库根目录执行 python -m pytest tests/e2e/test_fe2_portal.py -q -s。"""
import os
from pathlib import Path
import socket
import subprocess
from threading import Thread
import time

import httpx
from sqlalchemy import select
import uvicorn

from backend.core.api import create_app
from backend.core.db import StageRun, User, transaction
from backend.operations.models import CheckIn
from backend.operations.test_flow import proposal


def test_fe2_portal(tmp_path):
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    app = create_app(tmp_path / "portal.db", clock=lambda: "2026-01-10T11:30:00Z",
                     demo_password="test-only")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="none"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started, "FastAPI 启动失败"
            # 同期讲座已有独立活动与占用，给同一测试用户授权以区分活动不符与越权。
            with transaction(app.state.engine, True) as tx:
                for user_id in ("demo-participant", "demo-commander"):
                    actor = tx.get(User, user_id)
                    actor.activities = [*actor.activities, "act-lecture"]
            with httpx.Client(base_url=origin, trust_env=False) as client:
                _, body = proposal(client)
            with transaction(app.state.engine) as tx:
                stage = tx.scalars(select(StageRun).where(StageRun.stage == "IMPACT_ANALYSIS")).one()
                assert stage.payload["impact"]["affected_activities"][0]["activity_id"] == "act-demo-01"
            env = dict(os.environ, VITE_API_BASE_URL=origin + "/api/v1", VITE_USE_MOCK="false",
                       FE2_TEST_CANDIDATE=body["candidateId"])
            subprocess.run(["node", "node_modules/vitest/vitest.mjs", "run", "portal/real.test.tsx"],
                           cwd=frontend, env=env, check=True, timeout=60)
            with transaction(app.state.engine) as tx:
                rows = tx.scalars(select(CheckIn)).all()
                assert sorted((row.activity_id, row.participant_id) for row in rows) == [
                    ("act-demo-01", "demo-participant"), ("act-lecture", "demo-participant"),
                ]
        finally:
            server.should_exit = True
            thread.join(timeout=5)
