ALTER TABLE platform_accounts
    ADD COLUMN contact VARCHAR(100) NOT NULL DEFAULT '' AFTER display_name,
    ADD COLUMN version INT UNSIGNED NOT NULL DEFAULT 1,
    ADD COLUMN auth_epoch BIGINT UNSIGNED NOT NULL DEFAULT 1;

ALTER TABLE platform_sessions
    ADD COLUMN auth_epoch BIGINT UNSIGNED NOT NULL DEFAULT 1;

ALTER TABLE tenant_members
    ADD COLUMN auth_epoch BIGINT UNSIGNED NOT NULL DEFAULT 1,
    ADD COLUMN grant_revision BIGINT UNSIGNED NOT NULL DEFAULT 0;

ALTER TABLE tenant_sessions
    ADD COLUMN auth_epoch BIGINT UNSIGNED NOT NULL DEFAULT 1;

ALTER TABLE platform_account_role_bindings
    ADD COLUMN role_version INT UNSIGNED NOT NULL DEFAULT 1,
    ADD COLUMN scope_type ENUM('tenant', 'organization', 'store', 'department')
        CHARACTER SET ascii NOT NULL DEFAULT 'tenant',
    ADD COLUMN scope_organization_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD COLUMN scope_store_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD COLUMN scope_department_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL;

ALTER TABLE tenant_member_grants
    ADD COLUMN role_version INT UNSIGNED NOT NULL DEFAULT 1,
    ADD COLUMN basis VARCHAR(500),
    ADD COLUMN revoked_reason VARCHAR(500),
    ADD COLUMN revoked_at DATETIME(6),
    ADD COLUMN granted_by_member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin;

ALTER TABLE tenant_roles
    ADD COLUMN surface ENUM('tenant_template', 'tenant_custom')
        CHARACTER SET ascii NOT NULL DEFAULT 'tenant_custom';

UPDATE tenant_roles SET surface = 'tenant_template' WHERE code = 'tenant_admin';

CREATE TABLE IF NOT EXISTS role_versions (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    role_type ENUM('platform', 'tenant') CHARACTER SET ascii NOT NULL,
    role_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    surface ENUM('platform', 'tenant_template', 'tenant_custom') CHARACTER SET ascii NOT NULL,
    version INT UNSIGNED NOT NULL,
    code VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    name VARCHAR(100) NOT NULL,
    description VARCHAR(255),
    status ENUM('active', 'disabled') CHARACTER SET ascii NOT NULL,
    actions_digest BINARY(32) NOT NULL,
    created_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    created_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_role_versions_role_version (role_type, role_id, version),
    INDEX ix_role_versions_surface (surface, status, role_id),
    INDEX ix_role_versions_role (role_type, role_id, version),
    CONSTRAINT fk_role_versions_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS role_version_actions (
    role_version_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    action_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    action_code VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    high_risk BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (role_version_id, action_id),
    INDEX ix_role_version_actions_action (action_id),
    CONSTRAINT fk_role_version_actions_version FOREIGN KEY (role_version_id)
        REFERENCES role_versions(id),
    CONSTRAINT fk_role_version_actions_action FOREIGN KEY (action_id)
        REFERENCES permission_actions(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS access_role_revision_previews (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    token_hash BINARY(32) NOT NULL UNIQUE,
    actor_type ENUM('platform', 'tenant') CHARACTER SET ascii NOT NULL,
    actor_account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    actor_member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    actor_session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    role_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    surface ENUM('platform', 'tenant_template', 'tenant_custom') CHARACTER SET ascii NOT NULL,
    base_version INT UNSIGNED NOT NULL,
    draft_digest BINARY(32) NOT NULL,
    status ENUM('pending', 'used') CHARACTER SET ascii NOT NULL DEFAULT 'pending',
    expires_at DATETIME(6) NOT NULL,
    used_at DATETIME(6),
    created_at DATETIME(6) NOT NULL,
    INDEX ix_role_previews_actor (actor_type, actor_account_id, actor_member_id, status, expires_at),
    INDEX ix_role_previews_role (role_id, base_version, status, expires_at),
    CONSTRAINT fk_role_previews_account FOREIGN KEY (actor_account_id) REFERENCES platform_accounts(id),
    CONSTRAINT fk_role_previews_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;