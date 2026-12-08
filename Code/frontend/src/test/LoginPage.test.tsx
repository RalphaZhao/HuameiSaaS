import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { LoginPage } from '../LoginPage'

function response(status: number, body: object, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

describe('LoginPage', () => {
  it('租户入口提交 tenantCode 并进入租户账号', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, {
        account: { id: 'member-1', username: 'member.one', displayName: '租户成员' },
        tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
        permissions: {
          actions: ['tenant.workspace.read'], canReadOrganizations: false, canManageOrganizations: false,
          canReadStores: false, canManageStores: false, canReadDepartments: false, canManageDepartments: false,
          canReadMembers: false, canManageMembers: false,
        },
        visibleScopes: [],
      }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    const onLogin = vi.fn()

    render(<MemoryRouter><LoginPage entry="tenant" notice="" onLogin={onLogin} /></MemoryRouter>)
    await user.type(screen.getByLabelText('租户编码'), 'TENANT-001')
    await user.type(screen.getByLabelText('账号'), 'member.one')
    await user.type(screen.getByLabelText('密码'), 'SecurePass123!')
    await user.click(screen.getByRole('button', { name: '登录' }))

    expect(onLogin).toHaveBeenCalledWith({ id: 'member-1', username: 'member.one', displayName: '租户成员' })
    const call = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(call[0]).toBe('/api/tenant/auth/login')
    expect(JSON.parse(String(call[1].body))).toEqual({
      tenantCode: 'TENANT-001', username: 'member.one', password: 'SecurePass123!',
    })
  })

  it('限流错误显示等待时间', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(429, { code: 'LOGIN_RATE_LIMITED', message: 'limited' }, { 'Retry-After': '30' }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()

    render(<MemoryRouter><LoginPage entry="tenant" notice="" onLogin={vi.fn()} /></MemoryRouter>)
    await user.type(screen.getByLabelText('租户编码'), 'TENANT-001')
    await user.type(screen.getByLabelText('账号'), 'member.one')
    await user.type(screen.getByLabelText('密码'), 'SecurePass123!')
    await user.click(screen.getByRole('button', { name: '登录' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('请在 30 秒后重试')
  })
})