import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ActivationPage } from '../ActivationPage'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => {
  window.history.replaceState({}, document.title, '/')
})

describe('ActivationPage', () => {
  it('读取 fragment 后立即清理，并完成邀请验证与激活', async () => {
    window.history.replaceState({}, document.title, '/activate#token=invite-token')
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, {
        tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
        username: 'member.one',
        displayName: '受邀成员',
        expiresAt: '2026-12-20T12:00:00Z',
      }))
      .mockResolvedValueOnce(response(200, {
        account: { id: 'account-1', username: 'member.one', displayName: '受邀成员' },
      }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()

    render(<MemoryRouter><ActivationPage /></MemoryRouter>)

    expect(window.location.hash).toBe('')
    expect(await screen.findByText('测试租户')).toBeInTheDocument()
    const verifyCall = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(verifyCall[0]).toBe('/api/tenant/auth/invitations/verify')
    expect(JSON.parse(String(verifyCall[1].body))).toEqual({ token: 'invite-token' })

    await user.type(screen.getByLabelText('新密码'), 'SecurePass123!')
    await user.type(screen.getByLabelText('确认密码'), 'SecurePass123!')
    await user.click(screen.getByRole('button', { name: '激活账号' }))

    expect(await screen.findByText('账号激活成功，现在可以使用租户入口登录。')).toBeInTheDocument()
    const activateCall = fetchMock.mock.calls[1] as [string, RequestInit]
    expect(activateCall[0]).toBe('/api/tenant/auth/invitations/activate')
    expect(JSON.parse(String(activateCall[1].body))).toEqual({ token: 'invite-token', password: 'SecurePass123!' })
  })

  it('邀请过期时展示明确错误', async () => {
    window.history.replaceState({}, document.title, '/activate#token=expired-token')
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(410, { code: 'INVITATION_EXPIRED', message: 'expired' }))
    vi.stubGlobal('fetch', fetchMock)

    render(<MemoryRouter><ActivationPage /></MemoryRouter>)

    expect(await screen.findByRole('alert')).toHaveTextContent('邀请已过期，请联系租户管理员重新发送邀请。')
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
  })
})