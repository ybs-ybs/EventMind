# EventMind 数据库

BE-1 维护迁移编号和共享表。当前 001 覆盖 BE-1 的 11 张表，使用 MySQL 8.0.17 及以上的 8.0 版本、InnoDB、utf8mb4，业务 ID 区分大小写。物理外键为 0。每人可使用独立本地库，联调时让前端连接同一后端。

## 首次安装

在仓库根目录用 mysql -u root -p 登录本机 MySQL。以下操作针对新开发库。已有同名库时先核对用途和表结构，001 不会升级同名旧表，也不会导入 SQLite 数据。

在 MySQL 控制台执行下列命令。MySQL 8.0.18 起可自动生成密码，保存 CREATE USER 返回的密码。8.0.17 请改用 IDENTIFIED BY 加自行设置的强密码。已有应用账号时跳过创建并核对权限。

~~~sql
CREATE DATABASE eventmind CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin;
USE eventmind;
SOURCE backend/migrations/001_mysql.sql
SOURCE backend/migrations/002_operations.sql
SOURCE backend/migrations/003_field.sql
SOURCE backend/migrations/004_management.sql
SOURCE backend/migrations/005_resources.sql
CREATE USER 'eventmind'@'localhost' IDENTIFIED BY RANDOM PASSWORD;
GRANT SELECT, INSERT, UPDATE, DELETE ON eventmind.* TO 'eventmind'@'localhost';
SHOW TABLES;
~~~

已有库只执行缺少的后续编号。已有 003 的库先执行 004_management.sql。已有 004 的库执行 `SOURCE backend/migrations/005_resources.sql` 后再启动新后端，原有 22 张表保持不变，总计 25 张。004、005 均可重复执行。SQLite 由启动入口自动补表。

005 新增 equipment（逐台设备及维护权限）、resource_requirements（活动人员和设备需求）、equipment_bookings（按设备与计划版本保留占用历史）。升级前完成在途审批，缺少资源明细的旧候选须重新规划。回退后端前应暂停换场审批，旧代码无法维护设备占用。

004 新增 activity_drafts（草稿及版本）、staff_availability（按活动和工作人员存可用区间）、activity_dependencies（前置关系）、venue_scopes（场地维护权限）。上线先迁移再更新服务。回退服务时保留新表和已有活动，旧代码不会执行新增的可用时间检查。

003 新增 operation_settings、deliveries、operation_entries，保存签到窗口与引导员、投递状态、任务反馈及人工意见。002 新增 approvals、publications、tasks、check_ins，分别保存审批决定、版本变更前后快照与接收人、引导任务及反馈、签到回执。

按 [启动说明](../core/README.md) 安装依赖并运行 deploy/start.ps1。默认连接 127.0.0.1 端口 3306，用户名和库名均为 eventmind。可覆盖 EVENTMIND_MYSQL_HOST、EVENTMIND_MYSQL_PORT、EVENTMIND_MYSQL_USER、EVENTMIND_MYSQL_DATABASE。脚本提示输入 EVENTMIND_MYSQL_PASSWORD 和 EVENTMIND_DEMO_PASSWORD。前者用于连接数据库，后者仅在 users 为空时初始化演示账号。请勿将密码提交到仓库。演示环境使用单个服务进程。

## 逻辑关联与约束

| 表 | 写入和查询约定 |
|---|---|
| users、sessions | sessions.user_id 对应 users.id。会话按令牌摘要查询，expires 索引用于过期清理。用户的活动和场地权限保存在 JSON 数组中。 |
| activities、venues、reservations | 占用记录同时引用活动和场地。按场地和时间段查询，容量非负。占用主键只能防止相同起点的重复记录，不能保证时段互斥。 |
| incidents | activity_id、venue_id、reported_by 分别关联活动、场地、用户。按活动与上报时间检索。 |
| planning_jobs | 通过 activity_id 和 incident_id 关联同一活动的事件。保存基准计划版本和输入快照，按状态检索任务。 |
| planning_stage_runs | job_id 关联任务。同一任务每个 stage 仅一行。 |
| candidates | job_id 关联任务。同一任务每个目标场地仅一行。审批前复核活动、基准版本和当前状态。 |
| audit_events、replays | 按活动和时间或请求 ID 追踪审计。幂等键作为 replays 主键，保存请求体和结果，重复请求须核对请求体。 |

业务 ID、状态等查询字段独立存列。payload 保存业务详情，写入时与查询字段同步。时间窗口统一使用 UTC 的 YYYY-MM-DDTHH:MM:SSZ 格式，按左闭右开区间比较。

## 并行开发约定

- 写入前在同一事务中校验父记录存在、活动一致和调用人权限。不要直接删除被引用的活动、用户、场地或任务，数据库不会自动级联清理。
- BE-2 新增审批、计划版本、发布、派单、反馈和签到表时提交独立迁移，由 BE-1 分配下一个编号。不要在已部署的 001 上追加字段。当前 activities.published 是已发布计划快照，不能用它替代版本历史。
- 建议计划版本按活动与版本号唯一，签到按活动与参与者唯一。生效时先锁活动，再按 ID 排序锁相关场地，复核版本与占用冲突，最后在同一事务中更新版本、占用、发布快照和审计。该流程需要 BE-2 实现。
- 联调后在选定库的 MySQL 控制台执行 SOURCE backend/migrations/check_links.sql 。正常返回零行。该脚本只检查列出的关联，检查未释放设备的占用冲突，不检查 JSON 权限数组、历史快照和其他资源的时段重叠。发现异常先核对写入事务，不要直接删数据。
