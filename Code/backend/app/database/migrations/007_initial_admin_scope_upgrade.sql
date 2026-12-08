SET @add_initial_admin = IF(
    EXISTS(
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_members'
          AND COLUMN_NAME = 'is_initial_admin'
    ),
    'SELECT 1',
    'ALTER TABLE tenant_members ADD COLUMN is_initial_admin BOOLEAN NOT NULL DEFAULT FALSE AFTER version'
);
PREPARE add_initial_admin_stmt FROM @add_initial_admin;
EXECUTE add_initial_admin_stmt;
DEALLOCATE PREPARE add_initial_admin_stmt;

SET @add_initial_admin_index = IF(
    EXISTS(
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_members'
          AND INDEX_NAME = 'ix_tenant_members_initial_admin'
    ),
    'SELECT 1',
    'ALTER TABLE tenant_members ADD INDEX ix_tenant_members_initial_admin (tenant_id, is_initial_admin, status)'
);
PREPARE add_initial_admin_index_stmt FROM @add_initial_admin_index;
EXECUTE add_initial_admin_index_stmt;
DEALLOCATE PREPARE add_initial_admin_index_stmt;

ALTER TABLE tenant_invitation_outbox
    MODIFY COLUMN status ENUM('pending', 'processing', 'delivered', 'failed')
        CHARACTER SET ascii NOT NULL DEFAULT 'pending';

SET @add_outbox_lease = IF(
    EXISTS(
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox'
          AND COLUMN_NAME = 'lease_until'
    ),
    'SELECT 1',
    'ALTER TABLE tenant_invitation_outbox ADD COLUMN lease_until DATETIME(6) NULL AFTER next_attempt_at'
);
PREPARE add_outbox_lease_stmt FROM @add_outbox_lease;
EXECUTE add_outbox_lease_stmt;
DEALLOCATE PREPARE add_outbox_lease_stmt;

SET @add_outbox_lease_token = IF(
    EXISTS(
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox'
          AND COLUMN_NAME = 'lease_token'
    ),
    'SELECT 1',
    'ALTER TABLE tenant_invitation_outbox ADD COLUMN lease_token CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL AFTER lease_until'
);
PREPARE add_outbox_lease_token_stmt FROM @add_outbox_lease_token;
EXECUTE add_outbox_lease_token_stmt;
DEALLOCATE PREPARE add_outbox_lease_token_stmt;

UPDATE tenant_members AS member
JOIN (
    SELECT ranked.member_id
    FROM (
        SELECT grant_row.member_id,
               ROW_NUMBER() OVER (
                   PARTITION BY grant_row.tenant_id ORDER BY member_row.created_at, member_row.id
               ) AS position
        FROM tenant_member_grants AS grant_row
        JOIN tenant_members AS member_row
          ON member_row.tenant_id = grant_row.tenant_id AND member_row.id = grant_row.member_id
        JOIN tenant_roles AS role
          ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id
        WHERE role.code = 'tenant_admin' AND role.status = 'active'
          AND grant_row.status = 'active'
          AND grant_row.valid_from <= UTC_TIMESTAMP(6)
          AND grant_row.valid_until > UTC_TIMESTAMP(6)
          AND member_row.status IN ('invited', 'active')
    ) AS ranked
    WHERE ranked.position = 1
) AS first_admin ON first_admin.member_id = member.id
SET member.is_initial_admin = TRUE
WHERE member.is_initial_admin = FALSE;

INSERT INTO tenant_member_grants
    (id, tenant_id, member_id, role_id, scope_type, scope_organization_id,
     scope_store_id, scope_department_id, status, valid_from, valid_until,
     granted_by, created_at)
SELECT UUID(), member.tenant_id, member.id, role.id, 'tenant', NULL, NULL, NULL,
       'active', MIN(grant_row.valid_from), MAX(grant_row.valid_until),
       MAX(grant_row.granted_by), UTC_TIMESTAMP(6)
FROM tenant_members AS member
JOIN tenant_member_grants AS grant_row
  ON grant_row.tenant_id = member.tenant_id AND grant_row.member_id = member.id
JOIN tenant_roles AS role
  ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id
WHERE member.is_initial_admin = TRUE
  AND member.status IN ('invited', 'active')
  AND role.code = 'tenant_admin' AND role.status = 'active'
  AND grant_row.status = 'active'
  AND grant_row.valid_from <= UTC_TIMESTAMP(6)
  AND grant_row.valid_until > UTC_TIMESTAMP(6)
  AND NOT EXISTS (
      SELECT 1 FROM tenant_member_grants AS tenant_scope_grant
      WHERE tenant_scope_grant.tenant_id = member.tenant_id
        AND tenant_scope_grant.member_id = member.id
        AND tenant_scope_grant.role_id = role.id
        AND tenant_scope_grant.scope_type = 'tenant'
        AND tenant_scope_grant.status = 'active'
        AND tenant_scope_grant.valid_until > UTC_TIMESTAMP(6)
  )
GROUP BY member.tenant_id, member.id, role.id;