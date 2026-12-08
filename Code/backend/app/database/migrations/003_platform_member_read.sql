INSERT INTO permission_actions
    (id, code, name, scope_kind, description, is_high_risk, created_at)
VALUES
    ('10000000-0000-4000-8000-000000000011', 'platform.tenant.member.read', '读取租户成员', 'platform',
     '查看获授权租户的成员、邀请状态和联系方式', FALSE, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE
    name = VALUES(name), scope_kind = VALUES(scope_kind), description = VALUES(description),
    is_high_risk = VALUES(is_high_risk);

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, permission.id
FROM platform_roles AS role
JOIN permission_actions AS permission ON permission.code = 'platform.tenant.member.read'
WHERE role.code IN ('platform_admin', 'platform_operator', 'platform_viewer', 'platform_auditor');

INSERT IGNORE INTO tenant_role_actions (tenant_id, role_id, action_id)
SELECT role.tenant_id, role.id, permission.id
FROM tenant_roles AS role
JOIN permission_actions AS permission ON permission.code = 'platform.tenant.member.read'
WHERE role.code = 'tenant_admin';