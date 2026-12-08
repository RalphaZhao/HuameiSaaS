ALTER TABLE platform_sessions
    ADD COLUMN policy_version INT UNSIGNED NOT NULL DEFAULT 1;

ALTER TABLE tenant_sessions
    ADD COLUMN policy_version INT UNSIGNED NOT NULL DEFAULT 1;

ALTER TABLE platform_login_limits
    ADD COLUMN locked_until DATETIME(6);

ALTER TABLE tenant_login_limits
    ADD COLUMN locked_until DATETIME(6);

CREATE TABLE IF NOT EXISTS security_policies (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    scope_kind ENUM('platform', 'tenant') CHARACTER SET ascii NOT NULL,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    scope_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin
        GENERATED ALWAYS AS (IFNULL(tenant_id, '')) STORED,
    idle_timeout_minutes SMALLINT UNSIGNED NOT NULL DEFAULT 30,
    absolute_timeout_minutes SMALLINT UNSIGNED NOT NULL DEFAULT 480,
    abnormal_threshold SMALLINT UNSIGNED NOT NULL DEFAULT 5,
    abnormal_window_minutes SMALLINT UNSIGNED NOT NULL DEFAULT 15,
    lockout_minutes SMALLINT UNSIGNED NOT NULL DEFAULT 15,
    admin_review_mode ENUM('off', 'required') CHARACTER SET ascii NOT NULL DEFAULT 'off',
    reauth_method ENUM('password') CHARACTER SET ascii NOT NULL DEFAULT 'password',
    reauth_ttl_seconds SMALLINT UNSIGNED NOT NULL DEFAULT 300,
    recovery_ttl_seconds SMALLINT UNSIGNED NOT NULL DEFAULT 900,
    reauth_max_attempts SMALLINT UNSIGNED NOT NULL DEFAULT 5,
    recovery_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    version INT UNSIGNED NOT NULL DEFAULT 1,
    updated_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_security_policy_scope (scope_kind, scope_key),
    INDEX ix_security_policy_tenant (tenant_id),
    CONSTRAINT fk_security_policy_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id),
    CONSTRAINT ck_security_policy_scope CHECK (
        (scope_kind = 'platform' AND tenant_id IS NULL)
        OR (scope_kind = 'tenant' AND tenant_id IS NOT NULL)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO security_policies
    (id, scope_kind, tenant_id, idle_timeout_minutes, absolute_timeout_minutes,
     abnormal_threshold, abnormal_window_minutes, lockout_minutes, admin_review_mode,
     reauth_method, reauth_ttl_seconds, recovery_ttl_seconds, reauth_max_attempts,
     recovery_enabled, version, updated_by, updated_at)
VALUES
    ('30000000-0000-4000-8000-000000000001', 'platform', NULL,
     30, 480, 5, 15, 15, 'off', 'password', 300, 900, 5, TRUE, 1, NULL, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE id = id;

INSERT IGNORE INTO security_policies
    (id, scope_kind, tenant_id, idle_timeout_minutes, absolute_timeout_minutes,
     abnormal_threshold, abnormal_window_minutes, lockout_minutes, admin_review_mode,
     reauth_method, reauth_ttl_seconds, recovery_ttl_seconds, reauth_max_attempts,
     recovery_enabled, version, updated_by, updated_at)
SELECT UUID(), 'tenant', tenant.id, 30, 480, 5, 15, 15, 'off',
       'password', 300, 900, 5, TRUE, 1, NULL, UTC_TIMESTAMP(6)
FROM tenants AS tenant;

CREATE TABLE IF NOT EXISTS reauth_challenges (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    actor_type ENUM('platform', 'tenant') CHARACTER SET ascii NOT NULL,
    actor_account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    actor_member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    auth_epoch BIGINT UNSIGNED NOT NULL,
    policy_version INT UNSIGNED NOT NULL,
    action VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    resource_type VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    resource_id VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    resource_version INT UNSIGNED,
    status ENUM('pending', 'verified', 'used', 'expired', 'failed')
        CHARACTER SET ascii NOT NULL DEFAULT 'pending',
    attempts SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    max_attempts SMALLINT UNSIGNED NOT NULL,
    proof_hash BINARY(32),
    expires_at DATETIME(6) NOT NULL,
    proof_expires_at DATETIME(6),
    verified_at DATETIME(6),
    used_at DATETIME(6),
    created_at DATETIME(6) NOT NULL,
    INDEX ix_reauth_actor (actor_type, actor_account_id, actor_member_id, status, expires_at),
    INDEX ix_reauth_session (session_id, status, expires_at),
    INDEX ix_reauth_proof (proof_hash, status, proof_expires_at),
    CONSTRAINT fk_reauth_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS password_recovery_requests (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    scope_kind ENUM('platform', 'tenant') CHARACTER SET ascii NOT NULL,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    username_hash BINARY(32) NOT NULL,
    token_hash BINARY(32) UNIQUE,
    status ENUM('pending', 'completed', 'expired', 'revoked')
        CHARACTER SET ascii NOT NULL DEFAULT 'pending',
    expires_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6),
    revoked_at DATETIME(6),
    created_at DATETIME(6) NOT NULL,
    INDEX ix_recovery_identity (scope_kind, tenant_id, account_id, member_id, status),
    INDEX ix_recovery_token (token_hash, status, expires_at),
    CONSTRAINT fk_recovery_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

ALTER TABLE audit_events
    ADD COLUMN snapshot_status ENUM('complete', 'partial', 'missing')
        CHARACTER SET ascii NOT NULL DEFAULT 'missing',
    ADD COLUMN role_versions JSON,
    ADD COLUMN authorization_snapshot JSON,
    ADD COLUMN policy_version INT UNSIGNED,
    ADD INDEX ix_audit_events_action_time (action, happened_at, id),
    ADD INDEX ix_audit_events_outcome_time (outcome, happened_at, id),
    ADD INDEX ix_audit_events_policy (policy_version, happened_at, id);

INSERT INTO permission_actions
    (id, code, name, scope_kind, description, is_high_risk, created_at)
VALUES
    ('10000000-0000-4000-8000-000000000301', 'platform.security.policy.read', '查看平台安全策略', 'platform', '查看平台登录与复核安全策略', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000302', 'platform.security.policy.manage', '管理平台安全策略', 'platform', '修改平台登录与复核安全策略', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000303', 'tenant.security.policy.read', '查看租户安全策略', 'tenant', '查看租户登录与复核安全策略', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000304', 'tenant.security.policy.manage', '管理租户安全策略', 'tenant', '修改租户登录与复核安全策略', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000305', 'platform.session.manage', '管理平台账号会话', 'platform', '查询和撤销平台账号会话', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000306', 'tenant.session.manage', '管理租户成员会话', 'tenant', '查询和撤销租户成员会话', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000307', 'platform.audit.read', '查看平台审计', 'platform', '查询平台及授权租户审计事件', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000308', 'tenant.audit.read', '查看租户审计', 'tenant', '查询本租户审计事件', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000309', 'platform.audit.export', '导出平台审计', 'platform', '生成和下载平台审计导出', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000310', 'tenant.audit.export', '导出租户审计', 'tenant', '生成和下载租户审计导出', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000311', 'platform.recovery.manage', '管理平台找回', 'platform', '查看和完成平台账号找回请求', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000312', 'tenant.recovery.manage', '管理租户找回', 'tenant', '查看和完成租户成员找回请求', TRUE, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE
    name = VALUES(name), scope_kind = VALUES(scope_kind), description = VALUES(description),
    is_high_risk = VALUES(is_high_risk);

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action ON action.code IN (
    'platform.security.policy.read', 'platform.security.policy.manage',
    'platform.session.manage', 'platform.audit.read', 'platform.audit.export',
    'platform.recovery.manage', 'tenant.security.policy.read',
    'tenant.security.policy.manage', 'tenant.session.manage',
    'tenant.audit.read', 'tenant.audit.export', 'tenant.recovery.manage'
)
WHERE role.code = 'platform_admin';

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action ON action.code IN (
    'platform.security.policy.read', 'platform.session.manage',
    'platform.audit.read', 'tenant.security.policy.read',
    'tenant.audit.read'
)
WHERE role.code = 'platform_operator';

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action ON action.code IN (
    'platform.security.policy.read', 'platform.audit.read',
    'tenant.security.policy.read', 'tenant.audit.read'
)
WHERE role.code IN ('platform_viewer', 'platform_auditor');

INSERT IGNORE INTO tenant_role_actions (tenant_id, role_id, action_id)
SELECT role.tenant_id, role.id, action.id
FROM tenant_roles AS role
JOIN permission_actions AS action ON action.code IN (
    'tenant.security.policy.read', 'tenant.security.policy.manage',
    'tenant.session.manage', 'tenant.audit.read', 'tenant.audit.export',
    'tenant.recovery.manage'
)
WHERE role.code = 'tenant_admin';