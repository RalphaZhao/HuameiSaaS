import { afterEach, describe, expect, it, vi } from 'vitest'
import { canCreateOrganization, clearScopeNameCache, tenantGroups, workspaceApi, type TenantWorkspace } from '../workspace'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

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
    scopeOptions: [],
  }
}

function workspacePayload(permissions: TenantWorkspace['permissions']) {
  return {
    account: { id: 'member-1', username: 'member.one', displayName: '成员' },
    tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
    permissions,
    visibleScopes: [{
      scopeType: 'organization',
      organizationId: '10000000-0000-4000-8000-000000000001',
      storeId: '10000000-0000-4000-8000-000000000002',
      departmentId: '10000000-0000-4000-8000-000000000003',
    }],
  }
}

function tenantScopePayload(permissions: TenantWorkspace['permissions']) {
  return {
    account: { id: 'member-1', username: 'admin.one', displayName: '租户管理员' },
    tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
    permissions,
    visibleScopes: [{ scopeType: 'tenant', organizationId: null, storeId: null, departmentId: null }],
  }
}

function scopeCatalogFetchMock(permissions: TenantWorkspace['permissions']) {
  return vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
    async (input) => {
      const url = String(input)
      if (url === '/api/tenant/workspace') return response(200, tenantScopePayload(permissions))
      if (url.startsWith('/api/tenant/organizations?')) return response(200, {
        items: [{ id: 'organization-1', tenantId: 'tenant-1', code: 'ORG-001', name: '华东机构', status: 'active', effectiveStatus: 'active', version: 1 }],
        total: 1, page: 1, pageSize: 100,
      })
      if (url.startsWith('/api/tenant/stores?')) return response(200, {
        items: [{ id: 'store-1', tenantId: 'tenant-1', organizationId: 'organization-1', code: 'STORE-001', name: '上海门店', address: '测试路', confirmedBy: '确认人', status: 'active', effectiveStatus: 'active', version: 1 }],
        total: 1, page: 1, pageSize: 100,
      })
      if (url.startsWith('/api/tenant/departments?')) return response(200, {
        items: [{ id: 'department-1', tenantId: 'tenant-1', organizationId: 'organization-1', storeId: 'store-1', code: 'DEPT-001', name: '销售部', scope: 'store', status: 'active', effectiveStatus: 'active', version: 1 }],
        total: 1, page: 1, pageSize: 100,
      })
      throw new Error('未预期的请求：' + url)
    },
  )
}
afterEach(() => {
  clearScopeNameCache()
  vi.unstubAllGlobals()
})

describe('tenantGroups', () => {
  it('tenant scope 保持 null 组织且加载完整可选范围，不拼 null::', async () => {
    const permissions = workspace({
      canReadOrganizations: true, canReadStores: true, canReadDepartments: true,
    }).permissions
    const fetchMock = scopeCatalogFetchMock(permissions)
    vi.stubGlobal('fetch', fetchMock)

    const result = await workspaceApi.get()
    expect(result.visibleScopes[0]).toMatchObject({
      id: 'tenant', scopeType: 'tenant', organizationId: null, organizationName: '全租户',
    })
    expect(result.visibleScopes[0].id).not.toContain('null')
    expect(result.scopeOptions.map((option) => option.id)).toEqual([
      'organization:organization-1:-:-',
      'store:organization-1:store-1:-',
      'department:organization-1:store-1:department-1',
    ])
    expect(result.scopeOptions.map((option) => option.organizationName)).toEqual(['华东机构', '华东机构', '华东机构'])
  })

  it('tenant scope 无 read 权限时降级为空选项且不显示伪造机构', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, tenantScopePayload(workspace().permissions)))
    vi.stubGlobal('fetch', fetchMock)

    const result = await workspaceApi.get()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(result.visibleScopes[0].scopeType).toBe('tenant')
    expect(result.visibleScopes[0].organizationId).toBeNull()
    expect(result.scopeOptions).toEqual([])
  })
  it('按 read 权限裁剪组织与成员菜单，并始终保留本人会话', () => {
    const groups = tenantGroups(workspace({ canReadStores: true, canReadMembers: false }))
    const paths = groups.flatMap((group) => group.pages.map((page) => page.path))
    expect(paths).toContain('/tenant/stores')
    expect(paths).not.toContain('/tenant/organizations')
    expect(paths).not.toContain('/tenant/members')
    expect(paths).toContain('/tenant/sessions')
  })



  it('有效权限菜单同时要求成员读取和 access.effective.check', () => {
    const withoutAction = tenantGroups(workspace({ canReadMembers: true }))
      .flatMap((group) => group.pages.map((page) => page.path))
    const withAction = tenantGroups(workspace({
      canReadMembers: true,
      actions: ['access.effective.check'],
    })).flatMap((group) => group.pages.map((page) => page.path))
    expect(withoutAction).not.toContain('/tenant/effective-permissions')
    expect(withAction).toContain('/tenant/effective-permissions')
  })
  it('只有 create 动作加 tenant scope 才允许新增机构', () => {
    const permissions = workspace({
      actions: ['tenant.organization.create'],
      canManageOrganizations: true,
    }).permissions
    const tenantScope = {
      id: 'tenant', scopeType: 'tenant' as const, organizationId: null, organizationName: '全租户', storeId: null, storeName: null,
      departmentId: null, departmentName: null,
    }
    const organizationScope = {
      id: 'org', scopeType: 'organization' as const, organizationId: 'org-1', organizationName: '机构 1', storeId: null, storeName: null,
      departmentId: null, departmentName: null,
    }
    const storeScope = {
      id: 'store', scopeType: 'store' as const, organizationId: 'org-1', organizationName: '机构 1', storeId: 'store-1', storeName: '门店 1',
      departmentId: null, departmentName: null,
    }
    const departmentScope = {
      id: 'department', scopeType: 'department' as const, organizationId: 'org-1', organizationName: '机构 1', storeId: 'store-1', storeName: '门店 1',
      departmentId: 'department-1', departmentName: '部门 1',
    }
    expect(canCreateOrganization(permissions, [tenantScope])).toBe(true)
    expect(canCreateOrganization(permissions, [organizationScope])).toBe(false)
    expect(canCreateOrganization(permissions, [storeScope])).toBe(false)
    expect(canCreateOrganization(permissions, [departmentScope])).toBe(false)
    expect(canCreateOrganization({ ...permissions, actions: [] }, [tenantScope])).toBe(false)
  })
  it('manage-only 不显示对应页面', () => {
    const groups = tenantGroups(workspace({
      canManageOrganizations: true,
      canManageStores: true,
      canManageDepartments: true,
      canManageMembers: true,
    }))
    const paths = groups.flatMap((group) => group.pages.map((page) => page.path))
    expect(paths).not.toContain('/tenant/organizations')
    expect(paths).not.toContain('/tenant/stores')
    expect(paths).not.toContain('/tenant/departments')
    expect(paths).not.toContain('/tenant/members')
    expect(paths).toEqual(['/tenant/overview', '/tenant/sessions'])
  })
})

