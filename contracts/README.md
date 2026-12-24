# 一周版接口契约

前端、后端和 mock 共同使用 [OpenAPI 3.1](openapi.json)。其中定义当前 39 个可调用接口的请求、响应、类型、必填项、枚举、权限、状态码及 JSON 示例。下文定义跨请求的业务行为和后端模块交接。接口变更由提供方与使用方同步评审，并一起更新契约、mock 和实现。

## 接口清单与提供方

路径统一以 `/api/v1` 开头。

| 提供方 | 方法及路径 | 可用角色 |
| --- | --- | --- |
| BE-1 | `POST /auth/login`、`GET /health` | 公开入口；健康检查为 200 或 503 |
| BE-1 | `POST /auth/logout`、`GET /me`、`GET /activities` | 已登录演示角色；活动列表内含 BE-2 提供的 `items[].publishedPlan` |
| BE-1 | `POST /activities/{activityId}/incidents` | 场地管理员 |
| BE-1 | `GET /activities/{activityId}/incidents` | 场地管理员、指挥负责人 |
| BE-1 | `POST /activities/{activityId}/planning-jobs` | 指挥负责人 |
| BE-1 | `GET /activities/{activityId}/planning-jobs/{jobId}` | 指挥负责人 |
| BE-1 | `GET /activities/{activityId}/candidates/{candidateId}` | 指挥负责人 |
| BE-2 | `POST /activities/{activityId}/approvals` | 指挥负责人 |
| BE-2 | `GET /me/notifications` | 已登录演示角色 |
| BE-2 | `GET /me/tasks`、`POST /activities/{activityId}/tasks/{taskId}/feedback` | 工作人员本人 |
| BE-2 | `POST /activities/{activityId}/check-ins` | 有资格的活动参与者 |

合成数据导入由 BE-1 的启动脚本完成，包含 V1、资源占用和初始发布记录。活动草稿、场地维护、人员日历和前置依赖见下文。第三方认证留待后续。

## 通用协议

- **身份**。登录返回不透明的演示会话令牌。除登录和健康检查外，请求发送 `Authorization: Bearer <accessToken>`。登录、`/me` 及注销由 BE-1 实现；浏览器持有当前会话，收到 401 后清除会话并回登录页。演示账号由组内本地配置提供，OpenAPI 中的凭据都是占位值。
- **授权**。每个接口先检查会话与角色，再检查活动、场地或本人记录的范围。无有效会话返回 401，角色或活动范围不匹配返回 403。允许访问活动但资源编号不存在、归属与路由活动不符或任务不属于本人时返回 404。列表只返回已授权数据。
- **格式**。JSON 请求使用 `Content-Type: application/json`；成功体直接返回契约对象，集合使用 `{"items":[]}`。本周列表无分页。错误体固定为 `{code,message,requestId,details?}`。所有响应带 `X-Request-Id`，错误体的 `requestId` 与响应头一致。客户端根据 `code` 处理错误。
- **时间和排序**。时间戳用 RFC 3339 UTC（以 Z 结尾），按 Asia/Shanghai 展示，资源占用使用包含起点、排除终点的区间。活动按 `startAt` 升序，事件和通知按提交时间降序，任务按当前状态分组后按 `taskId` 升序，同一排序值按实体 ID 升序。
- **写入重试**。上报、规划、审批和任务反馈必须提供 `Idempotency-Key`，格式为 `<role>:<operationId>:<resourceId>:<ulid>`。角色取会话角色枚举，`operationId` 取 OpenAPI；任务反馈用 `taskId`，其他写接口用 `activityId`，ULID 使用大写。解析出的角色和资源必须与会话及路径一致。服务端按用户、操作、完整资源路径和键查找已成功请求，核对标准化后的 JSON。相同载荷重放相同的 HTTP 状态和业务结果，规划重放也返回原来的 `Location`。同键不同载荷返回 409；每次 HTTP 响应使用本次的请求追踪 ID。鉴权先于重放，业务写入和去重记录同事务提交。本周去重记录随演示数据持久化。签到依赖业务唯一键，不使用幂等键。
- **状态码**。400 表示请求格式或缺字段，401 表示认证失败，403 表示权限不足，404 表示对象在当前访问范围内无法取得，409 要求区分版本冲突、已审批、任务状态冲突和幂等冲突，422 表示业务校验未通过，503 表示暂时无法处理。规划任务已经受理后，计算失败由查询接口用 200 和任务失败状态返回。

## 一条完整调用链

