# 智能规划

BE-1 负责异常与风险队列、规划任务状态机、编排器、候选与排除理由，以及 `AG-SCHED` 资源调度。BE-2 负责 `model/` 下的模型适配、输出结构校验、运行记录、失败分流与 `AG-PLAN` 动态规划。FE-1 的 `AG-EVENT` 与 FE-2 的 `AG-IMPACT` 以单文件加 fixture 的形式放在 `agents/`，遵守 `contracts.py` 协议，PR 由 BE-1 评审。

`contracts.py` 定义 `StageResult`、`AgentRun` 与四个 Agent 的输入输出，是模块内唯一事实源，第一天定稿打 tag。Agent 只产出证据：候选与场地选择只由确定性校验决定，结论与规则不一致时记 `RULES_MISMATCH` 并以规则为准。
