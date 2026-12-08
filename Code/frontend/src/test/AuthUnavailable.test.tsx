import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { accessError } from '../access'
import { ApiError, authError, backendUnavailableMessage } from '../auth'
import { App } from '../App'

const unavailableMessage = '后端认证服务未连接数据库。请在后端配置 HUAMEI_MYSQL_URL，然后重启后端并点击重试。'
const networkMessage = backendUnavailableMessage
const platformUnavailable = {
  code: 'AUTH_UNAVAILABLE', message: '认证服务暂不可用', requestId: 'platform-request-503',
}
const tenantUnavailable = {
  code: 'AUTH_UNAVAILABLE', message: '租户认证服务暂不可用', requestId: 'tenant-request-503',
}

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('认证服务不可用诊断', () => {
  it('平台启动收到真实 503 AUTH_UNAVAILABLE 时显示配置排查提示和重试按钮', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => response(503, platformUnavailable),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/platform/overview']}><App /></MemoryRouter>)

    expect(await screen.findByText(unavailableMessage)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/auth/me')).toBe(true)
  })

  it('租户启动收到后端真实 503 AUTH_UNAVAILABLE fixture 时使用同一排查提示', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => response(503, tenantUnavailable),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/tenant/overview']}><App /></MemoryRouter>)

    expect(await screen.findByText(unavailableMessage)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/auth/me')).toBe(true)
  })

  it('启动失败后的重试按钮会重新发起当前入口的认证检查', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => response(503, { code: 'AUTH_UNAVAILABLE', message: '认证服务暂不可用' }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<MemoryRouter initialEntries={['/platform/overview']}><App /></MemoryRouter>)

    await screen.findByText(unavailableMessage)
    await user.click(screen.getByRole('button', { name: '重试' }))
    await waitFor(() => expect(fetchMock.mock.calls.filter((call) => String(call[0]) === '/api/auth/me')).toHaveLength(2))
  })

  it.each([
    ['/platform/overview', '/api/auth/me'],
    ['/tenant/overview', '/api/tenant/auth/me'],
  ])('%s 网络失败显示网络中断文案而非认证数据库配置文案', async (path, endpoint) => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => { throw new TypeError('Failed to fetch') },
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

    expect(await screen.findByText(networkMessage)).toBeInTheDocument()
    expect(screen.queryByText(unavailableMessage)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === endpoint)).toBe(true)
  })

  it.each([
    ['平台', '/platform/overview', '/api/auth/me'],
    ['租户', '/tenant/overview', '/api/tenant/auth/me'],
  ])('%s启动遇到 500 空正文时显示后端启动排查提示和重试按钮', async (_label, path, endpoint) => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => new Response(null, { status: 500 }),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

    expect(await screen.findByText(backendUnavailableMessage)).toBeInTheDocument()
    expect(screen.queryByText(unavailableMessage)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === endpoint)).toBe(true)
  })

  it.each([
    ['平台', '/platform/overview', '/api/auth/me'],
    ['租户', '/tenant/overview', '/api/tenant/auth/me'],
  ])('%s启动遇到 500 非 JSON 时显示后端启动排查提示和重试按钮', async (_label, path, endpoint) => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => new Response('<html>proxy error</html>', {
        status: 500, headers: { 'Content-Type': 'text/html' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

    expect(await screen.findByText(backendUnavailableMessage)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === endpoint)).toBe(true)
  })

  it('500 业务响应只有通用“请求失败”时仍提示检查后端启动', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => response(500, { message: '请求失败，请稍后重试。' }),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/platform/overview']}><App /></MemoryRouter>)

    expect(await screen.findByText(backendUnavailableMessage)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
  })

  it('authError/accessError 对真实 503 与网络异常分别映射', () => {
    const unavailable = new ApiError(503, 'AUTH_UNAVAILABLE', '认证服务暂不可用')
    expect(authError(unavailable)).toBe(unavailableMessage)
    expect(accessError(unavailable)).toBe(unavailableMessage)
    expect(authError(new TypeError('Failed to fetch'))).toBe(networkMessage)
    expect(accessError(new TypeError('Failed to fetch'))).toBe(networkMessage)
  })
})
