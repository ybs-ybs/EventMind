# 一周版接口契约

前端、后端和 mock 共同使用 [OpenAPI 3.1](openapi.json)。其中定义本周 16 个可调用接口的请求、响应、类型、必填项、枚举、权限、状态码及 JSON 示例。下文定义跨请求的业务行为和后端模块交接。接口变更由提供方与使用方同步评审，并一起更新契约、mock 和实现。

## 接口清单与提供方

路径统一以 `/api/v1` 开头。

| 提供方 | 方法及路径 | 可用角色 |
| --- | --- | --- |
| BE-1 | `POST /auth/login` | 公开登录入口 |
| BE-1 | `POST /auth/logout`、`GET /me`、`GET /activities` | 已登录演示角色 |
| BE-1 | `POST /activities/{activityId}/incidents` | 场地管理员 |
| BE-1 | `GET /activities/{activityId}/incidents` | 场地管理员、指挥负责人 |
| BE-1 | `POST /activities/{activityId}/planning-jobs` | 指挥负责人 |
| BE-1 | `GET /activities/{activityId}/planning-jobs/{jobId}` | 指挥负责人 |
| BE-1 | `GET /activities/{activityId}/candidates/{candidateId}` | 指挥负责人 |
| BE-2 | `POST /activities/{activityId}/approvals` | 指挥负责人 |
| BE-2 | `GET /activities/{activityId}/published-plan`、`GET /me/notifications` | 已登录演示角色 |
| BE-2 | `GET /me/tasks`、`POST /activities/{activityId}/tasks/{taskId}/feedback` | 工作人员本人 |
| BE-2 | `POST /activities/{activityId}/check-ins` | 有资格的活动参与者 |
| BE-2 | `GET /activities/{activityId}/check-ins/summary` | 指挥负责人 |

合成数据导入由 BE-1 的启动脚本完成，包含 V1、资源占用和初始发布记录。活动草稿编辑、通用资源管理及第三方认证接口属于后续产品范围。

## 通用协议

- **身份**。登录返回不透明的演示会话令牌。除登录外，请求发送 `Authorization: Bearer <accessToken>`。登录、`/me` 及注销由 BE-1 实现；浏览器持有当前会话，收到 401 后清除会话并回登录页。演示账号由组内本地配置提供，OpenAPI 中的凭据都是占位值。
- **授权**。每个接口先检查会话与角色，再检查活动、场地或本人记录的范围。无有效会话返回 401，角色或活动范围不匹配返回 403。允许访问活动但资源编号不存在、归属与路由活动不符或任务不属于本人时返回 404。列表只返回已授权数据。
- **格式**。JSON 请求使用 `Content-Type: application/json`；成功体直接返回契约对象，集合使用 `{"items":[]}`。本周列表无分页。错误体固定为 `{code,message,requestId,details?}`。所有响应带 `X-Request-Id`，错误体的 `requestId` 与响应头一致。客户端根据 `code` 处理错误。
- **时间和排序**。时间戳用 RFC 3339，按活动时区展示，资源占用使用包含起点、排除终点的区间。活动按 `startAt` 升序，事件和通知按提交时间降序，任务按当前状态分组后按 `taskId` 升序，同一排序值按实体 ID 升序。
- **写入重试**。上报、规划、审批和任务反馈必须提供 `Idempotency-Key`，格式为 `<role>:<operation>:<resourceId>:<ulid>`。服务端按用户、操作、完整资源路径和键查找已成功请求，核对标准化后的 JSON。相同载荷重放相同的 HTTP 状态和业务结果，规划重放也返回原来的 `Location`。同键不同载荷返回 409；每次 HTTP 响应使用本次的请求追踪 ID。鉴权先于重放，业务写入和去重记录同事务提交。本周去重记录随演示数据持久化。签到依赖业务唯一键，不使用幂等键。
- **状态码**。400 表示请求格式或缺字段，401 表示认证失败，403 表示权限不足，404 表示对象在当前访问范围内无法取得，409 要求区分版本冲突、已审批、任务状态冲突和幂等冲突，422 表示业务校验未通过，503 表示暂时无法处理。规划任务已经受理后，计算失败由查询接口用 200 和任务失败状态返回。

## 一条完整调用链

