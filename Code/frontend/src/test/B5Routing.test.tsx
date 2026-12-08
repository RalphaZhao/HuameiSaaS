import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from '../App'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const platformAccount = { id: 'account-1', username: 'platform.one', displayName: '平台运营' }
const tenantAccount = { id: 'member-1', username: 'member.one', displayName: '租户成员' }
const tenantWorkspace = {
  account: tenantAccount,
  tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
  permissions: {
    actions: ['tenant.security.policy.read', 'tenant.audit.read'],
    canReadOrganizations: false, canManageOrganizations: false, canReadStores: false,
    canManageStores: false, canReadDepartments: false, canManageDepartments: false,
    canReadMembers: false, canManageMembers: false,
  },
  visibleScopes: [],
}
const policy = {
  idleTimeoutMinutes: 30, absoluteTimeoutMinutes: 480, abnormalThreshold: 5,
  abnormalWindowMinutes: 15, lockoutMinutes: 15, adminReviewMode: 'off', reauthMethod: 'password',
  reauthTtlSeconds: 300, recoveryTtlSeconds: 900, reauthMaxAttempts: 5, recoveryEnabled: true, version: 1,
}

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('B5 双 Cookie 路由隔离', () => {
  it('平台安全页只检查平台 me，不读取租户 me', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(async (input) => {
      const url = String(input)
      if (url === '/api/auth/me') return response(200, { account: platformAccount })
      if (url === '/api/access/actions?surface=platform') return response(200, {
        items: [{ code: 'platform.security.policy.read' }],
      })
      if (url === '/api/platform/security/policy') return response(200, {
        policy, permissions: { canRead: true, canEdit: false },
      })
      throw new Error('未预期请求：' + url)
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/platform/security']}><App /></MemoryRouter>)

    expect(await screen.findByRole('heading', { name: '安全策略' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/auth/me')).toBe(false)
  })

  it('租户审计页只检查租户 me，并使用租户接口', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(async (input) => {
      const url = String(input)
      if (url === '/api/tenant/auth/me') return response(200, tenantWorkspace)
      if (url === '/api/tenant/workspace') return response(200, tenantWorkspace)
      if (url.startsWith('/api/tenant/audit-events?')) return response(200, {
        items: [], total: 0, page: 1, pageSize: 20,
        permissions: { canRead: true, canExport: false },
      })
      if (url === '/api/auth/me') throw new Error('不应检查平台会话')
      throw new Error('未预期请求：' + url)
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/tenant/audit']}><App /></MemoryRouter>)

    expect(await screen.findByRole('heading', { name: '操作记录', level: 2 })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/auth/me')).toBe(false)
    expect(fetchMock.mock.calls.some((call) => String(call[0]).startsWith('/api/platform/'))).toBe(false)
  })
})
