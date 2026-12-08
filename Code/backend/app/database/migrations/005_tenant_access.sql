ALTER TABLE tenant_members
    ADD COLUMN password_hash VARCHAR(255) CHARACTER SET ascii NULL AFTER contact,
    ADD COLUMN version INT UNSIGNED NOT NULL DEFAULT 1 AFTER status,
    ADD INDEX ix_tenant_members_list (tenant_id, status, created_at, id);

ALTER TABLE tenant_invitations
    ADD COLUMN used_at DATETIME(6) NULL,
    ADD COLUMN revoked_at DATETIME(6) NULL,
    ADD COLUMN delivered_at DATETIME(6) NULL,
    ADD COLUMN delivery_provider VARCHAR(64) CHARACTER SET ascii NULL,
    ADD INDEX ix_tenant_invitations_token (token_hash, status, expires_at);

ALTER TABLE tenant_organizations
    ADD INDEX ix_tenant_organizations_list (tenant_id, status, created_at, id);

ALTER TABLE tenant_stores
    ADD INDEX ix_tenant_stores_list (tenant_id, organization_id, status, created_at, id);

ALTER TABLE tenant_departments
    ADD INDEX ix_tenant_departments_list (tenant_id, organization_id, store_id, status, created_at, id);

CREATE TABLE IF NOT EXISTS tenant_sessions (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    token_hash BINARY(32) NOT NULL UNIQUE,
    user_agent VARCHAR(255),
    created_at DATETIME(6) NOT NULL,
    last_seen_at DATETIME(6) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    revoked_at DATETIME(6),
    INDEX ix_tenant_sessions_activity (tenant_id, member_id, last_seen_at, id),
    CONSTRAINT fk_tenant_sessions_member FOREIGN KEY (tenant_id, member_id)
        REFERENCES tenant_members(tenant_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_login_limits (
    login_key BINARY(32) PRIMARY KEY,
    window_started_at DATETIME(6) NOT NULL,
    failure_count SMALLINT UNSIGNED NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

ALTER TABLE audit_events
    ADD COLUMN actor_type ENUM('platform', 'tenant', 'system') CHARACTER SET ascii NOT NULL DEFAULT 'platform',
    ADD COLUMN actor_member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD INDEX ix_audit_events_member_time (tenant_id, actor_member_id, happened_at, id),
    ADD CONSTRAINT fk_audit_events_member FOREIGN KEY (tenant_id, actor_member_id)
        REFERENCES tenant_members(tenant_id, id);

CREATE TABLE IF NOT EXISTS tenant_idempotency_keys (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    actor_type ENUM('tenant', 'platform') CHARACTER SET ascii NOT NULL,
    actor_member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    actor_account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    actor_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin
        GENERATED ALWAYS AS (IFNULL(actor_member_id, actor_account_id)) STORED,
    idempotency_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    operation VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    request_digest BINARY(32) NOT NULL,
    status ENUM('processing', 'completed') CHARACTER SET ascii NOT NULL DEFAULT 'processing',
    response_status SMALLINT UNSIGNED,
    response_body JSON,
    created_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6),
    UNIQUE KEY uq_tenant_idempotency_owner
        (tenant_id, actor_type, actor_key, idempotency_key),
    CONSTRAINT fk_tenant_idempotency_member FOREIGN KEY (tenant_id, actor_member_id)
        REFERENCES tenant_members(tenant_id, id),
    CONSTRAINT fk_tenant_idempotency_account FOREIGN KEY (actor_account_id)
        REFERENCES platform_accounts(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO permission_actions
    (id, code, name, scope_kind, description, is_high_risk, created_at)
VALUES
    ('10000000-0000-4000-8000-000000000101', 'platform.overview.read', '查看平台总览', 'platform', '查看授权范围内平台总览', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000102', 'tenant.workspace.read', '读取租户工作区', 'tenant', '读取租户工作区与可见范围', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000103', 'tenant.overview.read', '查看租户总览', 'tenant', '查看授权范围内租户统计', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000104', 'tenant.organization.read', '查看机构', 'tenant', '查看授权范围内机构', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000105', 'tenant.organization.manage', '维护机构', 'tenant', '新增、修改、停用和恢复机构', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000106', 'tenant.store.read', '查看门店', 'tenant', '查看授权范围内门店', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000107', 'tenant.store.manage', '维护门店', 'tenant', '新增、修改、停用和恢复门店', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000108', 'tenant.department.read', '查看部门', 'tenant', '查看授权范围内部门', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000109', 'tenant.department.manage', '维护部门', 'tenant', '新增、修改、停用和恢复部门', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000110', 'tenant.member.create', '创建成员', 'tenant', '创建成员并签发邀请', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000111', 'tenant.member.update', '修改成员', 'tenant', '修改成员基础资料', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000112', 'tenant.member.status', '变更成员状态', 'tenant', '停用或恢复成员', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000113', 'tenant.member.scope', '变更成员范围', 'tenant', '替换成员基础授权范围', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000114', 'tenant.member.invitation', '维护成员邀请', 'tenant', '续期、撤销和投递成员邀请', TRUE, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE
    name = VALUES(name), scope_kind = VALUES(scope_kind), description = VALUES(description),
    is_high_risk = VALUES(is_high_risk);

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, permission.id
FROM platform_roles AS role
JOIN permission_actions AS permission
WHERE role.code IN ('platform_admin', 'platform_operator')
  AND permission.code IN (
      'platform.overview.read', 'tenant.workspace.read', 'tenant.overview.read',
      'tenant.organization.read', 'tenant.organization.manage', 'tenant.store.read',
      'tenant.store.manage', 'tenant.department.read', 'tenant.department.manage',
      'tenant.member.create', 'tenant.member.update', 'tenant.member.status',
      'tenant.member.scope', 'tenant.member.invitation'
  );

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, permission.id
FROM platform_roles AS role
JOIN permission_actions AS permission
WHERE role.code IN ('platform_viewer', 'platform_auditor')
  AND permission.code IN (
      'platform.overview.read', 'tenant.workspace.read', 'tenant.overview.read',
      'tenant.organization.read', 'tenant.store.read', 'tenant.department.read'
  );

INSERT IGNORE INTO tenant_role_actions (tenant_id, role_id, action_id)
SELECT role.tenant_id, role.id, permission.id
FROM tenant_roles AS role
JOIN permission_actions AS permission
WHERE role.code = 'tenant_admin'
  AND permission.code IN (
      'tenant.workspace.read', 'tenant.overview.read', 'tenant.organization.read',
      'tenant.organization.manage', 'tenant.store.read', 'tenant.store.manage',
      'tenant.department.read', 'tenant.department.manage', 'tenant.member.create',
      'tenant.member.update', 'tenant.member.status', 'tenant.member.scope',
      'tenant.member.invitation'
  );