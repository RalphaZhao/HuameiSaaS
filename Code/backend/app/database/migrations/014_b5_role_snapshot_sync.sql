SET SESSION group_concat_max_len = 1000000;

UPDATE platform_roles AS role
SET version = version + 1
WHERE EXISTS (
    SELECT 1
    FROM role_versions AS current_version
    WHERE current_version.role_type = 'platform'
      AND current_version.role_id = role.id
      AND current_version.version = role.version
)
AND NOT EXISTS (
    SELECT 1
    FROM role_versions AS current_version
    JOIN role_version_actions AS current_action
      ON current_action.role_version_id = current_version.id
    WHERE current_version.role_type = 'platform'
      AND current_version.role_id = role.id
      AND current_version.version = role.version
      AND current_action.action_code IN (
          'platform.security.policy.read', 'platform.security.policy.manage',
          'platform.session.manage', 'platform.audit.read', 'platform.audit.export',
          'platform.recovery.manage', 'tenant.security.policy.read',
          'tenant.security.policy.manage', 'tenant.session.manage',
          'tenant.audit.read', 'tenant.audit.export', 'tenant.recovery.manage'
      )
)
AND EXISTS (
    SELECT 1
    FROM platform_role_actions AS role_action
    JOIN permission_actions AS permission ON permission.id = role_action.action_id
    WHERE role_action.role_id = role.id
      AND permission.code IN (
          'platform.security.policy.read', 'platform.security.policy.manage',
          'platform.session.manage', 'platform.audit.read', 'platform.audit.export',
          'platform.recovery.manage', 'tenant.security.policy.read',
          'tenant.security.policy.manage', 'tenant.session.manage',
          'tenant.audit.read', 'tenant.audit.export', 'tenant.recovery.manage'
      )
);

UPDATE tenant_roles AS role
SET version = version + 1
WHERE EXISTS (
    SELECT 1
    FROM role_versions AS current_version
    WHERE current_version.role_type = 'tenant'
      AND current_version.role_id = role.id
      AND current_version.version = role.version
)
AND NOT EXISTS (
    SELECT 1
    FROM role_versions AS current_version
    JOIN role_version_actions AS current_action
      ON current_action.role_version_id = current_version.id
    WHERE current_version.role_type = 'tenant'
      AND current_version.role_id = role.id
      AND current_version.version = role.version
      AND current_action.action_code IN (
          'tenant.security.policy.read', 'tenant.security.policy.manage',
          'tenant.session.manage', 'tenant.audit.read', 'tenant.audit.export',
          'tenant.recovery.manage'
      )
)
AND EXISTS (
    SELECT 1
    FROM tenant_role_actions AS role_action
    JOIN permission_actions AS permission ON permission.id = role_action.action_id
    WHERE role_action.tenant_id = role.tenant_id
      AND role_action.role_id = role.id
      AND permission.code IN (
          'tenant.security.policy.read', 'tenant.security.policy.manage',
          'tenant.session.manage', 'tenant.audit.read', 'tenant.audit.export',
          'tenant.recovery.manage'
      )
);

INSERT IGNORE INTO role_versions
    (id, role_type, role_id, tenant_id, surface, version, code, name, description,
     status, actions_digest, created_by, created_at)
SELECT UUID(), 'platform', role.id, NULL, 'platform', role.version, role.code,
       role.name, role.description, role.status,
       UNHEX(SHA2(COALESCE(GROUP_CONCAT(permission.id ORDER BY permission.code SEPARATOR ','), ''), 256)),
       NULL, UTC_TIMESTAMP(6)
FROM platform_roles AS role
LEFT JOIN platform_role_actions AS role_action ON role_action.role_id = role.id
LEFT JOIN permission_actions AS permission ON permission.id = role_action.action_id
WHERE NOT EXISTS (
    SELECT 1
    FROM role_versions AS current_version
    WHERE current_version.role_type = 'platform'
      AND current_version.role_id = role.id
      AND current_version.version = role.version
)
GROUP BY role.id, role.version, role.code, role.name, role.description, role.status;