describe('workspace scope names', () => {
  it('按组织接口解析并缓存真实范围名称', async () => {
    const permissions = workspace({
      canReadOrganizations: true, canReadStores: true, canReadDepartments: true,
    }).permissions
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/tenant/workspace') return response(200, workspacePayload(permissions))
        if (url.startsWith('/api/tenant/organizations?')) return response(200, {
          items: [{ id: '10000000-0000-4000-8000-000000000001', tenantId: 'tenant-1', code: 'ORG-001', name: '华东机构', status: 'active', effectiveStatus: 'active', version: 1 }],
          total: 1, page: 1, pageSize: 100,
        })
        if (url.startsWith('/api/tenant/stores?')) return response(200, {
          items: [{ id: '10000000-0000-4000-8000-000000000002', tenantId: 'tenant-1', organizationId: '10000000-0000-4000-8000-000000000001', code: 'STORE-001', name: '上海门店', address: '测试路', confirmedBy: '确认人', status: 'active', effectiveStatus: 'active', version: 1 }],
          total: 1, page: 1, pageSize: 100,
        })
        if (url.startsWith('/api/tenant/departments?')) return response(200, {
          items: [{ id: '10000000-0000-4000-8000-000000000003', tenantId: 'tenant-1', organizationId: '10000000-0000-4000-8000-000000000001', storeId: '10000000-0000-4000-8000-000000000002', code: 'DEPT-001', name: '销售部', scope: 'store', status: 'active', effectiveStatus: 'active', version: 1 }],
          total: 1, page: 1, pageSize: 100,
        })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    const first = await workspaceApi.get()
    expect(first.visibleScopes[0]).toMatchObject({ organizationName: '华东机构', storeName: '上海门店', departmentName: '销售部' })
    await workspaceApi.get()
    let nameCalls = fetchMock.mock.calls.filter((call) => ['/api/tenant/organizations?', '/api/tenant/stores?', '/api/tenant/departments?']
      .some((prefix) => String(call[0]).startsWith(prefix)))
    expect(nameCalls).toHaveLength(3)
    clearScopeNameCache()
    await workspaceApi.get()
    nameCalls = fetchMock.mock.calls.filter((call) => ['/api/tenant/organizations?', '/api/tenant/stores?', '/api/tenant/departments?']
      .some((prefix) => String(call[0]).startsWith(prefix)))
    expect(nameCalls).toHaveLength(6)
  })

  it('范围名称解析会分页加载全部机构', async () => {
    const permissions = workspace({ canReadOrganizations: true }).permissions
    const targetId = '10000000-0000-4000-8000-000000000101'
    const payload = {
      ...workspacePayload(permissions),
      visibleScopes: [{ organizationId: targetId, storeId: null, departmentId: null }],
    }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/tenant/workspace') return response(200, payload)
        if (url.includes('/api/tenant/organizations?') && url.includes('page=1')) {
          return response(200, {
            items: Array.from({ length: 100 }, (_, index) => ({
              id: `organization-${index + 1}`, tenantId: 'tenant-1', code: `ORG-${index + 1}`,
              name: `机构 ${index + 1}`, status: 'active', effectiveStatus: 'active', version: 1,
            })),
            total: 101, page: 1, pageSize: 100,
          })
        }
        if (url.includes('/api/tenant/organizations?') && url.includes('page=2')) {
          return response(200, {
            items: [{ id: targetId, tenantId: 'tenant-1', code: 'ORG-101', name: '目标机构', status: 'active', effectiveStatus: 'active', version: 1 }],
            total: 101, page: 2, pageSize: 100,
          })
        }
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    const result = await workspaceApi.get()
    expect(result.visibleScopes[0].organizationName).toBe('目标机构')
    expect(fetchMock.mock.calls.filter((call) => String(call[0]).includes('/api/tenant/organizations?'))).toHaveLength(2)
  })
  it('无组织读取权限时使用非 UUID 的可读降级名称', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, workspacePayload(workspace().permissions)))
    vi.stubGlobal('fetch', fetchMock)

    const result = await workspaceApi.get()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(result.visibleScopes[0].organizationName).toBe('机构 1')
    expect(result.visibleScopes[0].storeName).toBe('门店 1')
    expect(result.visibleScopes[0].departmentName).toBe('部门 1')
    expect(result.visibleScopes[0].organizationName).not.toContain('10000000')
  })
})