import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { accessError } from '../access'
import { ApiError, authError } from '../auth'
import { App } from '../App'

const unavailableMessage = '后端认证服务未连接数据库。请在后端配置 HUAMEI_MYSQL_URL，然后重启后端并点击重试。'
const networkMessage = '无法连接服务，请稍后重试。'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('认证服务不可用诊断', () => {
  it.each([
    ['/platform/overview', '/api/auth/me'],
    ['/tenant/overview', '/api/tenant/auth/me'],
  ])('%s 的 503 AUTH_UNAVAILABLE 显示配置排查提示和重试按钮', async (path, endpoint) => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => response(503, { code: 'AUTH_UNAVAILABLE', message: '认证服务暂不可用' }),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)

    expect(await screen.findByText(unavailableMessage)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === endpoint)).toBe(true)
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

  it('网络失败与认证配置失败使用不同文案', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => { throw new TypeError('Failed to fetch') },
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<MemoryRouter initialEntries={['/platform/overview']}><App /></MemoryRouter>)

    expect(await screen.findByText(networkMessage)).toBeInTheDocument()
    expect(screen.queryByText(unavailableMessage)).not.toBeInTheDocument()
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
