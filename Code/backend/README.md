# 华美 SaaS 管理后台后端

## 本地最短启动

在仓库根目录执行：

```powershell
Set-Location Code/backend
Copy-Item .env.example .env
# 编辑 .env，至少填写本地 HUAMEI_MYSQL_URL
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m app.cli migrate
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

后端只加载固定路径 `Code/backend/.env`，不会读取启动目录中的其他 `.env` 文件；进程环境变量优先于 `.env`。

运行环境为 Python 3.11 或更高版本。使用 PowerShell 从仓库根目录执行以下命令。

```powershell
Set-Location Code/backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m compileall app tests
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

仅启动应用时，可使用 `requirements.txt` 安装运行时依赖。设置环境变量 `HUAMEI_APP_NAME` 可覆盖 OpenAPI 中的应用名称。

服务启动后，在另一个终端执行以下命令。响应为 HTTP 200；`authenticationReady` 表示 `HUAMEI_MYSQL_URL` 是否已配置，且不会暴露数据库地址或密码。健康检查进程本身独立于数据库，前端开发服务器通过 `/api/health` 转发该请求。

```powershell
curl.exe -i http://127.0.0.1:8000/health
```

## 平台认证与会话

第一批业务使用 MySQL 8.0。先准备独立数据库和数据库账号，再在 `Code/backend/.env` 或部署环境变量中设置 `HUAMEI_MYSQL_URL`，格式为 `mysql://用户:密码@主机:3306/数据库`。连接地址中的特殊字符应按 URL 编码，连接凭据通过环境注入。MySQL 连接启用 TLS，远程主机校验证书和主机名。

在 `Code/backend` 执行迁移、创建平台账号及启动服务。

```powershell
.\.venv\Scripts\python.exe -m app.cli migrate
.\.venv\Scripts\python.exe -m app.cli create-platform-account --username 运维填写ASCII账号 --display-name 平台实施人员
.\.venv\Scripts\python.exe -m app.cli assign-platform-role --username 运维填写ASCII账号 --role platform_operator
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

创建账号时按提示输入 12 至 128 个字符的密码。自动化可使用 `--password-stdin` 从标准输入安全传入密码。`assign-platform-role` 不带 `--tenant-code` 时创建全局平台绑定；带租户编码时仅为该租户授权。实际开通租户后，系统会在同一事务内为创建者追加对应租户的 `platform_operator` 绑定。

认证 Cookie 默认要求 HTTPS。仅在本地 HTTP 测试时设置 `HUAMEI_AUTH_COOKIE_SECURE=0`。写请求的来源由 `HUAMEI_AUTH_ORIGINS` 控制，多个来源使用逗号分隔，默认 `http://127.0.0.1:5173`。

## 版本化迁移

`app.cli migrate` 使用 `app/database/migration.py`：按文件名版本顺序执行 `app/database/migrations/*.sql`，在 `schema_migrations` 中记录 SHA-256 摘要，并通过 MySQL 命名锁避免并发迁移。首次接管已有第一批数据库时，会在执行 001 前后校验既有平台账号、会话、限流和审计表结构；已执行迁移的内容变化会使迁移失败。

## 租户入驻与范围授权

第二批接口使用已登录的平台 Cookie，写请求同时要求可信 `Origin` 和 `application/json`。业务响应统一设置 `Cache-Control: no-store`，并回传 `X-Request-ID`。

```text
GET   /platform/capabilities
GET   /platform/tenants?q=&status=&page=1&pageSize=20
POST  /platform/tenants                    Idempotency-Key: UUID
GET   /platform/tenants/{id}
PATCH /platform/tenants/{id}
POST  /platform/tenants/{id}/status
```

`POST /platform/tenants` 在同一事务内创建租户、初始机构/门店/部门、首位 invited 管理员、`tenant_admin` 角色及动作、管理员范围授权、创建者租户绑定、`pending_delivery` 邀请、业务审计和幂等结果。幂等键按平台账号隔离，请求摘要使用规范化编码、主体标识和账号生成；相同请求重放返回原结果和 HTTP 200，不同摘要返回 409。

列表和详情使用逐租户授权 SQL 过滤。无租户范围的角色只能看到明确绑定的租户；不存在与越权详情统一返回 404。版本冲突返回 `VERSION_CONFLICT`，唯一性冲突返回 `TENANT_CONFLICT`，非法状态转换返回 `INVALID_TRANSITION`。

