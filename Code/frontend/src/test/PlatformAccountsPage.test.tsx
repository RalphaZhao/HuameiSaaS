import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { PlatformAccountsPage } from '../PlatformAccountsPage'
import type { PlatformAccount, Role } from '../governance'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const role: Role = {
  id: 'role-1', code: 'platform_admin', name: '平台管理员', description: '平台管理', surface: 'platform',
  tenantId: null, tenantName: null, status: 'active', version: 2, actionCodes: ['platform.account.read'],
  affectedMemberCount: 1, builtIn: false,
}

const account: PlatformAccount = {
  id: 'account-1', username: 'admin.one', displayName: '管理员一', contact: '13900000000',
  status: 'active', authEpoch: 7, version: 3, lastAdmin: true,
  roles: [{ role, scopeType: 'tenant', organizationId: null, storeId: null, departmentId: null, status: 'active' }],
  createdAt: '2026-12-01T00:00:00Z', lastLoginAt: null,
}

function accountList() {
  return {
    items: [account], total: 1, page: 1, pageSize: 20,
    permissions: { canCreate: true, canUpdate: true, canChangeStatus: true, canBindRoles: true },
  }
}

function roleList() {
  return {
    items: [role], total: 1, page: 1, pageSize: 100,
    permissions: { canCreate: false, canEdit: false, canDisable: false, canPreview: false },
  }
}

describe('PlatformAccountsPage', () => {
  it('显示 authEpoch 和最后管理员风险，并保留创建失败输入', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input, init) => {
        const url = String(input)
        if (url.startsWith('/api/platform/accounts?')) return response(200, accountList())
        if (url.startsWith('/api/platform/roles?')) return response(200, roleList())
        if (url === '/api/platform/accounts' && init?.method === 'POST') return response(409, { code: 'ACCOUNT_CONFLICT' })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<PlatformAccountsPage onExpired={vi.fn()} />)

    expect(await screen.findByText('管理员一')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument()
    expect(screen.getByText('最后管理员')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '创建平台账号' }))
    await user.type(screen.getByLabelText('账号'), 'new.admin')
    await user.type(screen.getByLabelText('显示名称'), '新管理员')
    await user.type(screen.getByLabelText('联系方式'), '13800000000')
    await user.click(screen.getByLabelText('平台管理员'))
    await user.click(screen.getByRole('button', { name: '创建账号' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('平台账号已存在')
    expect(screen.getByLabelText('账号')).toHaveValue('new.admin')
  })

  it('创建账号时提交所选平台角色', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input, init) => {
        const url = String(input)
        if (url.startsWith('/api/platform/accounts?')) return response(200, accountList())
        if (url.startsWith('/api/platform/roles?')) return response(200, roleList())
        if (url === '/api/platform/accounts' && init?.method === 'POST') return response(201, account)
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<PlatformAccountsPage onExpired={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: '创建平台账号' }))
    await user.type(screen.getByLabelText('账号'), 'new.admin')
    await user.type(screen.getByLabelText('显示名称'), '新管理员')
    await user.type(screen.getByLabelText('联系方式'), '13800000000')
    await user.click(screen.getByLabelText('平台管理员'))
    await user.click(screen.getByRole('button', { name: '创建账号' }))

    await waitFor(() => expect(fetchMock.mock.calls.some((call) => call[0] === '/api/platform/accounts' && call[1]?.method === 'POST')).toBe(true))
    const call = fetchMock.mock.calls.find((entry) => entry[0] === '/api/platform/accounts' && entry[1]?.method === 'POST')!
    expect(JSON.parse(String(call[1]?.body))).toMatchObject({ username: 'new.admin', displayName: '新管理员', roleIds: ['role-1'] })
  })
})