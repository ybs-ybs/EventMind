# 前端

FE-1 负责 `console/`：指挥台、任务卡、审批交互与界面级 mock。FE-2 负责 `portal/`：登录壳、统一 API 客户端、参与者门户、签到页与移动端适配。

请求与响应类型从 `contracts/openapi.json` 生成，不手写；mock 样例与 OpenAPI 在同一 PR 内更新。界面必须覆盖 `403`、`409`、`422` 三类失败的文案与操作分支。

## 共享前端入口

在 `frontend/` 执行 `npm ci`。切换模式时停止原进程，再运行相应命令。

| 命令 | 环境与请求路径 |
| --- | --- |
| `npm run dev:mock` | 加载 .env.mock，启用 MSW 和演示工具 |
| `npm run dev:real` 或 `npm run dev` | 加载 .env.development，默认经同源 /api/v1 代理访问本机 8000 |
| `npm run build:integration` | 联调构建，可在 .env.integration.local 设置 VITE_API_BASE_URL |
| `npm run build` | 生产构建，可在 .env.production.local 设置 VITE_API_BASE_URL |

两种构建都禁用 MSW、调试浮层和模拟会话。部署 dist 时由站点反向代理 /api/v1，并为 /portal、/console 和 /login 等前端路径配置 index.html 回退。Vite 开发代理不随静态文件部署。

共享入口按角色打开门户或指挥台。同一网址及标签页内共享登录、注销和会话恢复。直接访问 `/console/incidents`、`/console/tasks` 或签到链接时，登录会恢复原地址。指挥台自己的独立入口与专用模拟场景可继续按 `console/README.md` 启动。

### 模拟模式

用 `demo-participant` 和任意非空合成密码登录模拟参与者。
模拟登录、注销、身份、健康检查、活动、通知和签到在浏览器内处理，不访问后端。
演示活动为 `act-demo-01`，有效模拟签到凭据为 `demo-qr-act-demo-01`。
MSW 在应用渲染前启动，请使用 localhost、127.0.0.1 或 HTTPS。刷新同一标签页保留发布状态与签到记录。
FE-1 可在 `mocks/console/index.ts` 的 consoleHandlers 中注册处理器，共享入口已接入该数组。
所有模拟响应带 `X-EventMind-Source: mock` 和独立的 `X-Request-Id`。

### 门户演示

- 登录后在右下角点击“MOCK 数据” → “触发 V2 换场生效”，再次读取活动及通知可见备用场地 B。初始 V1 无通知。
- “模拟会话过期”使下一次受保护请求返回 401，登录后回到原地址。“重置演示”保留身份并回到 V1，清空模拟签到。
- 控制台也可调用 `window.__EVENTMIND_DEMO__` 的 `publishV2()`、`expireSession()`、`reset()`，随后重新请求或刷新。
- `demo-forbidden` 无权查看活动或签到，`demo-commander` 可查看但不能签到，其他合成账号模拟不同参与者。
- 签到传 `{"qrToken":"demo-qr-act-demo-01"}`，首签 201，重扫 200。回执字段为 `checkInId`。传 `invalid-qr` 或 `closed-qr` 验证两种 422。
- 在 frontend 运行 `npm test -- mocks/portal/contract.test.ts`，使用 MSW Node 处理器和 OpenAPI 响应 Schema 验证场景。

### 真实联调与代理

复制 `.env.example` 为 `.env.development.local` 后覆盖个人设置，修改后重启。保留 `VITE_API_BASE_URL=/api/v1`，只改 `API_PROXY_TARGET` 为后端 origin（不含路径），代理会完整保留 /api/v1 前缀。也可临时执行：

```sh
API_PROXY_TARGET=http://127.0.0.1:9000 npm run dev:real
```

若 VITE_API_BASE_URL 为绝对服务地址（可含 /api/v1），浏览器将绕过代理，需要后端允许跨域和暴露 X-Request-Id。进程环境变量优先于模式文件，若曾导出 VITE_USE_MOCK，切换前请取消该覆盖。不要把密码或扫码凭据写入 VITE_ 变量或提交到仓库。

### 真实 HTTP 冒烟

此检查会写入一条签到记录。使用有资格、尚未签到的合成参与者和有效窗口。已签到的库再次执行时首个请求将返回 200，脚本会明确报告未验证首签，不会清库。

从仓库根目录使用已安装后端依赖的 Python 启动课堂 FastAPI（SQLite，签到时间固定，使用 build/course-demo.db）。另开终端在 frontend 运行检查。以下密码只用于本地合成演示库。

```sh
python -m uvicorn backend.operations.demo:app --host 127.0.0.1 --port 8000
# 另一个终端，从仓库根目录执行
cd frontend
SMOKE_PASSWORD=course-demo npm run smoke
```

默认通过 .env.development 的地址访问后端。要通过 Vite 代理检查，在运行 dev:real 后指定相应地址，例如 `SMOKE_BASE_URL=http://127.0.0.1:5173/api/v1`。
自定义联调环境请在 .env.development.local 或进程环境提供以下变量。

| 变量 | 默认值 |
| --- | --- |
| SMOKE_PASSWORD | 必填 |
| SMOKE_USERNAME | demo-participant |
| SMOKE_ACTIVITY_ID | act-demo-01 |
| SMOKE_QR_TOKEN | demo-qr-act-demo-01 |
| SMOKE_BASE_URL | VITE_API_BASE_URL 相对 API_PROXY_TARGET 解析 |

脚本按 OpenAPI 校验登录、本人、活动及发布计划、通知、首次和重复签到的请求体与响应体，检查 X-Request-Id、身份和回执一致性。失败返回非零退出码。MySQL 使用实际签到窗口，需提供当前有效的活动和二维码。

### 客户端复用

`@/` 指向 frontend 根目录。页面复用已接入会话管理的 api 单例，按 OpenAPI 原路径模板调用。
请求和返回类型自动推导，显式引用类型可使用 `Schema['PublishedPlan']` 等。

```ts
import { api, useUser, LoginForm, RoleNav } from '@/shared/auth'
import { ApiError, type Schema } from '@/shared/api'

const { items } = await api.get('/activities')
const receipt = await api.post('/activities/{activityId}/check-ins', {
  path: { activityId }, body: { qrToken },
})
```

异常上报、规划、审批、任务反馈由调用方在与 body 同级的 idempotencyKey 传入符合契约的键，重试沿用原键。
捕获 ApiError 后按 code 区分无权访问、冲突需刷新和业务校验失败，requestId 用于定位问题。
登录壳负责恢复身份与显示导航，各业务页负责路由内容。角色入口可通过 RoleNav 的 links 参数覆盖。

运行 `npm run generate:api` 从仓库契约重新生成声明，禁止手改生成物。
执行 `npm test`、`npm run typecheck` 和 `npm run build` 验证。

### 参与者门户与扫码签到

- `/portal` 展示已发布安排。参与者展开活动卡可读取该活动的本人签到回执和已发布公告。“刷新最新安排”同时获取活动与本人通知。`/portal/notifications` 展示通知。
- 扫码入口为 `/portal/activities/:activityId/check-in?token=...`。生成链接时对 token 做 URL 编码。未登录时先登录，回跳后需要点击“确认签到”，不会自动提交。
- 在模拟模式打开右下角“MOCK 数据”，可换场、模拟过期、重置和打开四种签到链接。重扫请再次打开正常链接。场地取自当前发布版本，签到回执接口本身不返回场地。
- 运行 `npm test -- portal/App.test.tsx` 验证门户主线、回跳和重试。跨域联调时需暴露 X-Request-Id 响应头。
