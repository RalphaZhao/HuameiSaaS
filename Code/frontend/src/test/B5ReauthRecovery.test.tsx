import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { requestReauthProof } from '../auth'
import { PasswordRecoveryPage } from '../PasswordRecoveryPage'
import { PasswordResetPage } from '../PasswordResetPage'
import { ReauthDialog } from '../ReauthDialog'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

describe('B5 身份复核', () => {
  it('创建挑战、验证密码并返回一次性证明', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, { id: 'challenge-1', expiresAt: '2030-01-01T00:05:00Z', maxAttempts: 5 }))
      .mockResolvedValueOnce(response(200, { proof: 'proof-1', expiresAt: '2030-01-01T00:10:00Z' }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<ReauthDialog />)
    const pending = requestReauthProof({
      domain: 'platform', message: '保存安全策略', request: {
        actionCode: 'platform.security.policy.manage', resourceType: 'security_policy',
        resourceId: 'policy', resourceVersion: 2, surface: 'platform',
        method: 'PUT', path: '/platform/security/policy',
      },
    })

    expect(await screen.findByRole('heading', { name: '请再次验证身份' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('当前密码'), 'correct horse battery staple')
    await user.click(screen.getByRole('button', { name: '验证并继续' }))

    expect(await pending).toBe('proof-1')
    expect(fetchMock.mock.calls[0][0]).toBe('/api/auth/reauth/challenges')
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toMatchObject({
      surface: 'platform', action: 'platform.security.policy.manage', resourceId: 'policy', resourceVersion: 2,
    })
    expect(fetchMock.mock.calls[1][0]).toBe('/api/auth/reauth/challenges/challenge-1/verify')
    expect(document.querySelector('input[type="password"]')).not.toBeInTheDocument()
  })

  it('错误密码显示明确提示并清空密码，不保留证明', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, { id: 'challenge-2', expiresAt: '2030-01-01T00:05:00Z', maxAttempts: 5 }))
      .mockResolvedValueOnce(response(401, { code: 'REAUTH_INVALID_CREDENTIALS', message: 'bad password' }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<ReauthDialog />)
    void requestReauthProof({ domain: 'platform', message: '高风险操作', request: {
      actionCode: 'platform.security.policy.manage', resourceType: 'security_policy',
      resourceId: 'policy-1', surface: 'platform', method: 'PUT', path: '/platform/security/policy',
    } })
    await screen.findByLabelText('当前密码')
    await user.type(screen.getByLabelText('当前密码'), 'wrong password')
    await user.click(screen.getByRole('button', { name: '验证并继续' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('当前密码不正确')
    expect(screen.getByLabelText('当前密码')).toHaveValue('')
    expect(screen.queryByText('proof-1')).not.toBeInTheDocument()
  })
})

describe('B5 密码找回', () => {
  it('租户找回使用统一防枚举提示', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(async (input) => {
      const url = String(input)
      if (url.startsWith('/api/auth/recovery/capabilities')) {
        return response(200, { enabled: true, provider: 'manual', tokenTtlSeconds: 900 })
      }
      if (url === '/api/auth/recovery/requests') return response(202, { accepted: true })
      throw new Error('未预期请求：' + url)
    })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<MemoryRouter><PasswordRecoveryPage audience="tenant" /></MemoryRouter>)

    await user.type(await screen.findByLabelText('租户编码'), 'TENANT-001')
    await waitFor(() => expect(fetchMock.mock.calls.some((call) =>
      String(call[0]) === '/api/auth/recovery/capabilities?tenantCode=TENANT-001')).toBe(true))
    await user.type(screen.getByLabelText('账号'), 'member.one')
    await user.click(screen.getByRole('button', { name: '提交找回请求' }))

    expect(await screen.findByRole('status')).toHaveTextContent('如果账号信息匹配')
    const requestCall = fetchMock.mock.calls.find((call) => String(call[0]) === '/api/auth/recovery/requests') as [string, RequestInit]
    expect(requestCall[0]).toBe('/api/auth/recovery/requests')
    expect(JSON.parse(String(requestCall[1].body))).toMatchObject({
      scope: 'tenant', tenantCode: 'TENANT-001', username: 'member.one',
    })
    expect(fetchMock.mock.calls.filter((call) => String(call[0]).includes('/api/auth/recovery/capabilities?tenantCode=TENANT-001')).length).toBeGreaterThanOrEqual(2)
  })

  it('重置页立即清理 fragment，成功后可返回登录', async () => {
    window.history.replaceState({}, '', '/reset-password/platform#token=one-time-token')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })))
    const user = userEvent.setup()
    render(<MemoryRouter><PasswordResetPage audience="platform" /></MemoryRouter>)

    expect(window.location.hash).toBe('')
    await user.type(screen.getByLabelText('新密码'), 'Correct-Horse-9!')
    await user.type(screen.getByLabelText('确认新密码'), 'Correct-Horse-9!')
    await user.click(screen.getByRole('button', { name: '重置密码' }))
    expect(await screen.findByText('密码已重置，请重新登录。')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '返回登录' })).toHaveAttribute('href', '/login/platform')
    const requestCall = (vi.mocked(fetch).mock.calls[0] as [string, RequestInit])
    expect(requestCall[0]).toBe('/api/auth/recovery/complete')
    expect(JSON.parse(String(requestCall[1].body))).toEqual({
      token: 'one-time-token', newPassword: 'Correct-Horse-9!',
    })
  })
})
