# 现场执行

BE-2 负责计划版本与生效事务、审批与发布衔接、现场派单和反馈、通知视图、已发布计划读取与二维码签到。

审批记录、新有效版本与发布记录在同一事务提交；通知在提交成功后才可读；签到按活动与参与者唯一写入，合法重扫返回原回执。

## 本机课堂演示

在仓库根目录使用已安装 backend/requirements-test.txt 的 Python 运行以下命令。

```powershell
python -m uvicorn backend.operations.demo:app --host 127.0.0.1 --port 8000
```

仅供本地合成数据演示。此入口使用独立 SQLite 文件 `build/course-demo.db`，初始演示密码为 `course-demo`，重启保留进度。只有签到时钟固定在种子活动期间（2026-01-10 11:30 UTC），登录会话仍按实际时间过期。正常 MySQL 入口使用真实时间，种子活动已经结束时会返回 CHECK_IN_CLOSED。

所有路径以 `/api/v1` 开头。用 POST /auth/login 发送 username、password，后续请求带 `Authorization: Bearer <accessToken>`。审批和反馈按[接口约定](../../contracts/README.md)带 Idempotency-Key。可直接查看 [test_flow.py](test_flow.py) 中的完整请求。

1. demo-venue-manager 上报 act-demo-01 的主会场故障。demo-commander 发起规划并取得 candidateId，核对 A 已占用、B 可用。
2. demo-commander 调用 POST /activities/act-demo-01/approvals，发送 candidateId、expectedPlanVersionId（初始 plan-v1）及 decision（APPROVE 或 REJECT）。驳回须带 comment。批准后从 GET /activities 读取新版本，版本 ID 以实际返回值为准。
3. demo-staff 通过 GET /me/tasks 取本人任务，POST /activities/act-demo-01/tasks/{taskId}/feedback 提交 `{"status":"ARRIVED","expectedVersion":1}`。
4. demo-participant 查询 GET /me/notifications，再向 POST /activities/act-demo-01/check-ins 连续提交两次 `{"qrToken":"demo-qr-act-demo-01"}`。首签 201，重扫 200，回执相同。扫码页面由前端提供。

## DeepSeek 影响分析和换场解释

### 团队配置

- 共享部署由后端负责人通过部署平台的密钥管理功能，将项目专用密钥注入后端进程的 `DEEPSEEK_API_KEY`。轮换密钥后重启服务。前端只需连接团队后端，不需要密钥。
- 本地开发可以使用下方的交互式入口，或参考 [后端环境变量模板](../.env.example)。常规入口只读进程环境，不自动加载文件。不要设置 `VITE_DEEPSEEK_API_KEY`，不要提交真实密钥、个人启动器或包含凭据的日志。
- 如需本地文件，在仓库根目录执行以下命令（macOS / Linux，已激活虚拟环境）。只编辑新建的 `backend/.env`，不要修改示例。该文件被 Git 忽略，且只应包含自己确认过的变量赋值。

```sh
(umask 077 && cp -n backend/.env.example backend/.env)
# 编辑 backend/.env 后，在子进程里加载变量并启动 SQLite 演示服务
(set -a; . ./backend/.env; set +a; python -m uvicorn backend.operations.demo:app --host 127.0.0.1 --port 8000)
```

### 临时输入密钥与验证

在仓库根目录执行以下命令，等终端显示 DeepSeek API Key 后粘贴密钥并回车。输入不回显，密钥仅供当前进程使用。此入口使用课堂演示库，实际调用按供应商计费。

```powershell
python -m uvicorn backend.operations.demo:with_deepseek --factory --host 127.0.0.1 --port 8000
```

常规 MySQL 和 SQLite 入口在启动时读取可选的 `DEEPSEEK_API_KEY` 环境变量。没有密钥时使用本地模拟输出。请勿将密钥写入仓库、聊天或前端代码。

在另一个终端从仓库根目录执行 `python -m backend.operations.try_plan`，使用课堂合成账号上报故障并发起一次新规划。该脚本会写入演示库，不会批准候选。已有候选不会重新计算。脚本显示 AG-PLAN 的运行信息。AG-IMPACT 的运行状态可通过下方查询核对，影响摘要保存在该阶段的 `payload.impact`。

配置密钥后，每次新规划最多向 [DeepSeek 对话接口](https://api-docs.deepseek.com/zh-cn/) 发出两次 `deepseek-flash` 请求，均可能计费。

- AG-IMPACT（IMPACT_ANALYSIS）发送停用时间、同场活动编号和时段、已知预计人数。不发送事件描述、个人信息或完整快照。输出仅作影响说明和通知建议。实际接收人仍由发布规则决定。输出格式错误、活动漏报或重复时使用本地分析。
- AG-PLAN（DYNAMIC_PLANNING）仅在已有合规场地时解释推荐理由，发送所选场地名、容量、预计人数、被排除的场地名及原因码。模型不能改变选址和时段。
- 两个阶段独立处理失败。网络、限流或密钥错误触发本地降级。无密钥时两个阶段均不发出外部请求。

可在对应数据库查看新任务的记录，确认实际使用的模型。provider 为 deepseek 且 status 为 OK 表示收到并采用了有效响应。stub 表示使用本地替身，DEGRADED 表示已降级。

```sql
SELECT job_id, stage, status, payload->>'$.model_run.provider' AS provider,
       payload->>'$.model_run.model' AS model_name,
       payload->>'$.model_run.error_code' AS error_code
FROM planning_stage_runs
WHERE stage IN ('IMPACT_ANALYSIS', 'DYNAMIC_PLANNING')
ORDER BY started_at DESC LIMIT 5;
```

## MySQL 联调与回归

已有 001 的开发库需要由数据库负责人核对并应用 [002_operations.sql](../migrations/002_operations.sql)。新库按[初始化说明](../migrations/README.md)顺序执行两份脚本。启动命令仍为 `./deploy/start.ps1`。当前引导员固定为 demo-staff，通知接收人为该引导员及活动范围内的参与者。

在仓库根目录执行 `python -m pytest backend -q`。测试使用隔离 SQLite，按 OpenAPI 校验响应，覆盖审批回滚、版本冲突、驳回、到岗、重启、跨版本重复签到和模型超时。模型默认使用本地替身，可通过 create_app(provider=...) 注入接收 stage、payload 的函数。阶段运行记录保存在 planning_stage_runs.payload 的 model_run 中。
