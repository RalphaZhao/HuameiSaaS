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

UPDATE tenant_invitation_outbox
SET status = 'pending', lease_until = NULL
WHERE status = 'processing' AND lease_token IS NULL;

SET @add_outbox_lease_index = IF(
    EXISTS(
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox'
          AND INDEX_NAME = 'ix_tenant_invitation_outbox_lease'
    ),
    'SELECT 1',
    'ALTER TABLE tenant_invitation_outbox ADD INDEX ix_tenant_invitation_outbox_lease (status, lease_until, lease_token)'
);
PREPARE add_outbox_lease_index_stmt FROM @add_outbox_lease_index;
EXECUTE add_outbox_lease_index_stmt;
DEALLOCATE PREPARE add_outbox_lease_index_stmt;

SET @add_outbox_lease_check = IF(
    EXISTS(
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = 'tenant_invitation_outbox'
          AND CONSTRAINT_NAME = 'ck_tenant_invitation_outbox_lease_token'
    ),
    'SELECT 1',
    'ALTER TABLE tenant_invitation_outbox ADD CONSTRAINT ck_tenant_invitation_outbox_lease_token CHECK (status <> ''processing'' OR lease_token IS NOT NULL)'
);
PREPARE add_outbox_lease_check_stmt FROM @add_outbox_lease_check;
EXECUTE add_outbox_lease_check_stmt;
DEALLOCATE PREPARE add_outbox_lease_check_stmt;