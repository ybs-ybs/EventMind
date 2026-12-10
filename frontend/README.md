# 前端

FE-1 负责 `console/`：指挥台、任务卡、审批交互与界面级 mock。FE-2 负责 `portal/`：登录壳、统一 API 客户端、参与者门户、签到页与移动端适配。

请求与响应类型从 `contracts/openapi.json` 生成，不手写；mock 样例与 OpenAPI 在同一 PR 内更新。界面必须覆盖 `403`、`409`、`422` 三类失败的文案与操作分支。
