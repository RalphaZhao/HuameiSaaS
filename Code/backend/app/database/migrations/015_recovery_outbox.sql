CREATE TABLE IF NOT EXISTS recovery_outbox (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    recovery_request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    provider VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    encrypted_token BLOB NOT NULL,
    status ENUM('pending', 'processing', 'delivered', 'failed')
        CHARACTER SET ascii NOT NULL DEFAULT 'pending',
    attempts SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    next_attempt_at DATETIME(6) NOT NULL,
    lease_until DATETIME(6),
    lease_token CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    last_error VARCHAR(255),
    delivered_at DATETIME(6),
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    UNIQUE KEY uq_recovery_outbox_request (recovery_request_id),
    INDEX ix_recovery_outbox_retry (status, next_attempt_at, id),
    CONSTRAINT fk_recovery_outbox_request FOREIGN KEY (recovery_request_id)
        REFERENCES password_recovery_requests(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

ALTER TABLE password_recovery_requests
    ADD COLUMN delivery_status ENUM('pending', 'delivered', 'failed')
        CHARACTER SET ascii NOT NULL DEFAULT 'pending',
    ADD COLUMN delivered_at DATETIME(6);
