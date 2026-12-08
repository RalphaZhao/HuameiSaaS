CREATE TABLE IF NOT EXISTS export_jobs (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    scope_kind ENUM('platform', 'tenant') CHARACTER SET ascii NOT NULL,
    tenant_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    creator_actor_type ENUM('platform', 'tenant') CHARACTER SET ascii NOT NULL,
    creator_account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    creator_member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    kind ENUM('member_directory', 'audit_events') CHARACTER SET ascii NOT NULL,
    status ENUM('pending', 'ready', 'downloaded', 'revoked', 'expired', 'failed')
        CHARACTER SET ascii NOT NULL DEFAULT 'pending',
    storage_name VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin,
    sha256 BINARY(32),
    row_count INT UNSIGNED NOT NULL DEFAULT 0,
    download_count SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    max_downloads SMALLINT UNSIGNED NOT NULL DEFAULT 1,
    expires_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6),
    downloaded_at DATETIME(6),
    revoked_at DATETIME(6),
    last_error VARCHAR(255),
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    INDEX ix_export_jobs_scope (scope_kind, tenant_id, creator_account_id, creator_member_id, created_at),
    INDEX ix_export_jobs_status (status, expires_at, id),
    CONSTRAINT fk_export_jobs_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id),
    CONSTRAINT ck_export_jobs_scope CHECK (
        (scope_kind = 'platform' AND tenant_id IS NULL AND creator_actor_type = 'platform')
        OR (scope_kind = 'tenant' AND tenant_id IS NOT NULL)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;