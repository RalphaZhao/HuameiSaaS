CREATE TABLE IF NOT EXISTS platform_accounts (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    username VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    display_name VARCHAR(100) NOT NULL,
    password_hash VARCHAR(255) CHARACTER SET ascii NOT NULL,
    status ENUM('active', 'disabled') NOT NULL DEFAULT 'active',
    created_at DATETIME(6) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS platform_sessions (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    token_hash BINARY(32) NOT NULL UNIQUE,
    user_agent VARCHAR(255),
    created_at DATETIME(6) NOT NULL,
    last_seen_at DATETIME(6) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    revoked_at DATETIME(6),
    CONSTRAINT fk_platform_sessions_account FOREIGN KEY (account_id)
        REFERENCES platform_accounts(id),
    INDEX ix_platform_sessions_activity (account_id, last_seen_at, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS platform_login_limits (
    username_hash BINARY(32) PRIMARY KEY,
    window_started_at DATETIME(6) NOT NULL,
    failure_count SMALLINT UNSIGNED NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS platform_audit_events (
    id BIGINT UNSIGNED PRIMARY KEY AUTO_INCREMENT,
    actor_account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    target_session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    action VARCHAR(32) CHARACTER SET ascii NOT NULL,
    outcome VARCHAR(32) CHARACTER SET ascii NOT NULL,
    reason VARCHAR(200),
    happened_at DATETIME(6) NOT NULL,
    INDEX ix_platform_audit_actor_time (actor_account_id, happened_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
