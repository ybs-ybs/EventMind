# EventMind 人员分工与接口对齐规范 v3（最终版）

> 2 人前端 + 2 人后端 + 每人一个 Agent。本文是唯一的执行口径，与 `contracts/openapi.json` 冲突时以本文件为准并同步修改 OpenAPI。

## 0. 角色代号

| 代号 | 岗位 | 主目录 | 认领的 Agent |
| --- | --- | --- | --- |
| **FE-1** | 前端一 · 指挥台 | `frontend/console/` | `AG-EVENT` 事件分析 |
| **FE-2** | 前端二 · 门户 | `frontend/portal/` | `AG-IMPACT` 影响分析 |
| **BE-1** | 后端一 · 平台与编排 | `backend/core/`、`backend/planning/` | `AG-SCHED` 资源调度 |
| **BE-2** | 后端二 · 生效与模型 | `backend/operations/`、`backend/planning/model/` | `AG-PLAN` 动态规划 |

## 1. 人日账（净额，已含第 8 节削减）

| | 内容 | 人日 |
| --- | --- | --- |
| FE-1 | 指挥台 1.5 / 任务卡 0.75 / mock 0.75 / AG-EVENT 0.75 / e2e 场景 0.5 / 演示脚本 0.25 | **4.5** |
| FE-2 | 登录壳与客户端 1.0 / 门户 0.75 / 签到页 0.5 / 移动端 0.5 / mock 0.75 / AG-IMPACT 0.75 / e2e 场景 0.25 | **4.5** |
| BE-1 | 会话与授权 1.25 / 活动与快照 0.75 / 规则 0.5 / 编排器 1.25 / AG-SCHED 0.75 / 迁移 0.25 / 部署与健康 0.75 | **5.5** |
| BE-2 | 版本与 activatePlan 1.0 / 审批发布 1.25 / 任务反馈 0.5 / 通知视图 0.25 / 签到 1.0 / 模型平台 1.0 / AG-PLAN 0.5 | **5.5** |

合计 20.0。后端组比前端组重 2 人日，这是「2 前 2 后」切法的固有代价，靠前端接 e2e 场景、mock 体系和演示脚本对冲。

## 2. 每人交付清单

### FE-1 · 指挥台

1. 异常列表与上报表单（`POST /incidents`）、风险标签（来自 AG-EVENT）
2. 规划进度（1s 轮询，终态停止，30s 后提示稍后查看）
3. 候选差异视图（`GET /candidates/{id}`）、排除理由、无解状态
4. 审批确认（`POST /approvals`）：批准 / 驳回 + 意见，处理 409 与 422
5. 任务卡（`GET /me/tasks`、`POST feedback`）
6. `frontend/mocks/` 五套 fixture：成功、无解、驳回、越权、重复签到

### FE-2 · 门户

1. 登录壳、会话恢复、角色导航、统一 API 客户端（由 `openapi.json` 生成类型）
2. 参与者门户：已发布计划、地点、受影响提示（`GET /published-plan`）
3. 签到页：扫码入口 → 登录 → 提交 token → 结果（新签 / 已签 / 无效 / 窗口关闭）
4. 移动端适配与真机核对
5. 五套错误态页面（401 / 403 / 404 / 409 / 422）

### BE-1 · 平台与编排

1. 登录、注销、`/me`、活动列表；`requireAccess(actorId, role, activityId, venueId?)`
2. `readPlanningSnapshot(tx, activityId)`、`validateVenue(snapshot, proposal)`
3. 幂等中间件（`Idempotency-Key` 去重表）、`X-Request-Id`、统一错误体
4. 编排器、规划任务状态机、候选持久化、`STALE_BASELINE`
5. `AG-SCHED` 资源调度 Agent
6. 迁移顺序、部署配置、健康检查、干净环境复跑

### BE-2 · 生效与模型

1. 计划版本、`activatePlan(tx, ...)`、审批与发布同一事务
2. 任务创建与反馈状态机、通知只读视图、签到与唯一约束
3. 模型平台：适配器、输出结构校验、超时重试、`AgentRun` 记录、四类失败分流、评测 fixture
4. `AG-PLAN` 动态规划 Agent

## 3. Agent 接口（唯一事实源：`backend/planning/contracts.py`，BE-1 维护）

### 3.1 统一信封

```json
// StageResult —— 编排器每阶段一条
{"stage":"EVENT_ANALYSIS","status":"OK|DEGRADED|FAILED","output":{},"runId":"run-01","errorCode":null}
```

```json
// AgentRun —— 每次模型调用一条，落库
{"runId":"run-01","jobId":"job-01","stage":"RESOURCE_SCHEDULING","provider":"stub|deepseek",
 "model":"deepseek-chat","promptVersion":"v1","status":"OK|TIMEOUT|INVALID_OUTPUT|RULES_MISMATCH|PROVIDER_ERROR",
 "latencyMs":812,"tokensIn":1200,"tokensOut":340,"errorCode":null,
 "startedAt":"2026-12-10T02:00:00Z","finishedAt":"2026-12-10T02:00:01Z"}
```