1. FE-2 使用 `POST /auth/login` 获取会话，用 `GET /activities` 获取有权操作的活动。所有演示角色从活动列表的 `items[].publishedPlan` 读取有权查看的 V1。审批后重新拉取活动列表可见 V2。
2. 场地管理员上报停用，只传 `description` 和 `occurredAt`。BE-1 按活动当前计划找到主会场，在同一个事务写故障事件和由 BE-1 更新的停用状态。停用操作对已经停用的同一场地不增加状态版本。BE-1 按 `activityId + venueId` 检查场地管理权限。
3. 指挥负责人以 `incidentId` 发起规划。BE-1 的编排器在受理时绑定当前有效计划版本，返回 202 和 `Location`。FE-1 每秒查询一次，终态停止轮询，前端可以在 30 秒后提示稍后继续查看。后端状态由 `QUEUED` 到 `RUNNING`，再到 `SUCCEEDED`、`NO_FEASIBLE_SOLUTION` 或 `FAILED`。只有成功状态有候选 ID，只有失败状态有 `failureCode`。前两种运行中状态的列表为空。基础计划改变后，旧任务可以返回 `STALE_BASELINE`，由负责人重新发起。
4. BE-1 将事件分析阶段的严重级和标签投影为事件的 `riskSeverity` 和 `riskTags`；事件首次上报或分析降级时使用 UNKNOWN 和空列表。FE-1 按候选 ID 查询基线、快照、规则版本、场地差异与 `agentRunIds`。BE-2 接收候选 ID、`expectedPlanVersionId` 和决定，驳回时还要求 `comment`。批准返回 201 及发布编号；驳回返回 201 和审批编号，保持原计划。
5. 批准时 BE-2 与 BE-1 在同一数据库事务中锁定或以等价的并发保护读取**候选、当前计划和相关资源占用**。若基线不符返回 `PLAN_VERSION_CONFLICT`，若候选已决定返回 `CANDIDATE_ALREADY_DECIDED`，若当前规则不通过返回 `RULE_VIOLATION`，详情中的 `violations` 列出 `ruleId`、`ruleVersionId`、`field`、`reason`。成功时记录决定、新有效版本、占用及发布记录，同时为本活动引导员创建一条任务，并将受影响的接收人 ID 快照写入发布记录。事务提交后，门户和任务可读，通知从该发布记录按接收人派生，`notificationId` 对同一发布与接收人保持稳定。任务按发布和任务种类去重。
6. 工作人员读取本人任务，以 `expectedVersion` 将 `ASSIGNED` 改为 `ARRIVED`，成功后版本加一。仍在处理原动作时复用原键。版本过期返回 `TASK_VERSION_CONFLICT`，使用新键尝试非法状态转换返回 `INVALID_TASK_TRANSITION`。
7. FE-2 从扫码入口取得活动编号和二维码 token，登录后只把 token 放入签到 JSON。BE-2 先校验角色、活动资格、token 和有效窗口，再按 `activityId + participantId` 做持久化唯一约束。首次签到返回 201 与 `alreadyCheckedIn:false`，合法重扫返回 200 与 `alreadyCheckedIn:true`，回执 ID 和时间相同。无效凭据返回 422 `INVALID_QR`，窗口关闭返回 422 `CHECK_IN_CLOSED`。验收时查询持久化记录核对重扫只计一人，负责人可调用 GET /activities/{activityId}/check-ins 查看汇总。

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
| BE-2 内部 | `activatePlan(tx, activityId, expectedPlanVersionId, proposal) -> {publishedPlanVersionId, version}` | BE-2 主持事务，调用 BE-1 提供的最新快照、候选锁定及规则校验，完成版本、占用、审批、发布与任务写入。 |
| BE-2 → BE-1 | `readPublishedPlan(activityId) -> PublishedPlan` | BE-1 授权后把 BE-2 提供的只读投影放入活动列表。每条演示活动都导入 V1。 |
| BE-2 → BE-1 | 模型运行器 | 通过应用入口注入编排器，BE-2 返回模型结构化输出与运行记录，BE-1 绑定各阶段结果。 |

`PlanningSnapshot`、`Proposal` 的 Python 结构以 [contracts.py](../backend/planning/contracts.py) 为准。快照只读取当前生效占用，排除活动本次计划自身的占用。本周保留原活动时段。规则检查场地启停、人数容量与交叠占用。首个符合条件的备选按 `venueId` 排序取出，其他已排除场地必须带理由。

## 前后端同时开工

- **FE-1、FE-2** 从 OpenAPI 的 `requestBody.content.application/json.examples` 和 `responses.*.content.application/json.examples` 取样例。共享的 `act-demo-01`、`plan-v1`、`plan-v2`、`job-demo-01` 和 `cand-demo-01` 贯穿同一场景。实现页面时可切换成功、等待、无解、驳回与重复签到的样例。
- **BE-1** 先跑登录、会话与活动查询，同时发布 `PlanningSnapshot` 的固定实现与四个服务签名 stub。**BE-2** 在候选尚未接通时用同一候选样例验证真实审批写入，并先交付模型适配器与运行记录供编排器做降级测试。
- **联调** 先按契约对齐字段和返回码，再切换真实 API。任何新增字段、状态或变更行为都在同一 PR 更新 OpenAPI，并由消费方负责人核对。