INSERT IGNORE INTO role_version_actions (role_version_id, action_id, action_code, high_risk)
SELECT version_row.id, permission.id, permission.code, permission.is_high_risk
FROM role_versions AS version_row
JOIN platform_roles AS role
  ON role.id = version_row.role_id AND role.version = version_row.version
JOIN platform_role_actions AS role_action ON role_action.role_id = role.id
JOIN permission_actions AS permission ON permission.id = role_action.action_id
WHERE version_row.role_type = 'platform';

INSERT IGNORE INTO role_versions
    (id, role_type, role_id, tenant_id, surface, version, code, name, description,
     status, actions_digest, created_by, created_at)
SELECT UUID(), 'tenant', role.id, role.tenant_id, role.surface, role.version, role.code,
       role.name, role.description, role.status,
       UNHEX(SHA2(COALESCE(GROUP_CONCAT(permission.id ORDER BY permission.code SEPARATOR ','), ''), 256)),
       NULL, UTC_TIMESTAMP(6)
FROM tenant_roles AS role
LEFT JOIN tenant_role_actions AS role_action
  ON role_action.tenant_id = role.tenant_id AND role_action.role_id = role.id
LEFT JOIN permission_actions AS permission ON permission.id = role_action.action_id
WHERE NOT EXISTS (
    SELECT 1
    FROM role_versions AS current_version
    WHERE current_version.role_type = 'tenant'
      AND current_version.role_id = role.id
      AND current_version.version = role.version
)
GROUP BY role.id, role.tenant_id, role.surface, role.version, role.code, role.name,
         role.description, role.status;

INSERT IGNORE INTO role_version_actions (role_version_id, action_id, action_code, high_risk)
SELECT version_row.id, permission.id, permission.code, permission.is_high_risk
FROM role_versions AS version_row
JOIN tenant_roles AS role
  ON role.id = version_row.role_id AND role.version = version_row.version
JOIN tenant_role_actions AS role_action
  ON role_action.tenant_id = role.tenant_id AND role_action.role_id = role.id
JOIN permission_actions AS permission ON permission.id = role_action.action_id
WHERE version_row.role_type = 'tenant';

UPDATE platform_account_role_bindings AS binding
JOIN platform_roles AS role ON role.id = binding.role_id
SET binding.role_version = role.version
WHERE binding.role_version <> role.version;

UPDATE tenant_member_grants AS member_grant
JOIN tenant_roles AS role
  ON role.tenant_id = member_grant.tenant_id AND role.id = member_grant.role_id
SET member_grant.role_version = role.version
WHERE member_grant.role_version <> role.version;

UPDATE platform_accounts AS account
SET auth_epoch = auth_epoch + 1
WHERE EXISTS (
    SELECT 1
    FROM platform_account_role_bindings AS binding
    JOIN platform_roles AS role ON role.id = binding.role_id
    JOIN platform_role_actions AS role_action ON role_action.role_id = role.id
    JOIN permission_actions AS permission ON permission.id = role_action.action_id
    WHERE binding.account_id = account.id
      AND permission.code IN (
          'platform.security.policy.read', 'platform.security.policy.manage',
          'platform.session.manage', 'platform.audit.read', 'platform.audit.export',
          'platform.recovery.manage', 'tenant.security.policy.read',
          'tenant.security.policy.manage', 'tenant.session.manage',
          'tenant.audit.read', 'tenant.audit.export', 'tenant.recovery.manage'
      )
);

UPDATE tenant_members AS member
SET auth_epoch = auth_epoch + 1
WHERE EXISTS (
    SELECT 1
    FROM tenant_member_grants AS member_grant
    JOIN tenant_roles AS role
      ON role.tenant_id = member_grant.tenant_id AND role.id = member_grant.role_id
    WHERE member_grant.tenant_id = member.tenant_id
      AND member_grant.member_id = member.id
      AND member_grant.status = 'active'
      AND role.code = 'tenant_admin'
);
