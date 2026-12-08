import { afterEach, describe, expect, it, vi } from 'vitest'
import { clearScopeNameCache, tenantGroups, workspaceApi, type TenantWorkspace } from '../workspace'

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
  }
}

function workspacePayload(permissions: TenantWorkspace['permissions']) {
  return {
    account: { id: 'member-1', username: 'member.one', displayName: '成员' },
    tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
    permissions,
    visibleScopes: [{
      organizationId: '10000000-0000-4000-8000-000000000001',
      storeId: '10000000-0000-4000-8000-000000000002',
      departmentId: '10000000-0000-4000-8000-000000000003',
    }],
  }
}

afterEach(() => {
  clearScopeNameCache()
  vi.unstubAllGlobals()
})

describe('tenantGroups', () => {
  it('按 read 权限裁剪组织与成员菜单，并始终保留本人会话', () => {
    const groups = tenantGroups(workspace({ canReadStores: true, canReadMembers: false }))
    const paths = groups.flatMap((group) => group.pages.map((page) => page.path))
    expect(paths).toContain('/tenant/stores')
    expect(paths).not.toContain('/tenant/organizations')
    expect(paths).not.toContain('/tenant/members')
    expect(paths).toContain('/tenant/sessions')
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
    const nameCalls = fetchMock.mock.calls.filter((call) => ['/api/tenant/organizations?', '/api/tenant/stores?', '/api/tenant/departments?']
      .some((prefix) => String(call[0]).startsWith(prefix)))
    expect(nameCalls).toHaveLength(3)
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