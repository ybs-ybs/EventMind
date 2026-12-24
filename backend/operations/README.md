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

已有 002 的 MySQL 库由数据库负责人在目标库执行 `SOURCE backend/migrations/003_field.sql`。新库按[初始化说明](../migrations/README.md)执行 001 至 005。已完成 003 的库追加 004_management.sql 和 005_resources.sql。SQLite 课堂入口启动时由已有初始化流程创建缺少的表。原活动只有一名工作人员时沿用该人，多人时先配置引导员。

## 课程设计扩展联调

用 [OpenAPI](../../contracts/openapi.json) 在 /docs 调试。新接口均位于 `/api/v1/activities/{activityId}` 下。负责人写操作的请求键用 `COMMANDER:操作名:活动编号:ULID`，Swagger 已填演示样例。不同操作内容必须使用新键。以下路径均相对该活动。

1. 负责人读取 GET /operations，查看候选人员、签到窗口和链接。POST /operations 保存带时区的起止时间，可选 staffId 与 rotate。换码保留已有回执。旧演示链接沿用到首次换码。
2. POST /tasks 按当前有效版本派单，地点来自有效计划。工作人员可先接受再到岗，也可以直接到岗。到岗后可提交 COMPLETED。未完成时提交 EXCEPTION 并填写 note，原进度保留，版本加一。负责人用返回的 incidentId 发起规划。旧版本任务只供回看。
3. GET /tasks 查看进度，GET /history 查看审批、版本差异、事件、模型调用、反馈及投递。jobs 中的 comparison 解释原快照的场地筛选结果。每个符合硬规则的场地生成单独候选。保持时段和人数，只改变一处场地，按剩余座位从少到多排列，同分按场地编号排序。仅首选请求模型解释。审批任意一项后，旧基线的其他方案无法生效。无解时 POST /resolutions 记录延期或取消意见，不修改活动状态。
4. GET /deliveries 可按 status 筛选，POST /deliveries/retry 仅重试失败项。自动派单的 publicationId 指向换场记录，主动派单的 publicationId 指向 DISPATCH 记录。旧通知仍可从原发布记录读取。故障测试通过注入超时验证，无外部消息服务。
5. POST /announcements 用 publish 区分草稿和正式公告。GET /announcements 对参与者隐藏草稿。负责人 GET /check-ins 查看统计，参与者 GET /check-ins/me 查询回执。二维码由前端根据 checkInPath 和可访问的门户域名绘制。
6. 运行 `python -X utf8 -m pytest backend/operations -q`。联调样例在 frontend/mocks/operations.json。新页面由前端接入。多候选沿用现有指挥台的候选下拉框。

### 缺席与替补

负责人先取 GET /tasks 的 taskId 与 version，向 POST /substitutions 提交 taskId、expectedVersion 和缺席说明 comment。原任务须为待接收或已接收。POST /substitutions/decisions 使用返回的 entryId、decision 和可选 staffId。批准默认取推荐人员，驳回须填写 comment。两个写操作分别用 suggestSubstitute 和 reviewSubstitute 生成请求键。

筛选只考虑有活动权限的工作人员，任务占用区间暂按所属活动时段计算。缺席人员、已经改派的原执行人及有交叠任务者不参与推荐。无合适人选返回 NO_SUBSTITUTE，供人工协调。批准时复查旧任务版本及替补状态，旧任务变为 REASSIGNED，负责人可在历史中追查前后执行人。默认种子只有一名工作人员，完整三人样例见 test_extensions.py。

### 共用场地与验收

批准故障换场时，其他仍使用相同故障场地且预约时间交叠的活动只提醒其负责人核实。不会修改其他计划或通知其参与者。跨场地依赖及设备影响需要平台补充数据。

在仓库根目录运行 `python -X utf8 -m pytest backend/operations/load_checkin.py -q -s`。独立测试使用 SQLite 与预建测试会话，前 60 秒每秒 10 人，再以每秒 20 人提交剩余 400 人，最后重扫 50 次。结果仅代表本机应用层。

在仓库根目录执行 `python -m pytest backend -q`。测试使用隔离 SQLite，按 OpenAPI 校验响应，覆盖审批回滚、版本冲突、驳回、到岗、重启、跨版本重复签到和模型超时。模型默认使用本地替身，可通过 create_app(provider=...) 注入接收 stage、payload 的函数。阶段运行记录保存在 planning_stage_runs.payload 的 model_run 中。
