import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from '../App'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const platformAccount = { id: 'account-1', username: 'platform.one', displayName: '平台运营' }
const tenantAccount = { id: 'member-1', username: 'member.one', displayName: '租户成员' }
const tenantWorkspace = {
  account: tenantAccount,
  tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
  permissions: {
    actions: ['tenant.member.read'], canReadOrganizations: false, canManageOrganizations: true,
    canReadStores: false, canManageStores: false, canReadDepartments: false, canManageDepartments: false,
    canReadMembers: true, canManageMembers: false,
  },
  visibleScopes: [{ organizationId: 'organization-1', storeId: null, departmentId: null }],
}

afterEach(() => {
  localStorage.clear()
})

describe('App dual-cookie routing', () => {
  it('平台路由只检查平台 me，即使租户会话同时有效', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/auth/me') return response(200, { account: platformAccount })
        if (url === '/api/platform/overview') return response(200, {
          tenants: 1, trialTenants: 0, activeTenants: 1, organizations: 2, stores: 3, departments: 4, members: 5,
        })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    render(<MemoryRouter initialEntries={['/platform/overview']}><App /></MemoryRouter>)

    expect(await screen.findByText('平台运营')).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/auth/me')).toBe(true)
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/auth/me')).toBe(false)
  })

  it('租户路由只检查租户 me，即使平台会话同时有效', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/tenant/auth/me') return response(200, tenantWorkspace)
        if (url === '/api/tenant/workspace') return response(200, tenantWorkspace)
        if (url === '/api/tenant/overview') return response(200, {
          tenant: tenantWorkspace.tenant, organizations: 2, stores: 3, departments: 4, members: 5,
        })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    render(<MemoryRouter initialEntries={['/tenant/overview']}><App /></MemoryRouter>)

    expect(await screen.findByText('租户成员')).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/auth/me')).toBe(true)
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/auth/me')).toBe(false)
  })

  it('租户登录页不会被平台 Cookie 自动跳转', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/tenant/auth/me') return response(401, { code: 'INVALID_CREDENTIALS' })
        if (url === '/api/auth/me') return response(200, { account: platformAccount })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    render(<MemoryRouter initialEntries={['/login/tenant']}><App /></MemoryRouter>)

    expect(await screen.findByRole('heading', { name: '租户登录' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/auth/me')).toBe(false)
  })

  it('平台登录页不会被仍有效的租户会话自动跳转', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/auth/me') return response(401, { code: 'INVALID_CREDENTIALS' })
        if (url === '/api/tenant/auth/me') return response(200, tenantWorkspace)
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)

    render(<MemoryRouter initialEntries={['/login/platform']}><App /></MemoryRouter>)

    expect(await screen.findByRole('heading', { name: '平台登录' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/auth/me')).toBe(false)
  })

  it('登录入口可以正确切换', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/auth/me' || url === '/api/tenant/auth/me') return response(401, { code: 'INVALID_CREDENTIALS' })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()

    render(<MemoryRouter initialEntries={['/login/platform']}><App /></MemoryRouter>)
    expect(await screen.findByRole('heading', { name: '平台登录' })).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: '租户成员？前往租户登录' }))

    expect(await screen.findByRole('heading', { name: '租户登录' })).toBeInTheDocument()
    await waitFor(() => expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/auth/me')).toBe(true))
  })

  it('平台 AUTH_EPOCH_STALE 只清理平台入口', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/auth/me') return response(200, { account: platformAccount })
        if (url === '/api/platform/overview') return response(401, { code: 'AUTH_EPOCH_STALE', message: 'stale' })
        if (url === '/api/tenant/auth/me') throw new Error('不应检查租户会话')
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/platform/overview']}><App /></MemoryRouter>)
    expect(await screen.findByRole('heading', { name: '平台登录' })).toBeInTheDocument()
    expect(await screen.findByText('平台登录状态已更新，请重新登录。')).toBeInTheDocument()
  })

  it('租户 AUTH_EPOCH_STALE 只清理租户入口', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/tenant/auth/me') return response(200, tenantWorkspace)
        if (url === '/api/tenant/workspace') return response(200, tenantWorkspace)
        if (url === '/api/tenant/overview') return response(401, { code: 'AUTH_EPOCH_STALE', message: 'stale' })
        if (url === '/api/auth/me') throw new Error('不应检查平台会话')
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/tenant/overview']}><App /></MemoryRouter>)
    expect(await screen.findByRole('heading', { name: '租户登录' })).toBeInTheDocument()
    expect(await screen.findByText('租户登录状态已更新，请重新登录。')).toBeInTheDocument()
  })

  it('直接访问无权限租户页面时显示明确拒绝态', async () => {
    const noReadWorkspace = {
      ...tenantWorkspace,
      permissions: {
        ...tenantWorkspace.permissions,
        canReadMembers: false,
        canManageMembers: false,
        actions: [],
      },
    }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/tenant/auth/me') return response(200, noReadWorkspace)
        if (url === '/api/tenant/workspace') return response(200, noReadWorkspace)
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/tenant/effective-permissions']}><App /></MemoryRouter>)
    expect(await screen.findByRole('heading', { name: '无权限访问' })).toBeInTheDocument()
  })

  it('双 Cookie 下租户角色页只调用租户角色和动作接口', async () => {
    const roleWorkspace = {
      ...tenantWorkspace,
      permissions: {
        ...tenantWorkspace.permissions,
        actions: ['tenant.role.read'],
        canReadOrganizations: false,
        canReadStores: false,
        canReadDepartments: false,
        canReadMembers: false,
        canManageMembers: false,
      },
    }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url === '/api/tenant/auth/me') return response(200, roleWorkspace)
        if (url === '/api/tenant/workspace') return response(200, roleWorkspace)
        if (url.startsWith('/api/tenant/roles?')) return response(200, {
          items: [], total: 0, page: 1, pageSize: 20,
          permissions: { canCreate: false, canEdit: false, canDisable: false, canPreview: false },
        })
        if (url === '/api/tenant/actions') return response(200, { items: [] })
        if (url === '/api/auth/me') throw new Error('不得检查平台会话')
        if (url.startsWith('/api/access/')) throw new Error('不得调用通用 access 接口')
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/tenant/roles']}><App /></MemoryRouter>)

    expect(await screen.findByRole('heading', { name: '角色与权限', level: 2 })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]).startsWith('/api/tenant/roles?'))).toBe(true)
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/actions')).toBe(true)
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/auth/me')).toBe(false)
    expect(fetchMock.mock.calls.some((call) => String(call[0]).startsWith('/api/access/'))).toBe(false)
  })
})