## 课程设计现场扩展

新增的 14 个操作及任务状态见 [现场联调说明](../backend/operations/README.md)。接口的操作名、请求键与字段以 openapi.json 为准。[样例](../frontend/mocks/operations.json) 按 operationId 索引。

## BE-1 第二阶段管理接口（OpenAPI 1.4.0）

全部路径以 `/api/v1/activities/{activityId}` 开头，仅授权指挥负责人可用。先从 `GET /activities` 选择有权限的活动，再调用下表。创建草稿时路径中的活动提供成员范围、时区和规则版本，新活动在首次发布后获得独立编号。

| 方法与后缀 | operationId | 行为 |
| --- | --- | --- |
| GET /management | getManagement | 列出草稿、成员、人员可用性、场地、占用、直接前置及后继。权限外的占用隐藏活动编号 |
| POST /drafts | saveDraft | 新建或整份替换草稿。成员来自当前活动，至少一名工作人员，管理员须有目标场地权限 |
| POST /drafts/discard | discardDraft | 按草稿编号和版本丢弃草稿 |
| POST /drafts/publish | publishDraft | 复核资源和依赖，原子写入活动、V1、占用、前置关系和成员授权，返回 201。草稿退出列表 |
| POST /venues | saveVenue | 新建场地或调整容量与启用状态。新资源归创建范围维护，旧场地由当前使用它的活动负责人维护。不得改动其他范围的占用或破坏已发布安排 |
| POST /availability | setAvailability | 替换本活动某工作人员的可用区间。null 恢复默认，空数组表示不可用。相邻区间可连续覆盖，重叠区间拒绝 |
| POST /dependencies | setDependencies | 用 predecessorIds 替换直接前置集合，expectedPredecessorIds 传上次读取的集合。空数组解除全部依赖 |

写操作都带 `Idempotency-Key: COMMANDER:<operationId>:<activityId>:<ulid>`。除首次发布返回 201，其他成功均为 200。创建草稿或场地时省略对象编号，expectedVersion 为 0，修改时带编号和上次读取的 version。首次设置可用时间传 0。409 时重新读取数据，422 时调整场地、容量或日程。请求样例见 [management.json](../frontend/mocks/management.json)，联调时替换编号和版本。

时间使用 UTC 整秒格式，如 `2026-01-10T13:00:00Z`。区间左闭右开。直接前置活动必须在本活动开始前或恰好在开始时结束，双方均须授权。已发布活动不通过草稿接口调整时段，换场沿用原审批链路。依赖只约束日程，不自动修改后继活动。

人员可用性在选引导员、主动派单、换场审批自动派单、替补推荐和替补批准时检查。其他活动重叠时段的未完成、未改派的当前版本任务会阻止派单。同活动允许多任务。修改日历不撤销既有任务，需要换人时按替补流程处理。未配置日历时保持原名单资格。多人活动需先在 /operations 选择引导员。

## AG-SCHED 设备和人员调度（OpenAPI 1.5.0）

下表路径以 `/api/v1/activities/{activityId}` 开头。当前角色中未单设活动组织者，由已授权的 COMMANDER 维护。写请求沿用上述幂等键。示例见 [resources.json](../frontend/mocks/resources.json)。

| 方法与后缀 | operationId | 用法 |
| --- | --- | --- |
| GET /resources | getResources | 查询本活动时段内的人员资格、共享设备、占用标志和换场需求。不会返回其他活动的任务详情 |
| POST /equipment | saveEquipment | 按实物逐台录入或更新，新增 expectedVersion 为 0，更新传 equipmentId 和当前版本。venueId 为 null 表示可移动。只有创建范围的负责人能维护，停用或恢复立即生效 |
| POST /resource-requirements | setResourceRequirements | 整体替换换场需求，staffCount 至少为 1，equipment 按 kind 指定正整数 count，类别不能重复。初始版本为 0 |

用例：录入两台同类投影仪，分别设为固定在备用 B 和可移动。配置 1 台投影仪、2 名工作人员，在 /availability 维护人员时段。上报故障，发起规划，读取任务的 resourceOptions 和候选的 allocation。仅有 1 名合格工作人员时，shortages 会列出缺少的人数。无合规候选时走原有人工处置流程。

审批成功前不会改变设备占用或派单。批准后按计划版本占用设备并给每名入选人员派发任务。驳回不占用。若返回 409 PLAN_VERSION_CONFLICT，刷新并检查设备状态、人员和需求，必要时重新规划。历史无 allocation 的候选可以驳回，批准前需重新生成。初始活动 V1、仅保存需求、手动派单均不会自动预订设备。
