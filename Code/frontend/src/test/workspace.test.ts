import { describe, expect, it } from 'vitest'
import { tenantGroups, type TenantWorkspace } from '../workspace'

function workspace(overrides: Partial<TenantWorkspace['permissions']> = {}): TenantWorkspace {
  return {
    account: { id: 'member-1', username: 'member.one', displayName: '成员' },
    tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
    permissions: {
      actions: [],
      canReadOrganizations: false,
      canManageOrganizations: false,
      canReadStores: false,
      canManageStores: false,
      canReadDepartments: false,
      canManageDepartments: false,
      canReadMembers: false,
      canManageMembers: false,
      ...overrides,
    },
    visibleScopes: [],
  }
}

describe('tenantGroups', () => {
  it('按权限裁剪组织与成员菜单，并始终保留本人会话', () => {
    const groups = tenantGroups(workspace({ canReadStores: true, canReadMembers: false }))
    const paths = groups.flatMap((group) => group.pages.map((page) => page.path))
    expect(paths).toContain('/tenant/stores')
    expect(paths).not.toContain('/tenant/organizations')
    expect(paths).not.toContain('/tenant/members')
    expect(paths).toContain('/tenant/sessions')
  })
})