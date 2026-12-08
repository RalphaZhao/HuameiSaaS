INSERT INTO permission_actions
    (id, code, name, scope_kind, description, is_high_risk, created_at)
VALUES
    ('10000000-0000-4000-8000-000000000201', 'platform.account.read', '查看平台账号', 'platform', '查看平台账号与角色绑定', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000202', 'platform.account.manage', '管理平台账号', 'platform', '创建、修改、停用平台账号及分配角色', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000203', 'access.action.read', '查看动作目录', 'platform', '查看平台或租户动作目录', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000204', 'access.role.read', '查看角色', 'platform', '查看角色、版本与成员', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000205', 'access.role.manage', '管理角色', 'platform', '创建、修改、停用角色及动作', TRUE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000206', 'access.effective.check', '检查有效权限', 'platform', '按主体、范围和目标检查有效权限', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000207', 'tenant.member.grant.read', '查看成员授权', 'tenant', '查看成员多份定时授权', FALSE, UTC_TIMESTAMP(6)),
    ('10000000-0000-4000-8000-000000000208', 'tenant.member.grant.manage', '管理成员授权', 'tenant', '追加、替换、撤销成员授权', TRUE, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE
    name = VALUES(name), scope_kind = VALUES(scope_kind), description = VALUES(description),
    is_high_risk = VALUES(is_high_risk);

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action
WHERE role.code = 'platform_admin'
  AND action.code IN (
      'platform.account.read', 'platform.account.manage', 'access.action.read',
      'access.role.read', 'access.role.manage', 'access.effective.check',
      'tenant.member.grant.read', 'tenant.member.grant.manage'
  );

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action
WHERE role.code = 'platform_operator'
  AND action.code IN (
      'platform.account.read', 'access.action.read', 'access.role.read',
      'access.role.manage', 'access.effective.check', 'tenant.member.grant.read',
      'tenant.member.grant.manage'
  );

INSERT IGNORE INTO platform_role_actions (role_id, action_id)
SELECT role.id, action.id
FROM platform_roles AS role
JOIN permission_actions AS action
WHERE role.code IN ('platform_viewer', 'platform_auditor')
  AND action.code IN ('platform.account.read', 'access.action.read', 'access.role.read', 'access.effective.check');

INSERT IGNORE INTO tenant_role_actions (tenant_id, role_id, action_id)
SELECT role.tenant_id, role.id, action.id
FROM tenant_roles AS role
JOIN permission_actions AS action
WHERE role.code = 'tenant_admin'
  AND action.code IN (
      'access.action.read', 'access.role.read', 'access.role.manage',
      'tenant.member.grant.read', 'tenant.member.grant.manage'
  );

UPDATE platform_account_role_bindings AS binding
JOIN platform_roles AS role ON role.id = binding.role_id
SET binding.role_version = role.version;

UPDATE tenant_member_grants AS grant_row
JOIN tenant_roles AS role ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id
SET grant_row.role_version = role.version;

INSERT IGNORE INTO role_versions
    (id, role_type, role_id, tenant_id, surface, version, code, name, description,
     status, actions_digest, created_by, created_at)
SELECT UUID(), 'platform', role.id, NULL, 'platform', role.version, role.code, role.name,
       role.description, role.status,
       UNHEX(SHA2(COALESCE(GROUP_CONCAT(action.id ORDER BY action.code SEPARATOR ','), ''), 256)),
       NULL, UTC_TIMESTAMP(6)
FROM platform_roles AS role
LEFT JOIN platform_role_actions AS role_action ON role_action.role_id = role.id
LEFT JOIN permission_actions AS action ON action.id = role_action.action_id
GROUP BY role.id, role.version, role.code, role.name, role.description, role.status;

INSERT IGNORE INTO role_version_actions (role_version_id, action_id, action_code, high_risk)
SELECT version_row.id, action.id, action.code, action.is_high_risk
FROM role_versions AS version_row
JOIN platform_role_actions AS role_action ON role_action.role_id = version_row.role_id
JOIN permission_actions AS action ON action.id = role_action.action_id
WHERE version_row.role_type = 'platform';

INSERT IGNORE INTO role_versions
    (id, role_type, role_id, tenant_id, surface, version, code, name, description,
     status, actions_digest, created_by, created_at)
SELECT UUID(), 'tenant', role.id, role.tenant_id, role.surface, role.version, role.code,
       role.name, role.description, role.status,
       UNHEX(SHA2(COALESCE(GROUP_CONCAT(action.id ORDER BY action.code SEPARATOR ','), ''), 256)),
       NULL, UTC_TIMESTAMP(6)
FROM tenant_roles AS role
LEFT JOIN tenant_role_actions AS role_action
  ON role_action.tenant_id = role.tenant_id AND role_action.role_id = role.id
LEFT JOIN permission_actions AS action ON action.id = role_action.action_id
GROUP BY role.id, role.tenant_id, role.surface, role.version, role.code, role.name,
         role.description, role.status;

INSERT IGNORE INTO role_version_actions (role_version_id, action_id, action_code, high_risk)
SELECT version_row.id, action.id, action.code, action.is_high_risk
FROM role_versions AS version_row
JOIN tenant_role_actions AS role_action
  ON role_action.tenant_id = version_row.tenant_id AND role_action.role_id = version_row.role_id
JOIN permission_actions AS action ON action.id = role_action.action_id
WHERE version_row.role_type = 'tenant';