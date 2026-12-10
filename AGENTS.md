# EventMind 开发规则

## 任务和目录

- 开始前阅读 [项目入口](README.md)、[分工与接口规范](docs/team-spec-v3.md)、[开发手册](docs/development-guide.md)、[任务与验收](docs/backlog-and-acceptance.md)和[接口约定](contracts/README.md)。核对任务、所有权、已有实现和工作区状态。
- 当周任务以一周计划为准。优先完成第 5 天可演示并可复验的换场链路。完整系统的功能边界供后续迭代使用。
- FE-1 负责 `frontend/console/`，FE-2 负责 `frontend/portal/`；BE-1 负责 `backend/core/`、`backend/planning/` 并协调 `backend/migrations/`、`deploy/`；BE-2 负责 `backend/operations/` 与 `backend/planning/model/`。`tests/e2e/` 由四人各自补充场景，BE-1 汇总。
- 唯一的跨目录例外：FE-1 的 `AG-EVENT` 与 FE-2 的 `AG-IMPACT` 实现放在 `backend/planning/agents/<name>/`，单文件加 fixture，遵守 `backend/planning/contracts.py` 的协议，PR 由 BE-1 评审。除此之外前端不改后端目录。
- 使用基于 `main` 的任务分支，保留他人未提交改动。跨负责目录、共享契约、构建入口、迁移和全局依赖的变更在 Issue 或 PR 中与相关负责人对齐，记录兼容影响和验证计划。
- 模块间通过公开接口，写入由数据主责负责。接口未就绪时用已对齐的合成样例做 mock，并明确标注替换点。选型与业务阈值以团队已确认的方案为准。

## 接口与契约

- HTTP 契约以 `contracts/openapi.json` 为唯一事实源，Agent 契约以 `backend/planning/contracts.py` 为唯一事实源。两者第一天定稿并打 tag，之后只允许加字段，不允许改名。
- 改契约必须同一 PR 内改三处：OpenAPI 或 `contracts.py`、`frontend/mocks/` 的样例、实现。PR 里点名通知消费方确认。
- 前端不手写请求响应类型，一律从 OpenAPI 生成。字段名 JSON 用 camelCase、Python 用 snake_case，转换只在 BE-1 的序列化层做一次。
- 错误体固定为 `{code,message,requestId,details?}`，`code` 是封闭枚举；状态机同样封闭，新增必须改契约。
- 幂等键格式 `<role>:<operation>:<resourceId>:<ulid>`。审批、异常上报、规划任务、任务反馈必填；签到不使用幂等键，靠 `activityId + participantId` 唯一约束。

## 共用业务约束

- 服务端校验角色、活动与目标对象范围。关键操作记录可关联审计，接口错误返回可定位的标识。
- 规划后台执行，输出待审候选和基线计划、资源快照、规则版本及可解释依据。区分无解、模型超时、结构非法与依赖故障。
- Agent 只产出证据，不产出决策：候选或场地选择只由 BE-1 的确定性校验决定。Agent 结论与规则不一致时记 `RULES_MISMATCH` 并以规则为准。
- 人工审批通过后复核最新计划、资源及规则。生效版本、审批与发布记录在同一事务流程提交。通知在成功发布之后按受影响对象生成，重试保持幂等。派单和反馈关联生效版本。
- 签到校验身份、资格、二维码和时间窗口，以活动及参与者为唯一键，合法重扫返回已有结果。规划或模型故障期间，已发布信息与签到流程继续可用。
- 公开仓库使用合成数据和示例配置。凭据、真实个人资料、名单及内部原始材料通过组内授权渠道处理。

## 验证与评审

- 优先用正常入口验证本次任务。提供正向场景、适用失败场景和受影响的接口回归结果。记录真实和 mock 验证的边界。
- 按 [PR 模板](.github/pull_request_template.md)提交任务编号、改动范围、契约或迁移影响、执行的验证、结果及待联调事项。通过组员评审后合并。
- 每项验收有一名唯一责任人，见任务与验收表；其他人只提交证据，不并列署名。
