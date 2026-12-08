# 一期 V1 第一批业务规划

依据 [一期 V1 需求](SaaSV1.md) 第 2.2、3.2、3.4 节。第一批交付平台登录、本人会话管理与审计写入，使用 MySQL 8 持久化。平台账号由受控命令初始化。

## 批次与依赖

| 批次 | 交付范围 |
| --- | --- |
| 1 | 平台登录、本人会话查询与撤销、退出、审计写入 |
| 2 | 平台逐租户授权、受权租户列表、事务化入驻、初始组织和首位管理员邀请 |
| 3 | 租户登录、本人激活、组织与成员维护、组织范围校验 |
| 4 | 角色版本、多份定时授权、最后管理员并发保护、权限变化后的会话失效 |
| 5 | 独立安全策略、身份复核、找回、审计查询及导出 |

第二批开始前确认租户状态转换和访问矩阵。第三批开始前确认验证和通知方式。

## MySQL 设计

| 表 | 数据与约束 |
| --- | --- |
| `platform_accounts` | UUID 主键，ASCII 小写用户名唯一，显示名称、Argon2id 密码哈希、启用或停用状态、创建时间 |
| `platform_sessions` | UUID 主键，账号外键，SHA-256 令牌摘要唯一，设备信息、创建、活动、到期和撤销时间，账号与活动时间索引 |
| `platform_login_limits` | 规范化用户名的 SHA-256 摘要为主键，记录失败次数和窗口起点，事务内串行更新 |
| `platform_audit_events` | 自增主键，执行账号、目标会话、动作、结果、原因、UTC 时间，执行账号与时间索引 |

使用 InnoDB，时间按 UTC 保存。会话空闲上限 30 分钟，绝对上限 8 小时。受保护请求重新校验账号状态、期限和撤销状态。15 分钟内五次失败后限流，成功登录清除该账号的失败计数。登录成功、退出、撤销与对应审计同一事务提交。失败、限流和尝试撤销他人会话均入审计。只持久化密码哈希和会话令牌摘要。

## API 契约

浏览器同源请求增加 `/api` 前缀。账号对象为 `{id,username,displayName}`。

| 方法与后端路径 | 请求 | 成功 |
| --- | --- | --- |
| `POST /auth/platform/login` | `{username,password}` | 200，`{account}`，签发会话 Cookie |
| `GET /auth/me` | 会话 Cookie | 200，`{account}` |
| `GET /auth/sessions` | 会话 Cookie | 200，`{items}`，只返回本人有效会话，按活动时间倒序 |
| `POST /auth/sessions/{id}/revoke` | `{reason}` | 204，本人重复撤销幂等，撤销当前会话时清除 Cookie |
| `POST /auth/logout` | `{}` | 204，撤销当前会话并清除 Cookie，重复退出幂等 |

会话字段为 `id`、`createdAt`、`lastSeenAt`、`expiresAt`、`current` 和可空 `userAgent`。时间使用 UTC RFC 3339。用户名去空白并转小写后匹配 `[a-z0-9][a-z0-9._-]{2,63}`，撤销原因去空白后长度为 1–200。

写请求要求允许的 `Origin` 和 JSON。Cookie 名为 `huamei_session`，属性为 `HttpOnly`、`SameSite=Strict`、`Path=/`，默认启用 `Secure`。本地 HTTP 验收显式关闭 `Secure`。

错误格式为 `{code,message}`。401 对应 `INVALID_CREDENTIALS` 或 `UNAUTHENTICATED`，403 对应 `FORBIDDEN_ORIGIN`，404 对应 `SESSION_NOT_FOUND`，415 对应 `UNSUPPORTED_MEDIA_TYPE`，422 对应 `VALIDATION_ERROR`，429 对应 `LOGIN_RATE_LIMITED` 并携带 `Retry-After`。他人和不存在的会话 ID 统一返回 404。

## 验收标准

在独立 MySQL 8 数据库执行迁移并初始化两个平台账号。前端通过依赖安装和构建，后端通过编译及自动测试。端口沿用 5173 和 8000，保留 `/health` 和 `/api/health`。

用两名账号和同一账号的两个浏览器上下文验证登录、刷新恢复、本人会话列表、跨账号撤销拒绝、另一设备撤销后的即时失效、当前会话撤销及退出。验证错误来源和非 JSON 请求被拒绝、错误凭据限流、数据库会话撤销状态与审计一致。前端覆盖加载、空结果、校验、失效后回登录以及提交失败后的输入保留。

## 审查待办

- P3：在下一次表结构变更前引入迁移版本记录与既有表结构校验。当前首批初始化可在同一测试库重复运行。