1. FE-2 使用 `POST /auth/login` 获取会话，用 `GET /activities` 获取有权操作的活动。所有角色都可以读取该活动的 `published-plan`。最初看到 V1。
2. 场地管理员上报停用，只传 `description` 和 `occurredAt`。BE-1 按活动当前计划找到主会场，在同一个事务写故障事件和由 BE-1 更新的停用状态。停用操作对已经停用的同一场地不增加状态版本。BE-1 按 `activityId + venueId` 检查场地管理权限。
3. 指挥负责人以 `incidentId` 发起规划。BE-1 的编排器在受理时绑定当前有效计划版本，返回 202 和 `Location`。FE-1 每秒查询一次，终态停止轮询，前端可以在 30 秒后提示稍后继续查看。后端状态由 `QUEUED` 到 `RUNNING`，再到 `SUCCEEDED`、`NO_FEASIBLE_SOLUTION` 或 `FAILED`。只有成功状态有候选 ID，只有失败状态有 `failureCode`。前两种运行中状态的列表为空。基础计划改变后，旧任务可以返回 `STALE_BASELINE`，由负责人重新发起。
4. FE-1 按候选 ID 查询差异。候选含 `basePlanVersionId`、资源快照、规则版本及场地差异。BE-2 接收候选 ID、`expectedPlanVersionId` 和决定，驳回时还要求 `comment`。批准返回 201 及发布编号；驳回返回 201 和审批编号，保持原计划。
5. 批准时 BE-2 与 BE-1 在同一数据库事务中锁定或以等价的并发保护读取**候选、当前计划和相关资源占用**。若基线不符返回 `PLAN_VERSION_CONFLICT`，若候选已决定返回 `CANDIDATE_ALREADY_DECIDED`，若当前规则不通过返回 `RULE_VIOLATION`，详情中的 `violations` 列出 `ruleId`、`ruleVersionId`、`field`、`reason`。成功时记录决定、新有效版本、占用及发布记录，同时为预设引导员创建一条任务，并生成受影响人员的通知记录。事务提交后，门户、任务和通知才可读。按发布与接收者去重，任务按发布和任务种类去重。
6. 工作人员读取本人任务，以 `expectedVersion` 将 `ASSIGNED` 改为 `ARRIVED`，成功后版本加一。仍在处理原动作时复用原键。版本过期返回 `TASK_VERSION_CONFLICT`，使用新键尝试非法状态转换返回 `INVALID_TASK_TRANSITION`。
7. FE-2 从扫码入口取得活动编号和二维码 token，登录后只把 token 放入签到 JSON。BE-2 先校验角色、活动资格、token 和有效窗口，再按 `activityId + participantId` 做持久化唯一约束。首次签到返回 201 与 `alreadyCheckedIn:false`，合法重扫返回 200 与 `alreadyCheckedIn:true`，回执 ID 和时间相同。无效凭据返回 422 `INVALID_QR`，窗口关闭返回 422 `CHECK_IN_CLOSED`。指挥负责人读取有效记录汇总，重扫只计一人。

## 后端模块接口

下表为同进程服务签名，名字使用与框架对应的命名风格即可。持久化写入共享事务对象 `Tx`，由启动入口注入服务。公共 DTO 字段与 OpenAPI 一致，模块间可另带审计字段。

| 提供 → 使用 | 调用及返回 | 责任边界 |
| --- | --- | --- |
| BE-1 → 编排器、BE-2 | `requireAccess(actorId, role, activityId, venueId?) -> ActorContext` | 提供已认证主体的角色和范围，场地管理还检查授权场地。 |
| BE-1 → 编排器 | `markVenueUnavailable(tx, activityId, actorId) -> {venueId, resourceVersionId}` | 从事务内当前计划确定场地，原子更新状态。编排器同事务登记事件。 |
| BE-1 → 编排器、BE-2 | `readPlanningSnapshot(tx, activityId) -> PlanningSnapshot` | 每份快照绑定当前生效计划和规则版本，供一致读取。BE-2 在审批事务里读取最新快照。 |
| BE-1 → 编排器、BE-2 | `validateVenue(snapshot, proposal) -> {passed, violations}` | 提供同一确定性校验，编排器用于候选筛选，BE-2 在审批时复用。 |
| BE-1 → BE-2 | `getCandidateForDecision(tx, activityId, candidateId) -> Candidate` | 返回待审候选及基线，按事务并发保护单次决定。 |
| BE-1 → BE-2 | `recordCandidateDecision(tx, candidateId, expectedStatus, decision) -> Candidate` | BE-2 在审批事务内把 `PENDING_REVIEW` 改为 `APPROVED` 或 `REJECTED`。更新冲突使审批事务失败，避免重复决定。 |
| BE-1 → BE-2 | `activatePlan(tx, activityId, expectedPlanVersionId, proposal) -> {publishedPlanVersionId, version}` | BE-1 复核当前计划、最新占用和规则，在同一事务提交前完成版本与占用写入。BE-2 主持事务并写审批、发布、任务与通知。 |
| BE-2 → BE-1 | 无本周运行时依赖 | 人员替补和任务摘要留到后续迭代。 |

`PlanningSnapshot` 包含 `activityId, planVersionId, resourceSnapshotId, ruleVersionId, currentVenueId, startAt, endAt, expectedAttendees, venues, reservations`。其中 `venues[]` 包含 `venueId, name, capacity, available`；`reservations[]` 包含 `venueId, activityId, startAt, endAt`，只包含当前生效占用。 `proposal` 包含 `toVenueId, startAt, endAt`，本周固定保留原活动时段。规则检查场地启停、人数容量与交叠占用。首个符合条件的备选按 `venueId` 排序取出，其他已排除场地必须带理由。

## 前后端同时开工

- **FE-1、FE-2** 从 OpenAPI 的 `requestBody.content.application/json.examples` 和 `responses.*.content.application/json.examples` 取样例。共享的 `activity-demo-01`、`plan-v1`、`plan-v2`、`job-demo-01` 和 `candidate-demo-01` 贯穿同一场景。实现页面时可切换成功、等待、无解、驳回与重复签到的样例。
- **BE-1** 先跑登录、会话与活动查询，同时发布 `PlanningSnapshot` 的固定实现与四个服务签名 stub。**BE-2** 在候选尚未接通时用同一候选样例验证真实审批写入，并先交付模型适配器与运行记录供编排器做降级测试。
- **联调** 先按契约对齐字段和返回码，再切换真实 API。任何新增字段、状态或变更行为都在同一 PR 更新 OpenAPI，并由消费方负责人核对。
