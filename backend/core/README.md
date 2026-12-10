# 核心后端

BE-1 负责认证授权、活动资源、排程与确定性规则、幂等与请求标识、审计写入，为编排器与生效模块提供统一服务接口。

`requireAccess`、`readPlanningSnapshot`、`validateVenue` 三个服务第一天提供签名与 stub，供 BE-2 和编排器并行开发。
