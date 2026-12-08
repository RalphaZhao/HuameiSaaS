ALTER TABLE tenant_member_grants
    ADD COLUMN scope_type ENUM('tenant', 'organization', 'store', 'department')
        CHARACTER SET ascii NOT NULL DEFAULT 'organization' AFTER role_id,
    MODIFY COLUMN scope_organization_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL;

UPDATE tenant_member_grants
SET scope_type = CASE
    WHEN scope_department_id IS NOT NULL THEN 'department'
    WHEN scope_store_id IS NOT NULL THEN 'store'
    ELSE 'organization'
END;

ALTER TABLE tenant_member_grants
    ADD INDEX ix_tenant_member_grants_scope_type (tenant_id, member_id, scope_type, status),
    ADD CONSTRAINT ck_tenant_member_grants_scope CHECK (
        (scope_type = 'tenant' AND scope_organization_id IS NULL
            AND scope_store_id IS NULL AND scope_department_id IS NULL)
        OR (scope_type = 'organization' AND scope_organization_id IS NOT NULL
            AND scope_store_id IS NULL AND scope_department_id IS NULL)
        OR (scope_type = 'store' AND scope_organization_id IS NOT NULL
            AND scope_store_id IS NOT NULL AND scope_department_id IS NULL)
        OR (scope_type = 'department' AND scope_organization_id IS NOT NULL
            AND scope_store_id IS NOT NULL AND scope_department_id IS NOT NULL)
    );

ALTER TABLE tenant_invitations
    ADD UNIQUE KEY uq_tenant_invitations_scope (tenant_id, id);

CREATE TABLE IF NOT EXISTS tenant_invitation_outbox (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    invitation_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    provider VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    encrypted_token VARBINARY(1024) NOT NULL,
    status ENUM('pending', 'delivered', 'failed') CHARACTER SET ascii NOT NULL DEFAULT 'pending',
    attempts SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    next_attempt_at DATETIME(6) NOT NULL,
    last_error VARCHAR(255),
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_tenant_invitation_outbox_invitation (invitation_id),
    INDEX ix_tenant_invitation_outbox_due (status, next_attempt_at, id),
    CONSTRAINT fk_tenant_invitation_outbox_invitation FOREIGN KEY (tenant_id, invitation_id)
        REFERENCES tenant_invitations(tenant_id, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO permission_actions
    (id, code, name, scope_kind, description, is_high_risk, created_at)
VALUES
    ('10000000-0000-4000-8000-000000000115', 'tenant.organization.create', '创建机构', 'tenant',
     '在本租户创建机构，要求租户级有效授权', TRUE, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE
    name = VALUES(name), scope_kind = VALUES(scope_kind), description = VALUES(description),
    is_high_risk = VALUES(is_high_risk);

INSERT IGNORE INTO tenant_role_actions (tenant_id, role_id, action_id)
SELECT role.tenant_id, role.id, permission.id
FROM tenant_roles AS role
JOIN permission_actions AS permission ON permission.code = 'tenant.organization.create'
WHERE role.code = 'tenant_admin';

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, permission.id
FROM platform_roles AS role
JOIN permission_actions AS permission ON permission.code = 'tenant.organization.create'
WHERE role.code IN ('platform_admin', 'platform_operator');