**规则**：每个 Agent 都是纯函数 `(input, ctx) -> output`，不得读写数据库、不得发通知、不得决定「选哪个场地」。

### 3.2 四个 Agent 的签名与产出

| | `AG-EVENT`（FE-1） | `AG-IMPACT`（FE-2） | `AG-SCHED`（BE-1） | `AG-PLAN`（BE-2） |
| --- | --- | --- | --- | --- |
| 输入 | `incident`、`plan` | `incident`、`plan`、`venues`、`reservations` | `snapshot`、`excludeVenueId` | `snapshot`、`chosenVenueId`、`exclusions` |
| 输出 | `severity`、`riskTags[]`、`facts{venueName,affectedSessions,crowdEstimate}`、`confidence` | `affectedActivities[{activityId,relation,reason}]`、`affectedRoles[]`、`notificationTargets[{role,count}]` | `candidates[{venueId,rank,feasible,exclusionReason?}]`、`noSolution`、`searchedVenueIds[]` | `proposal{toVenueId,startAt,endAt}`、`diff{venue,sessions,resourceChanges}`、`rationale`、`assumptions[]` |
| 影响 | 只影响指挥台的标签与排序理由 | 只影响门户提示与通知对象 | 只影响排除理由与展示排序 | 只影响差异展示与审批依据 |
| 失败降级 | `severity=UNKNOWN`，流程继续 | 空列表 + `IMPACT_UNAVAILABLE` | **回退确定性扫描**，候选照常产出 | 用模板生成 `rationale`，差异取自实体数据 |

### 3.3 确定性护栏（最重要的一条）

契约规定「首个符合条件的备选按 `venueId` 升序取出」。因此：

1. 选哪个场地 **只由** `validateVenue` 决定，Agent 不得改变。
2. `AG-SCHED` 的 `feasible=true` 但 `validateVenue` 不通过 → 记 `RULES_MISMATCH`，按规则结果为准。
3. `AG-SCHED` 的 `feasible=false` 但 `validateVenue` 通过 → 记 `RULES_MISMATCH`，仍按规则结果为准。
4. `AG-PLAN` 返回的 `proposal.toVenueId` 必须等于 `chosenVenueId`，否则 `PROPOSAL_MISMATCH`，丢弃该输出。
5. 所有 `RULES_MISMATCH` 计数进验收证据：它的值就是「Agent 到底有没有干活」的证明。

### 3.4 编排器契约（BE-1）

```
1 建任务 → 202 {jobId, location}；状态 QUEUED
2 锁快照（planVersionId + resourceSnapshotId + ruleVersionId）
3 AG-EVENT     → 降级可继续
4 AG-IMPACT    → 降级可继续
5 AG-SCHED     → 失败则确定性扫描；两者都无解才返回 NO_FEASIBLE_SOLUTION
6 validateVenue 逐场地复核 → 取 venueId 最小的通过者
7 无通过者 → NO_FEASIBLE_SOLUTION + 每个场地的 exclusionReason
8 AG-PLAN      → 降级可继续
9 写入前检查 STALE_BASELINE（快照已变则整体作废）
10 候选 PENDING_REVIEW，附 baseline、快照、规则版本、runId 链
```

## 4. HTTP 接口归属与消费方

| 方法路径 | 实现 | 调用方 |
| --- | --- | --- |
| `POST /auth/login`、`POST /auth/logout`、`GET /me`、`GET /activities` | BE-1 | FE-2（壳）、FE-1 |
| `POST /activities/{id}/incidents`、`GET /incidents` | BE-1 | FE-1 |
| `POST /planning-jobs`、`GET /planning-jobs/{jobId}`、`GET /candidates/{id}` | BE-1 | FE-1 |
| `POST /approvals` | BE-2 | FE-1 |
| `GET /published-plan`、`GET /me/notifications` | BE-2 | FE-2 |
| `GET /me/tasks`、`POST /tasks/{taskId}/feedback` | BE-2 | FE-1 |
| `POST /check-ins`、`GET /check-ins/summary` | BE-2 | FE-2 |
| `GET /health`（新增） | BE-1 | 部署与复跑 |

**前端不得手写请求/响应类型**，一律从 `openapi.json` 生成；后端改任一字段，同一 PR 内更新 OpenAPI 与 `frontend/mocks/`。

## 5. 无歧义的六条硬规则

