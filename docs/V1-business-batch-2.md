# 一期 V1 第二批业务规划

独立测试环境验收。邀请和找回采用受控交付，正式部署暂缓。

第二批交付平台按租户授权、入驻开通、初始机构、门店和部门、首位管理员待激活记录与邀请。平台从「入驻租户」进入列表，组织和成员均位于租户详情页签。开通完成后进入该租户的「租户成员」页签。

## API 契约

浏览器同源路径增加 `/api` 前缀。平台会话及写入的 JSON 与 Origin 校验沿用第一批。

| 路径 | 契约 |
| --- | --- |
| `GET /platform/capabilities` | 返回 `{canOnboardTenants}` |
| `GET /platform/tenants` | 按名称、编码或主体搜索，按状态筛选。参数 `q`、`status`、`page`、`pageSize`，返回 `{items,total,page,pageSize}` |
| `POST /platform/tenants` | 使用 UUID 格式的 `Idempotency-Key`，原子创建租户、初始组织、首位管理员与邀请，返回 `{tenantId,memberId,invitationId}`。首次 201，重放 200 |
| `GET /platform/tenants/{id}` | 返回 `{tenant,organizations,stores,departments,members,permissions}`。权限对象包含 `canUpdate`、`canChangeStatus` |
| `PATCH /platform/tenants/{id}` | 携带版本，修改主体、联系人和有效期，返回 `{tenant}` |
| `POST /platform/tenants/{id}/status` | 携带版本、目标状态及原因，返回 `{tenant}` |

开通请求由 `tenant`、`organization`、`store`、`department`、`administrator` 五个对象组成。租户信息包含编码、名称、主体名称及唯一标识、联系人、手机号及有效期，日期使用 `YYYY-MM-DD`。机构、门店、部门包含各自编码与名称。门店记录地址及确认人。部门作用域为 `organization` 或 `store`。管理员包含账号、显示名称和联系方式。成员只返回邀请状态和有效期限。

开通及各租户的读取、编辑、状态变更均由服务端显式授权。创建者取得新租户范围，范围之外的详情统一返回 404。版本或唯一性冲突返回 409。新租户为 `pending`，可转试用、正常或停用；试用、正常、受限可相互转换及转停用；停用可恢复正常或退出；退出为终态。暂行测试规则仅允许试用和正常租户访问，有效期保留并校验先后顺序。

## MySQL 与验收

版本跟踪、内容校验和互斥锁覆盖迁移。接管已有首批库前校验既有表。租户主体和规范化编码唯一。组织链使用复合外键确保租户、机构、门店归属一致。开通幂等键按操作人隔离，记录请求摘要与结果。入驻数据、授权、邀请和业务审计同事务提交。邀请高熵凭据仅由受控命令签发，数据库存摘要，HTTP 返回邀请元数据。

在独立 MySQL 验证新库和已验收首批库、迁移重跑、两账号两租户隔离、重复开通、并发冲突、版本冲突和状态转换。浏览器验收三步表单、列表搜索、详情三页签、创建后跳转及审计持久化。
