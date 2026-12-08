UPDATE tenant_roles AS role
SET role.version = role.version + 1
WHERE role.code = 'tenant_admin'
  AND EXISTS (
      SELECT 1 FROM permission_actions AS action WHERE action.code = 'access.effective.check'
  )
  AND NOT EXISTS (
      SELECT 1 FROM tenant_role_actions AS role_action
      JOIN permission_actions AS action ON action.id = role_action.action_id
      WHERE role_action.tenant_id = role.tenant_id AND role_action.role_id = role.id
        AND action.code = 'access.effective.check'
  );

INSERT IGNORE INTO tenant_role_actions (tenant_id, role_id, action_id)
SELECT role.tenant_id, role.id, action.id
FROM tenant_roles AS role
JOIN permission_actions AS action ON action.code = 'access.effective.check'
WHERE role.code = 'tenant_admin';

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
WHERE role.code = 'tenant_admin'
GROUP BY role.id, role.tenant_id, role.surface, role.version, role.code,
         role.name, role.description, role.status;

INSERT IGNORE INTO role_version_actions (role_version_id, action_id, action_code, high_risk)
SELECT version_row.id, action.id, action.code, action.is_high_risk
FROM role_versions AS version_row
JOIN tenant_role_actions AS role_action
  ON role_action.tenant_id = version_row.tenant_id AND role_action.role_id = version_row.role_id
JOIN permission_actions AS action ON action.id = role_action.action_id
WHERE version_row.role_type = 'tenant' AND version_row.version = (
    SELECT role.version FROM tenant_roles AS role
    WHERE role.tenant_id = version_row.tenant_id AND role.id = version_row.role_id
)
AND version_row.role_id IN (SELECT id FROM tenant_roles WHERE code = 'tenant_admin');

UPDATE tenant_member_grants AS grant_row
JOIN tenant_roles AS role
  ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id
SET grant_row.role_version = role.version
WHERE role.code = 'tenant_admin' AND grant_row.status = 'active';

UPDATE tenant_members AS member
JOIN tenant_member_grants AS grant_row
  ON grant_row.tenant_id = member.tenant_id AND grant_row.member_id = member.id
JOIN tenant_roles AS role
  ON role.tenant_id = grant_row.tenant_id AND role.id = grant_row.role_id
SET member.auth_epoch = member.auth_epoch + 1
WHERE role.code = 'tenant_admin' AND grant_row.status = 'active';

ALTER TABLE platform_account_role_bindings
    ADD INDEX ix_platform_binding_scope_effective (
        account_id, tenant_id, scope_type, scope_organization_id,
        scope_store_id, scope_department_id, status, valid_from, valid_until
    ),
    ADD CONSTRAINT ck_platform_binding_scope_shape CHECK (
        (scope_type = 'tenant' AND scope_organization_id IS NULL
            AND scope_store_id IS NULL AND scope_department_id IS NULL)
        OR (scope_type = 'organization' AND tenant_id IS NOT NULL
            AND scope_organization_id IS NOT NULL AND scope_store_id IS NULL
            AND scope_department_id IS NULL)
        OR (scope_type = 'store' AND tenant_id IS NOT NULL
            AND scope_organization_id IS NOT NULL AND scope_store_id IS NOT NULL
            AND scope_department_id IS NULL)
        OR (scope_type = 'department' AND tenant_id IS NOT NULL
            AND scope_organization_id IS NOT NULL AND scope_store_id IS NOT NULL
            AND scope_department_id IS NOT NULL)
    );