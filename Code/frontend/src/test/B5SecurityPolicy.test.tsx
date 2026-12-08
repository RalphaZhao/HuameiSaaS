import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiRequest, subscribeReauth } from '../auth'
import { SecurityPolicyPage } from '../SecurityPolicyPage'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const policy = {
  id: 'policy-1', scopeKind: 'platform', tenantId: null,
  idleTimeoutMinutes: 30, absoluteTimeoutMinutes: 480, abnormalThreshold: 5,
  abnormalWindowMinutes: 15, lockoutMinutes: 15, adminReviewMode: 'required',
  reauthMethod: 'password', reauthTtlSeconds: 300, recoveryTtlSeconds: 900,
  reauthMaxAttempts: 5, recoveryEnabled: true, version: 2,
  updatedBy: null, updatedAt: '2026-01-01T00:00:00Z',
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('B5 安全策略页', () => {
  it('加载真实策略并保存版本化配置', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, {
        policy, permissions: { canRead: true, canEdit: true },
      }))
      .mockResolvedValueOnce(response(200, {
        policy: { ...policy, idleTimeoutMinutes: 45, version: 3 },
        permissions: { canRead: true, canEdit: true },
      }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<SecurityPolicyPage audience="platform" onExpired={vi.fn()} />)

    const idle = await screen.findByLabelText('空闲超时（分钟）')
    expect(idle).toHaveValue(30)
    expect(screen.getByDisplayValue('所有高风险写操作')).toBeInTheDocument()
    fireEvent.change(idle, { target: { value: '45' } })
    await user.click(screen.getByRole('button', { name: '保存安全策略' }))

    expect(await screen.findByRole('status')).toHaveTextContent('安全策略已保存')
    const updateCall = fetchMock.mock.calls[1] as [string, RequestInit]
    expect(updateCall[0]).toBe('/api/platform/security/policy')
    expect(JSON.parse(String(updateCall[1].body))).toMatchObject({
      idleTimeoutMinutes: 45, version: 2, adminReviewMode: 'required', reauthMethod: 'password',
    })
  })

  it('版本冲突保留本地输入并支持刷新最新策略', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, { policy, permissions: { canRead: true, canEdit: true } }))
      .mockResolvedValueOnce(response(409, { code: 'VERSION_CONFLICT' }))
      .mockResolvedValueOnce(response(200, {
        policy: { ...policy, idleTimeoutMinutes: 60, version: 3 }, permissions: { canRead: true, canEdit: true },
      }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<SecurityPolicyPage audience="platform" onExpired={vi.fn()} />)

    const idle = await screen.findByLabelText('空闲超时（分钟）')
    fireEvent.change(idle, { target: { value: '75' } })
    await user.click(screen.getByRole('button', { name: '保存安全策略' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('资料已被其他人更新')
    expect(screen.getByLabelText('空闲超时（分钟）')).toHaveValue(75)
    await user.click(screen.getByRole('button', { name: '刷新最新策略' }))
    await waitFor(() => expect(screen.getByLabelText('空闲超时（分钟）')).toHaveValue(60))
  })

  it('无读取权限时只显示权限态', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(200, {
      policy, permissions: { canRead: false, canEdit: false },
    })))
    render(<SecurityPolicyPage audience="tenant" onExpired={vi.fn()} />)
    expect(await screen.findByText('当前账号无权限查看安全策略。')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '保存安全策略' })).not.toBeInTheDocument()
  })

  it('其他 409 使用统一错误映射，不显示版本冲突刷新按钮', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, { policy, permissions: { canRead: true, canEdit: true } }))
      .mockResolvedValueOnce(response(409, { code: 'SECURITY_POLICY_CONFLICT' }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<SecurityPolicyPage audience="platform" onExpired={vi.fn()} />)
    await screen.findByLabelText('空闲超时（分钟）')
    await user.click(screen.getByRole('button', { name: '保存安全策略' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('安全策略已被更新')
    expect(screen.queryByRole('button', { name: '刷新最新策略' })).not.toBeInTheDocument()
  })

  it('优先消费 permissions，并在旧直接策略响应下使用工作区 canEdit 兜底', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(200, policy)))
    render(<SecurityPolicyPage audience="tenant" onExpired={vi.fn()} fallbackCanRead fallbackCanEdit />)
    expect(await screen.findByRole('button', { name: '保存安全策略' })).toBeInTheDocument()
  })

  it('428 REAUTH_REQUIRED 自动获取证明并重试原保存请求', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, { policy, permissions: { canRead: true, canEdit: true } }))
      .mockResolvedValueOnce(response(428, {
        code: 'REAUTH_REQUIRED', message: '需要复核',
        details: { reauth: {
          actionCode: 'platform.security.policy.manage', resourceType: 'security_policy',
          resourceId: 'policy-1', resourceVersion: 2, surface: 'platform',
          method: 'PUT', path: '/platform/security/policy',
        } },
      }))
      .mockResolvedValueOnce(response(200, { policy: { ...policy, version: 3 }, permissions: { canRead: true, canEdit: true } }))
    vi.stubGlobal('fetch', fetchMock)
    const unsubscribe = subscribeReauth(async (prompt) => {
      expect(prompt.domain).toBe('platform')
      expect(prompt.request?.actionCode).toBe('platform.security.policy.manage')
      return 'proof-1'
    })
    const user = userEvent.setup()
    try {
      render(<SecurityPolicyPage audience="platform" onExpired={vi.fn()} />)
      await screen.findByLabelText('空闲超时（分钟）')
      await user.click(screen.getByRole('button', { name: '保存安全策略' }))
      expect(await screen.findByRole('status')).toHaveTextContent('安全策略已保存')
      const retryCall = fetchMock.mock.calls[2] as [string, RequestInit]
      expect(new Headers(retryCall[1].headers).get('X-Reauth-Proof')).toBe('proof-1')
    } finally {
      unsubscribe()
    }
  })

  it('428 缺少 details.reauth 时不使用 URL 猜测复核上下文', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(428, { code: 'REAUTH_REQUIRED', message: '需要复核' }))
    vi.stubGlobal('fetch', fetchMock)
    const handler = vi.fn(async () => 'must-not-be-used')
    const unsubscribe = subscribeReauth(handler)
    try {
      await expect(apiRequest('/platform/security/policy', { method: 'PUT', body: '{"version":1}' }))
        .rejects.toSatisfy((error: unknown) => error instanceof ApiError && error.code === 'REAUTH_REQUIRED')
      expect(handler).not.toHaveBeenCalled()
      expect(fetchMock).toHaveBeenCalledTimes(1)
    } finally {
      unsubscribe()
    }
  })
})
