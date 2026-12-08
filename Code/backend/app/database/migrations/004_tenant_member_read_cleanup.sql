DELETE role_action
FROM tenant_role_actions AS role_action
JOIN permission_actions AS permission ON permission.id = role_action.action_id
WHERE permission.code = 'platform.tenant.member.read';

INSERT IGNORE INTO tenant_role_actions (tenant_id, role_id, action_id)
SELECT role.tenant_id, role.id, permission.id
FROM tenant_roles AS role
JOIN permission_actions AS permission ON permission.code = 'tenant.member.read'
WHERE role.code = 'tenant_admin';

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, permission.id
FROM platform_roles AS role
JOIN permission_actions AS permission ON permission.code = 'platform.tenant.member.read'
WHERE role.code IN ('platform_admin', 'platform_operator', 'platform_viewer', 'platform_auditor');