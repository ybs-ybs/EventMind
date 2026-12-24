# 核心后端

BE-1 负责认证授权、活动资源、排程与确定性规则、幂等与请求标识、审计写入，为编排器与生效模块提供统一服务接口。

## 本地启动

使用 Python 3.11 和 MySQL 8.0.17+。先按 [数据库初始化](../migrations/README.md) 建库、按顺序执行 001 至 004 建表脚本并设置连接参数。以下命令在仓库根目录执行。首次启动使用演示密码初始化五个账号，重启保留存量数据。账号仅供本机演示。

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r backend/requirements-test.txt
.\deploy\start.ps1
```

服务地址为 `http://127.0.0.1:8000/api/v1`。通过 `GET /health` 验证就绪，浏览器可打开 [Swagger](http://127.0.0.1:8000/docs)。前端开发服务器将同源 `/api` 转发到该端口。以仓库 [OpenAPI](../../contracts/openapi.json) 为前端类型来源，运行时 Swagger 仅展示已挂载路由。

| 用户名 | 用途 |
| --- | --- |
| demo-venue-manager | 上报场地故障、查询授权场地异常 |
| demo-commander | 查询异常、发起规划并查询结果 |
| demo-participant、demo-staff | 读取活动和当前计划 |
| demo-outsider | 验证无权访问演示活动 |

预置活动为 `act-demo-01`。登录后使用返回的 Bearer 令牌，8 小时过期。先用场地管理员上报，再切到指挥负责人创建规划任务。写入带契约规定的 Idempotency-Key，任务查询地址取 202 的 Location 响应头。

## 后端交接

- BE-2 在自己的路由内使用 `with transaction(request.app.state.engine, True) as tx`，传同一 SQLAlchemy Session 给所有读写方法。MySQL InnoDB 使用行锁保护版本、候选和资源读取。审批成功时 BE-2 更新 `Activity.published` 整个 JSON、占用和发布记录。当前活动列表读取该投影。
- `api.authenticate(tx, request)` 返回用户和会话。`services.require_access(actor, roles, activity_id, venue_id=None)` 验证范围。审批时依次调用 `get_candidate_for_decision(tx, activity_id, candidate_id)`、`read_planning_snapshot(tx, activity_id)`、`validate_venue(snapshot, proposal)`、`record_candidate_decision(tx, activity_id, candidate_id, "PENDING_REVIEW", decision)`。BE-2 校验预期版本并负责生效和事务回滚。Python 数据键用 snake_case，HTTP 通过 `wire` 转为 camelCase。
- BE-1 的资源调度入口位于 `backend/planning/agents/schedule/run.py`。启动时自动加载同级 event、impact、plan 子目录中的 `run.py`。默认模型替身为 plan 提供解释，缺少模块时记录 DEGRADED。运行一个 Uvicorn worker，重启恢复未完成的任务。参见[现场执行与课堂演示](../operations/README.md)。
- 从仓库根目录运行 `.venv\Scripts\python -m pytest backend/core -q`，测试使用隔离数据库。