1. **命名**：JSON 用 camelCase，Python 用 snake_case，转换只在一层做（BE-1 的序列化层）。
2. **ID 前缀**：`act-` / `plan-` / `job-` / `cand-` / `appr-` / `pub-` / `tsk-` / `chk-` / `run-`。跨模块只传字符串 ID，演示时按前缀串链路。
3. **时间**：一律 RFC3339 UTC 传输，界面按 `Asia/Shanghai` 展示；区间含起点不含终点。
4. **幂等键格式**：`<role>:<operation>:<resourceId>:<ulid>`；`approvals`、`incidents`、`planning-jobs`、`tasks/feedback` 必填；**签到不用幂等键，靠 `activityId+participantId` 唯一约束**。
5. **错误体固定** `{code,message,requestId,details?}`，`code` 是封闭枚举，新增必须改 OpenAPI。
6. **状态机封闭**：job `QUEUED→RUNNING→{SUCCEEDED,NO_FEASIBLE_SOLUTION,FAILED}`；candidate `PENDING_REVIEW→{APPROVED,REJECTED}`；task `ASSIGNED→ARRIVED`；非法跃迁返回 409 `INVALID_TASK_TRANSITION`。

## 6. 错误码 → 界面行为（FE-1 / FE-2 共同实现）

| code | HTTP | 指挥台 | 门户/签到 |
| --- | --- | --- | --- |
| `PLAN_VERSION_CONFLICT` | 409 | 提示「基线已更新」+ 重新查询候选 | — |
| `CANDIDATE_ALREADY_DECIDED` | 409 | 刷新候选，禁用审批按钮 | — |
| `RULE_VIOLATION` | 422 | 列出 `violations[].reason` | — |
| `IDEMPOTENCY_CONFLICT` | 409 | 提示重复提交，复用原键 | — |
| `TASK_VERSION_CONFLICT` | 409 | 刷新任务卡后重试 | — |
| `INVALID_TASK_TRANSITION` | 409 | 禁用非法按钮 | — |
| `INVALID_QR` | 422 | — | 「二维码无效」 |
| `CHECK_IN_CLOSED` | 422 | — | 「签到已关闭」 |
| `403` | 403 | 隐藏/禁用按钮 + 权限提示 | 回门户首页 |

## 7. 逐日与对齐检查点

| | FE-1 | FE-2 | BE-1 | BE-2 |
| --- | --- | --- | --- | --- |
| **D1** | 指挥台骨架，读 fixture 渲染 | 登录壳 + 客户端 + 门户骨架 | 入口、会话、四签名 stub、迁移 001、幂等骨架 | `AgentRun`/`StageResult` 实现 + stub 模型 + 审批事务骨架 |
| **D2** | 五态 mock 全流程 | 签到页 + 错误态 | 快照 + 规则 + 编排器骨架（Agent 用 stub） | 审批事务接 fixture 候选 + 签到服务 |
| **D3** | 接真接口：异常/任务/候选 | 接真：登录/已发布/签到 | 四个 Agent 接入 + 编排器完成 | 版本与 activatePlan 真事务 + 任务反馈 |
| **D4** | 审批 409/422 分支 + 任务卡 | 通知视图 + 移动端 | 部署、健康、全链路 | 通知视图 + 复跑脚本 |
| **D5** | 交互修复 + 演示脚本 | 真机核对 + 证据 | 干净环境复跑 | 证据汇总 |

**三个不可推迟的检查点**

- **D1 12:00 类型冻结**：`contracts.py` 与 `openapi.json` 当天定稿并打 tag，之后只允许加字段，不允许改名。
- **D2 18:00 首个 mock 端到端**：FE-1 用五套 fixture 走完「上报→候选→审批」全流程。
- **D4 18:00 真链路**：主会场故障 → 换场 → 审批发布 → 派单 → 通知 → 签到，一次跑通。

## 8. 削减（第 1 天就生效）

| 砍掉 | 省 |
| --- | --- |
| 独立通知表 → 已发布视图派生字段 | 0.5 |
| 签到汇总接口 | 0.25 |
| e2e 自动化 → 手工步骤 + 记录 | 0.25 |
| 已发布视图并入活动读取 | 0.25 |
| 活动草稿编辑与资源管理后台 | 1.0 |

**不砍**：审批发布事务、越权拒绝、签到去重、重启复跑。

## 9. 验收一票一人

| 门槛 | 唯一责任人 |
| --- | --- |
| W-01 换场与冲突 | BE-1 |
| W-02 批准发布 | BE-2 |
| W-03 驳回与越权 | BE-1 |
| W-04 无解与过期 | BE-1 |
| W-05 签到去重 | BE-2 |
| W-06 重启复跑 | BE-1 |

其他人只提交证据，不并列署名。

## 10. 三条协作约束

1. **跨目录例外**：FE-1 / FE-2 写的 Agent 必须落在 `backend/planning/agents/<name>/`，单文件 + fixture，且遵守 `contracts.py` 协议，PR 需 BE-1 review。除这一处，前端不改后端目录。
2. **BE-2 的模型平台先于业务**：D1 必须先交 adapter + 校验 + 失败分流，因为 BE-1 的编排器要靠它做降级测试。
3. **谁改契约谁改三处**：OpenAPI、mock fixture、实现，同一 PR；消费方在 PR 里点名确认。
