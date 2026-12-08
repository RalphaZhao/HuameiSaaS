CREATE TABLE IF NOT EXISTS permission_actions (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    code VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    scope_kind ENUM('platform', 'tenant') CHARACTER SET ascii NOT NULL,
    description VARCHAR(255),
    is_high_risk BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME(6) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS platform_roles (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    description VARCHAR(255),
    version INT UNSIGNED NOT NULL DEFAULT 1,
    status ENUM('active', 'disabled') CHARACTER SET ascii NOT NULL DEFAULT 'active',
    created_at DATETIME(6) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS platform_role_actions (
    role_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    action_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    PRIMARY KEY (role_id, action_id),
    CONSTRAINT fk_platform_role_actions_role FOREIGN KEY (role_id)
        REFERENCES platform_roles(id),
    CONSTRAINT fk_platform_role_actions_action FOREIGN KEY (action_id)
        REFERENCES permission_actions(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenants (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    normalized_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    name VARCHAR(120) NOT NULL,
    legal_name VARCHAR(200) NOT NULL,
    subject_identifier VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
    normalized_subject_identifier VARCHAR(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
    contact_name VARCHAR(100) NOT NULL,
    contact_phone VARCHAR(50) NOT NULL,
    valid_from DATE NOT NULL,
    valid_until DATE NOT NULL,
    status ENUM('pending', 'trial', 'active', 'restricted', 'disabled', 'exited') NOT NULL DEFAULT 'pending',
    version INT UNSIGNED NOT NULL DEFAULT 1,
    created_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_tenants_normalized_code (normalized_code),
    UNIQUE KEY uq_tenants_subject (normalized_subject_identifier),
    CONSTRAINT fk_tenants_creator FOREIGN KEY (created_by) REFERENCES platform_accounts(id),
    CONSTRAINT ck_tenants_validity CHECK (valid_until >= valid_from)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS platform_account_role_bindings (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    role_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    tenant_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin
        GENERATED ALWAYS AS (IFNULL(tenant_id, '')) STORED,
    status ENUM('active', 'revoked') CHARACTER SET ascii NOT NULL DEFAULT 'active',
    valid_from DATETIME(6) NOT NULL,
    valid_until DATETIME(6),
    created_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    created_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_platform_binding_scope (account_id, role_id, tenant_key),
    INDEX ix_platform_binding_account (account_id, status, valid_from, valid_until),
    INDEX ix_platform_binding_tenant (tenant_id, status),
    CONSTRAINT fk_platform_bindings_account FOREIGN KEY (account_id) REFERENCES platform_accounts(id),
    CONSTRAINT fk_platform_bindings_role FOREIGN KEY (role_id) REFERENCES platform_roles(id),
    CONSTRAINT fk_platform_bindings_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id),
    CONSTRAINT fk_platform_bindings_creator FOREIGN KEY (created_by) REFERENCES platform_accounts(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_organizations (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    normalized_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    name VARCHAR(120) NOT NULL,
    status ENUM('active', 'disabled') CHARACTER SET ascii NOT NULL DEFAULT 'active',
    version INT UNSIGNED NOT NULL DEFAULT 1,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_tenant_organizations_scope (tenant_id, id),
    UNIQUE KEY uq_tenant_organizations_code (tenant_id, normalized_code),
    CONSTRAINT fk_tenant_organizations_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_stores (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    organization_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    normalized_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    name VARCHAR(120) NOT NULL,
    address VARCHAR(255) NOT NULL,
    confirmed_by VARCHAR(100) NOT NULL,
    status ENUM('active', 'disabled') CHARACTER SET ascii NOT NULL DEFAULT 'active',
    version INT UNSIGNED NOT NULL DEFAULT 1,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_tenant_stores_scope (tenant_id, organization_id, id),
    UNIQUE KEY uq_tenant_stores_code (tenant_id, organization_id, normalized_code),
    CONSTRAINT fk_tenant_stores_organization FOREIGN KEY (tenant_id, organization_id)
        REFERENCES tenant_organizations(tenant_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_departments (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    organization_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    store_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    normalized_code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    name VARCHAR(120) NOT NULL,
    scope ENUM('organization', 'store') CHARACTER SET ascii NOT NULL,
    status ENUM('active', 'disabled') CHARACTER SET ascii NOT NULL DEFAULT 'active',
    version INT UNSIGNED NOT NULL DEFAULT 1,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_tenant_departments_code (tenant_id, organization_id, normalized_code),
    UNIQUE KEY uq_tenant_departments_scope (tenant_id, organization_id, id),
    INDEX ix_tenant_departments_store (tenant_id, organization_id, store_id),
    CONSTRAINT fk_tenant_departments_organization FOREIGN KEY (tenant_id, organization_id)
        REFERENCES tenant_organizations(tenant_id, id),
    CONSTRAINT fk_tenant_departments_store FOREIGN KEY (tenant_id, organization_id, store_id)
        REFERENCES tenant_stores(tenant_id, organization_id, id),
    CONSTRAINT ck_tenant_departments_scope CHECK (
        (scope = 'organization' AND store_id IS NULL)
        OR (scope = 'store' AND store_id IS NOT NULL)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_members (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    username VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    display_name VARCHAR(100) NOT NULL,
    contact VARCHAR(100) NOT NULL,
    status ENUM('invited', 'active', 'disabled') CHARACTER SET ascii NOT NULL DEFAULT 'invited',
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_tenant_members_scope (tenant_id, id),
    UNIQUE KEY uq_tenant_members_username (tenant_id, username),
    CONSTRAINT fk_tenant_members_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_roles (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    name VARCHAR(100) NOT NULL,
    description VARCHAR(255),
    version INT UNSIGNED NOT NULL DEFAULT 1,
    status ENUM('active', 'disabled') CHARACTER SET ascii NOT NULL DEFAULT 'active',
    created_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_tenant_roles_scope (tenant_id, id),
    UNIQUE KEY uq_tenant_roles_code (tenant_id, code),
    CONSTRAINT fk_tenant_roles_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_role_actions (
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    role_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    action_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    PRIMARY KEY (tenant_id, role_id, action_id),
    CONSTRAINT fk_tenant_role_actions_role FOREIGN KEY (tenant_id, role_id)
        REFERENCES tenant_roles(tenant_id, id),
    CONSTRAINT fk_tenant_role_actions_action FOREIGN KEY (action_id)
        REFERENCES permission_actions(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_member_grants (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    role_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    scope_organization_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    scope_store_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    scope_department_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    status ENUM('pending', 'active', 'expired', 'revoked') CHARACTER SET ascii NOT NULL DEFAULT 'active',
    valid_from DATETIME(6) NOT NULL,
    valid_until DATETIME(6) NOT NULL,
    granted_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    created_at DATETIME(6) NOT NULL,
    INDEX ix_tenant_member_grants_effective (tenant_id, member_id, status, valid_from, valid_until),
    CONSTRAINT fk_tenant_member_grants_member FOREIGN KEY (tenant_id, member_id)
        REFERENCES tenant_members(tenant_id, id),
    CONSTRAINT fk_tenant_member_grants_role FOREIGN KEY (tenant_id, role_id)
        REFERENCES tenant_roles(tenant_id, id),
    CONSTRAINT fk_tenant_member_grants_organization FOREIGN KEY (tenant_id, scope_organization_id)
        REFERENCES tenant_organizations(tenant_id, id),
    CONSTRAINT fk_tenant_member_grants_store FOREIGN KEY (tenant_id, scope_organization_id, scope_store_id)
        REFERENCES tenant_stores(tenant_id, organization_id, id),
    CONSTRAINT fk_tenant_member_grants_department FOREIGN KEY (tenant_id, scope_organization_id, scope_department_id)
        REFERENCES tenant_departments(tenant_id, organization_id, id),
    CONSTRAINT fk_tenant_member_grants_granter FOREIGN KEY (granted_by) REFERENCES platform_accounts(id),
    CONSTRAINT ck_tenant_member_grants_dates CHECK (valid_until > valid_from)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS tenant_invitations (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    token_hash BINARY(32) UNIQUE,
    status ENUM('pending_delivery', 'pending', 'accepted', 'expired', 'revoked')
        CHARACTER SET ascii NOT NULL DEFAULT 'pending_delivery',
    issued_at DATETIME(6),
    expires_at DATETIME(6) NOT NULL,
    accepted_at DATETIME(6),
    delivery_note VARCHAR(255),
    created_at DATETIME(6) NOT NULL,
    INDEX ix_tenant_invitations_member (tenant_id, member_id, created_at),
    CONSTRAINT fk_tenant_invitations_member FOREIGN KEY (tenant_id, member_id)
        REFERENCES tenant_members(tenant_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS platform_idempotency_records (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    idempotency_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    operation VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    request_digest BINARY(32) NOT NULL,
    status ENUM('processing', 'completed') CHARACTER SET ascii NOT NULL DEFAULT 'processing',
    response_status SMALLINT UNSIGNED,
    response_body JSON,
    created_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6),
    UNIQUE KEY uq_platform_idempotency_owner (account_id, idempotency_key),
    CONSTRAINT fk_platform_idempotency_account FOREIGN KEY (account_id) REFERENCES platform_accounts(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS audit_events (
    id BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT,
    request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    actor_account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    action VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    target_type VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    target_id VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    outcome VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    reason VARCHAR(500),
    before_data JSON,
    after_data JSON,
    happened_at DATETIME(6) NOT NULL,
    INDEX ix_audit_events_tenant_time (tenant_id, happened_at, id),
    INDEX ix_audit_events_actor_time (actor_account_id, happened_at, id),
    INDEX ix_audit_events_request (request_id),
    CONSTRAINT fk_audit_events_actor FOREIGN KEY (actor_account_id) REFERENCES platform_accounts(id),
    CONSTRAINT fk_audit_events_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO permission_actions
    (id, code, name, scope_kind, description, is_high_risk, created_at)
VALUES
    ('10000000-0000-4000-8000-000000000001', 'platform.tenant.onboard', '开通租户', 'platform', '创建租户及完整入驻数据', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000002', 'platform.tenant.read_all', '查看全部租户', 'platform', '查看全部租户而不受逐租户绑定限制', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000003', 'platform.tenant.read', '查看租户', 'platform', '查看获授权租户详情', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000004', 'platform.tenant.update', '修改租户', 'platform', '修改获授权租户资料', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000005', 'platform.tenant.status', '变更租户状态', 'platform', '变更获授权租户状态', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000006', 'tenant.member.read', '查看成员', 'tenant', '查看租户成员及邀请状态', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000007', 'tenant.member.manage', '管理成员', 'tenant', '邀请、修改或停用租户成员', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000008', 'tenant.role.read', '查看角色', 'tenant', '查看租户角色与动作', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000009', 'tenant.role.manage', '管理角色', 'tenant', '维护租户角色与动作', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000010', 'tenant.invitation.issue', '签发邀请', 'tenant', '受控签发成员激活凭据', TRUE, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE
    name = VALUES(name), scope_kind = VALUES(scope_kind), description = VALUES(description),
    is_high_risk = VALUES(is_high_risk);

INSERT INTO platform_roles (id, code, name, description, version, status, created_at)
VALUES
    ('20000000-0000-4000-8000-000000000001', 'platform_admin', '平台管理员', '维护平台账号、角色及全部租户', 1, 'active', UTC_TIMESTAMP(6)),
    ('20000000-0000-4000-8000-000000000002', 'platform_operator', '平台实施人员', '开通并维护获授权租户', 1, 'active', UTC_TIMESTAMP(6)),
    ('20000000-0000-4000-8000-000000000003', 'platform_viewer', '平台只读人员', '查看获授权租户', 1, 'active', UTC_TIMESTAMP(6)),
    ('20000000-0000-4000-8000-000000000004', 'platform_auditor', '平台审计人员', '只读查看租户及审计资料', 1, 'active', UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE
    name = VALUES(name), description = VALUES(description), status = VALUES(status);

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action
WHERE role.code = 'platform_admin'
  AND action.code IN (
      'platform.tenant.onboard', 'platform.tenant.read_all', 'platform.tenant.read',
      'platform.tenant.update', 'platform.tenant.status', 'tenant.member.read',
      'tenant.member.manage', 'tenant.role.read', 'tenant.role.manage',
      'tenant.invitation.issue'
  );

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action
WHERE role.code = 'platform_operator'
  AND action.code IN (
      'platform.tenant.onboard', 'platform.tenant.read', 'platform.tenant.update',
      'platform.tenant.status', 'tenant.member.read', 'tenant.role.read',
      'tenant.invitation.issue'
  );

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action
WHERE role.code = 'platform_viewer'
  AND action.code IN ('platform.tenant.read', 'tenant.member.read', 'tenant.role.read');

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action
WHERE role.code = 'platform_auditor'
  AND action.code IN (
      'platform.tenant.read_all', 'platform.tenant.read', 'tenant.member.read', 'tenant.role.read'
  );