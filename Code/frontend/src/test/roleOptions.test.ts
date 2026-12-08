import { describe, expect, it, vi } from 'vitest'
import { roleApi, type Role } from '../governance'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function role(id: string, code: string, surface: Role['surface'], builtIn: boolean): Role {
  return {
    id, code, name: code, description: '', surface, tenantId: 'tenant-1', tenantName: '测试租户',
    status: 'active', version: 1, actionCodes: [], affectedMemberCount: 1, builtIn,
  }
}

function roleList(items: Role[]) {
  return {
    items, total: items.length, page: 1, pageSize: 100,
    permissions: { canCreate: false, canEdit: false, canDisable: false, canPreview: false },
  }
}

describe('role options', () => {
  it('平台租户详情合并 tenant_template 与 tenant_custom 并包含 tenant_admin', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url.includes('surface=tenant_template')) return response(200, roleList([role('role-template', 'tenant_admin', 'tenant_template', true)]))
        if (url.includes('surface=tenant_custom')) return response(200, roleList([role('role-custom', 'tenant_viewer', 'tenant_custom', false)]))
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const result = await roleApi.options({ kind: 'platform', tenantId: 'tenant-1' })
    expect(result.items.map((item) => item.code)).toEqual(['tenant_admin', 'tenant_viewer'])
    expect(fetchMock.mock.calls.every((call) => String(call[0]).startsWith('/api/access/roles?'))).toBe(true)
  })

  it('租户上下文只请求明确租户角色接口', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => response(200, roleList([role('role-template', 'tenant_admin', 'tenant_template', true)])),
    )
    vi.stubGlobal('fetch', fetchMock)
    const result = await roleApi.options({ kind: 'tenant' })
    expect(result.items[0].code).toBe('tenant_admin')
    expect(fetchMock.mock.calls.every((call) => String(call[0]).startsWith('/api/tenant/roles?'))).toBe(true)
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/access/'))).toBe(false)
  })
})