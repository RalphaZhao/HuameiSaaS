import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { subscribeReauth } from '../auth'
import { managedSessionApi } from '../security'
import { SessionsPage, type SessionApi } from '../SessionsPage'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const currentSession = {
  id: 'session-1', createdAt: '2026-01-01T00:00:00Z', lastSeenAt: '2026-01-01T01:00:00Z',
  expiresAt: '2030-01-01T00:00:00Z', current: true, status: 'active' as const, userAgent: '桌面浏览器',
}

afterEach(() => vi.unstubAllGlobals())

describe('B5 会话范围与撤销', () => {
  it('撤销当前会话后退出当前后台', async () => {
    const api: SessionApi = {
      sessions: vi.fn().mockResolvedValue({ items: [currentSession] }),
      revoke: vi.fn().mockResolvedValue(undefined),
      revokeAll: vi.fn().mockResolvedValue(undefined),
    }
    const onExpired = vi.fn()
    const user = userEvent.setup()
    render(<SessionsPage api={api} onExpired={onExpired} />)

    expect(await screen.findByText('桌面浏览器')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '撤销会话' }))
    await user.type(screen.getByLabelText('撤销原因'), '设备遗失')
    await user.click(screen.getByRole('button', { name: '确认撤销' }))

    await waitFor(() => expect(api.revoke).toHaveBeenCalledWith('session-1', '设备遗失'))
    expect(onExpired).toHaveBeenCalledTimes(1)
  })

  it('支持按对象撤销全部会话', async () => {
    const api: SessionApi = {
      sessions: vi.fn().mockResolvedValue({
        items: [{ ...currentSession, id: 'session-2', current: false }],
        permissions: { canRevoke: true, canRevokeAll: true },
      }),
      revoke: vi.fn().mockResolvedValue(undefined),
      revokeAll: vi.fn().mockResolvedValue(undefined),
    }
    const onExpired = vi.fn()
    const user = userEvent.setup()
    render(<SessionsPage api={api} onExpired={onExpired} title="成员登录会话" />)

    await screen.findByText('桌面浏览器')
    await user.click(screen.getByRole('button', { name: '撤销全部' }))
    await user.type(screen.getByLabelText('撤销原因'), '安全事件处置')
    await user.click(screen.getByRole('button', { name: '确认撤销' }))

    await waitFor(() => expect(api.revokeAll).toHaveBeenCalledWith('安全事件处置'))
    expect(onExpired).not.toHaveBeenCalled()
    expect(await screen.findByText('全部登录会话已撤销。')).toBeInTheDocument()
  })

  it('无会话管理权限时不请求列表并显示明确权限态', () => {
    const api: SessionApi = {
      sessions: vi.fn(), revoke: vi.fn(), revokeAll: vi.fn(),
    }
    render(<SessionsPage api={api} onExpired={vi.fn()} canManage={false} />)
    expect(screen.getByRole('alert')).toHaveTextContent('无权限管理该对象的登录会话')
    expect(api.sessions).not.toHaveBeenCalled()
    expect(screen.queryByText('暂无登录会话。')).not.toBeInTheDocument()
  })

  it('平台租户成员会话使用租户上下文路径', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, { items: [] }))
      .mockResolvedValueOnce(response(200, { revokedCount: 1 }))
      .mockResolvedValueOnce(response(200, { revokedCount: 2 }))
    vi.stubGlobal('fetch', fetchMock)
    const api = managedSessionApi('platform', 'member-1', 'tenant-1')
    await api.sessions()
    await api.revoke('session-1', '单会话撤销')
    await api.revokeAll('管理员撤销')

    expect(fetchMock.mock.calls[0][0]).toBe('/api/platform/tenants/tenant-1/members/member-1/sessions')
    expect(fetchMock.mock.calls[1][0]).toBe('/api/platform/tenants/tenant-1/members/member-1/sessions/session-1/revoke')
    expect(fetchMock.mock.calls[2][0]).toBe('/api/platform/tenants/tenant-1/members/member-1/sessions/revoke-all')
    expect(JSON.parse(String(fetchMock.mock.calls[2][1]?.body))).toEqual({ reason: '管理员撤销' })
  })

  it('会话撤销 428 只使用后端真实 reauth 上下文重试', async () => {
    const details = { reauth: {
      actionCode: 'platform.session.revoke', resourceType: 'account_sessions', resourceId: 'account-1',
      surface: 'platform', method: 'POST', path: '/platform/accounts/account-1/sessions/revoke-all',
    } }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(428, { code: 'REAUTH_REQUIRED', message: '需要复核', details }))
      .mockResolvedValueOnce(response(200, { revokedCount: 2 }))
    vi.stubGlobal('fetch', fetchMock)
    const unsubscribe = subscribeReauth(async (prompt) => {
      expect(prompt.request?.actionCode).toBe('platform.session.revoke')
      expect(prompt.request?.resourceType).toBe('account_sessions')
      return 'session-proof'
    })
    try {
      await managedSessionApi('platform', 'account-1').revokeAll('安全处置')
      expect(new Headers(fetchMock.mock.calls[1][1]?.headers).get('X-Reauth-Proof')).toBe('session-proof')
    } finally {
      unsubscribe()
    }
  })
})