详情仅在具备 platform.tenant.member.read 时查询并按需返回成员资料，permissions.canReadMembers 明确反映该权限。重要写操作的版本、幂等、唯一性、非法状态及越权失败会在业务事务回滚后通过独立短事务写入业务审计；成功业务与成功审计仍保持同一事务。

邀请初始记录不保存凭据。部署或实施人员通过受控命令签发一次性高熵令牌；数据库只保存 SHA-256 摘要，命令标准输出显示一次明文令牌。

```powershell
.\.venv\Scripts\python.exe -m app.cli issue-tenant-invitation --invitation-id 邀请UUID --note "交付渠道说明"
```

## 租户认证、工作区与组织成员

第三批新增租户独立 Cookie `huamei_tenant_session`，与平台 Cookie 隔离。租户登录、会话空闲 30 分钟、绝对 8 小时、15 分钟 5 次失败限流均独立计算。邀请令牌只保存 SHA-256 摘要，有效期 72 小时。明文令牌使用 `HUAMEI_INVITATION_OUTBOX_KEY` 派生的 Fernet 密钥加密存入 `tenant_invitation_outbox`，业务提交后使用 processing 租约尝试受控投递，避免并发重复发送；失败保持可重试状态，HTTP 永不返回 token。受控人员可使用 `retry-invitation-outbox` 重试，或在受控终端使用 `export-invitation-token` 临时导出。 `/health` 的 `invitationDeliveryReady` 字段显式反映控制渠道与 outbox 密钥配置状态。

```text
POST /tenant/auth/login
GET  /tenant/auth/me
GET  /tenant/auth/sessions
POST /tenant/auth/sessions/{id}/revoke
POST /tenant/auth/logout
POST /tenant/auth/invitations/verify
POST /tenant/auth/invitations/activate
```

租户和平台入口共享工作区、总览、组织、门店、部门和成员服务：

```text
GET  /tenant/workspace
GET  /tenant/overview
GET  /platform/overview
GET  /platform/tenants/{tenantId}/workspace

GET|POST|PATCH /tenant/organizations|stores|departments
POST          /tenant/organizations|stores|departments/{id}/status
GET|POST|PATCH /platform/tenants/{tenantId}/organizations|stores|departments
POST          /platform/tenants/{tenantId}/organizations|stores|departments/{id}/status

GET|POST|PATCH /tenant/members
GET|PATCH      /tenant/members/{id}
POST           /tenant/members/{id}/invitations
POST           /tenant/members/{id}/status
PUT            /tenant/members/{id}/scope
GET|POST|PATCH /platform/tenants/{tenantId}/members
POST           /platform/tenants/{tenantId}/members/{id}/invitations
POST           /platform/tenants/{tenantId}/members/{id}/status
PUT            /platform/tenants/{tenantId}/members/{id}/scope
```

组织与成员写作均执行动作权限和可见范围双重校验、版本冲突校验、父子链校验及成功事务内审计。具备 `tenant.organization.create` 且持有 `scope_type=tenant` 有效授权的租户管理员可创建本租户机构；门店或部门窄范围授权只能查看父对象，不能创建机构、修改父对象或扩大授权。 旧库可由 007 迁移为符合条件的首位管理员补齐租户级范围，也可通过 `assign-tenant-admin-scope --tenant-code --username` 受控补授。成员创建使用租户幂等键，邀请由受控 provider 投递且响应不含令牌。停用成员会立即撤销其租户会话；停用或缩小最后一位 `tenant_admin` 返回 `LAST_ADMIN_PROTECTED`；成员授权不能扩大操作者自身的动作或数据范围。授权 append/replace/revoke/revoke-all 请求必须携带 `Idempotency-Key`；Header 在路由层可缺省，但服务层会返回 `428 IDEMPOTENCY_REQUIRED`。幂等摘要包含租户、成员、操作、适用 grant ID 和正文，同 key 不同资源返回 `409 IDEMPOTENCY_CONFLICT`。
## B5 双安全策略、复核、找回、审计与导出

