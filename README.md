# EventMind

EventMind 是面向校园大型活动的策划、资源排程和现场指挥系统。一期按模块化单体协作，规划在后台执行，签到请求独立处理。

当前交付窗口约一周，以 **5 个开发日交付、最多 2 天缓冲** 排期。本周实现可演示的换场闭环，范围以 [一周交付计划与验收表](docs/backlog-and-acceptance.md) 为准，执行口径以 [人员分工与接口对齐规范](docs/team-spec-v3.md) 为准。

## 四人分工

| 角色 | 负责目录 | 认领的 Agent | 交付内容 |
| --- | --- | --- | --- |
| **FE-1 · 指挥台** | `frontend/console/` | `AG-EVENT` 事件分析 | 异常上报与列表、规划进度、候选差异与排除理由、审批确认、任务卡；四套指挥台 mock |
| **FE-2 · 门户** | `frontend/portal/` | `AG-IMPACT` 影响分析 | 登录与会话壳、共享 API 客户端与 mock 入口、参与者门户、签到页、移动端适配、错误态页面 |
| **BE-1 · 平台与编排** | `backend/core/`、`backend/planning/` | `AG-SCHED` 资源调度 | 会话与授权、活动与资源快照、确定性规则、编排器与规划任务、幂等与请求标识、迁移顺序、部署与健康检查 |
| **BE-2 · 生效与模型** | `backend/operations/`、`backend/planning/model/` | `AG-PLAN` 动态规划 | 计划版本与生效事务、审批发布、任务反馈、通知视图、签到、模型适配与运行记录 |

`contracts/` 由四人共同维护：BE-1 提供鉴权、资源、规则与规划任务，BE-2 提供审批、任务、签到与供活动接口嵌入的发布视图，FE-1 与 FE-2 核对调用契约。迁移由 BE-1 维护顺序，各模块提出自己的数据需求。

## 协作入口

- [人员分工与接口对齐规范](docs/team-spec-v3.md)：角色、四个 Agent 的接口、HTTP 归属、错误码与状态机。
- [四人开发手册](docs/development-guide.md)：目录边界、数据归属、每日协作方式。
- [一周交付计划与验收表](docs/backlog-and-acceptance.md)：8 张任务卡、逐日交接、6 项验收及原需求覆盖范围。
- [共享接口约定](contracts/README.md)与 [OpenAPI 3.1](contracts/openapi.json)：当前 36 个 HTTP 接口和 mock 示例。
- [公共开发提示词](docs/dev-prompt.md)由每位组员复制到自己的编码会话，附一份填写示例。
- [仓库开发规则](AGENTS.md)和 [PR 模板](.github/pull_request_template.md)供编码与评审使用。

从 `main` 为每项任务开独立分支，例如 `feat/fe1-01-console-shell`，通过 PR 合并，至少一位组员评审；涉及共同契约时由受影响的负责人共同审查。

首条联调链路为主会场故障 → 生成带理由的换场候选 → 负责人批准并复核 → 发布新版本、派单和通知 → 扫码签到。同一活动下的重复签到返回已有结果。

当前阶段为协作骨架和开发约定。第一天确定框架和持久化选型，前后端按同一 API 契约开工。本周使用合成活动及预置角色，四个 Agent 使用可替换的 stub 模型独立联调，真实第三方认证和模型供应方验收留待后续。