B5 引入平台级与租户级安全策略，登录限流、Cookie Max-Age 及会话空闲/绝对超时均按当前策略计算。策略修改、本人会话撤销、管理员会话撤销、导出生成和下载要求先通过 `/auth/reauth/challenges` 获取一次性密码复核证明，并在业务写请求携带 `X-Reauth-Proof`。证明只保存 SHA-256 摘要，绑定会话、auth epoch、策略版本、动作、资源及资源版本。需要复核的请求返回 `428 REAUTH_REQUIRED`，并在 `details.reauth` 中提供 actionCode、resourceType、resourceId、resourceVersion、surface、method 和 path，供前端自动发起复核并重试。租户复核必须显式使用 `surface=tenant` 与租户 Cookie。

```text
GET|PUT /platform/security/policy
GET|PUT /platform/tenants/{tenantId}/security/policy
GET|PUT /tenant/security/policy
POST    /auth/reauth/challenges
GET     /auth/reauth/challenges/{id}
POST    /auth/reauth/challenges/{id}/verify
GET     /auth/recovery/capabilities
POST    /auth/recovery/requests
POST    /auth/recovery/complete
GET|POST /platform/accounts/{id}/sessions|revoke|revoke-all
GET|POST /platform/tenants/{tenantId}/members/{memberId}/sessions|revoke|revoke-all
GET|POST /tenant/members/{memberId}/sessions|revoke|revoke-all
GET     /platform/audit-events
GET     /platform/tenants/{tenantId}/audit-events
GET     /tenant/audit-events
POST    /platform/exports/member-directory|audit-events
POST    /tenant/exports/member-directory|audit-events
GET     /platform|tenant/exports
GET     /platform|tenant/exports/{jobId}
POST    /platform|tenant/exports/{jobId}/download|revoke
```

安全策略 GET/PUT 统一返回 `{policy, permissions:{canRead, canEdit}}`。审计列表额外返回 `permissions:{canRead, canExport}`，并接受 `from/to`（兼容 `startAt/endAt`）、roleVersion、policyVersion 等筛选参数。CSV 导出提供当前操作者的任务列表，生成、详情与下载路径保持平台/租户入口一致。

密码找回应答对已知和未知账号保持一致；一次性令牌只在数据库保存摘要，并使用 `HUAMEI_RECOVERY_OUTBOX_KEY` 加密写入 `recovery_outbox` 后在事务提交后尝试受控投递。目录失败不会改变 202，失败记录可审计并通过 `retry-recovery-outbox --request-id` 重试，HTTP 从不返回令牌。完成重置后使用 Argon2id 写入新密码、递增 auth epoch、撤销旧会话及其他未完成找回令牌，并记录业务审计。`/health` 返回非敏感的 `recoveryDeliveryReady`。

CSV 导出任务 15 分钟有效、最多下载一次，生成与下载均要求复核；导出文件存放在私有 `HUAMEI_EXPORT_DIR`，下载前校验 SHA-256，输出 UTF-8、RFC 4180 CRLF，并对公式起始字符做防注入转义。导出与审计查询均按平台/租户范围过滤，越权与不存在统一返回 404。

生产部署设置 `HUAMEI_ENV=production` 后，应用启动会执行 fail-fast：禁止 demo、固定凭据及示例恢复，要求 Secure Cookie、全 HTTPS 来源、非 root 数据库账号、安全私密导出目录、controlled 邀请 outbox 密钥；启用 manual 找回时还要求私密可写找回目录及 `HUAMEI_RECOVERY_OUTBOX_KEY`。也可在部署前执行：

```powershell
python -m app.cli production-check --strict
```

## 测试

集成测试会在目标库创建表、账号、租户及审计记录。请使用专用测试库，将其连接地址通过 `HUAMEI_TEST_MYSQL_URL` 注入后运行：

```powershell
$env:HUAMEI_TEST_MYSQL_URL = "mysql://测试用户:测试密码@127.0.0.1:3306/测试数据库"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

未指定 `HUAMEI_TEST_MYSQL_URL` 时，MySQL 测试会安全跳过，独立单元测试仍会执行。集成用例覆盖 001-015 迁移与重跑、双 Cookie、租户登录限流、邀请摘要与并发重放、过期和撤销、两租户与两机构隔离、组织父子链、effectiveStatus、成员幂等、版本冲突、最后管理员保护、范围扩张防护、平台绑定范围、角色 surface 隔离、授权资源级幂等、成员停用撤会话、双安全策略、复核重放/过期/策略失效、找回防枚举、审计筛选、CSV 导出撤权/过期/一次下载及成功/失败审计。
