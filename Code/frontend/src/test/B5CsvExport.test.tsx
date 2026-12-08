import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { subscribeReauth } from '../auth'
import { exportApi } from '../audit'
import { CsvExportPanel } from '../CsvExportPanel'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const baseTask = {
  id: 'export-1', kind: 'audit_events', createdAt: '2026-01-01T00:00:00Z',
  expiresAt: '2030-01-01T00:00:00Z', errorCode: null, downloadAvailable: true,
  downloadCount: 0, maxDownloads: 1,
}

afterEach(() => vi.unstubAllGlobals())

describe('B5 CSV 导出', () => {
  it('会话任务展示过期和撤销状态，过期任务不提供下载', async () => {
    let created = 0
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(async (input) => {
      const url = String(input)
      if (url === '/api/tenant/exports') return response(200, { items: [] })
      if (url === '/api/tenant/exports/audit-events') {
        created += 1
        return response(201, { ...baseTask, id: created === 1 ? 'export-1' : 'export-2',
          status: created === 1 ? 'pending' : 'revoked' })
      }
      if (url === '/api/tenant/exports/export-1') return response(200, { ...baseTask, status: 'expired' })
      throw new Error('未预期请求：' + url)
    })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<CsvExportPanel context={{ audience: 'tenant', kind: 'audit' }} canGenerate onExpired={vi.fn()} />)

    await user.click(screen.getByRole('button', { name: '生成 CSV' }))
    expect(await screen.findByText('等待生成')).toBeInTheDocument()
    expect(await screen.findByText('已过期', {}, { timeout: 3000 })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '生成 CSV' }))
    expect(await screen.findByText('已撤销')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '下载' })).not.toBeInTheDocument()
    const createCall = fetchMock.mock.calls.find((call) => String(call[0]) === '/api/tenant/exports/audit-events') as [string, RequestInit]
    expect(createCall[0]).toBe('/api/tenant/exports/audit-events')
    expect(createCall[1].headers).toMatchObject({ 'Content-Type': 'application/json' })
    expect(new Headers(createCall[1].headers).get('Idempotency-Key')).toBeTruthy()
  })

  it('下载发送 POST JSON，428 时按真实 reauth 上下文复核后重试', async () => {
    const details = { reauth: {
      actionCode: 'tenant.export.download', resourceType: 'export_job', resourceId: 'export-1',
      surface: 'tenant', method: 'POST', path: '/tenant/exports/export-1/download',
    } }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(428, { code: 'REAUTH_REQUIRED', message: '下载需要复核', details }))
      .mockResolvedValueOnce(new Response(new Blob(['id,name\r\n1,成员甲'], { type: 'text/csv' }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const unsubscribe = subscribeReauth(async (prompt) => {
      expect(prompt.request?.actionCode).toBe('tenant.export.download')
      expect(prompt.request?.surface).toBe('tenant')
      return 'download-proof'
    })
    try {
      const blob = await exportApi.download({ audience: 'tenant', kind: 'audit' }, 'export-1')
      expect(blob).toBeInstanceOf(Blob)
      expect(fetchMock.mock.calls[0][0]).toBe('/api/tenant/exports/export-1/download')
      expect(fetchMock.mock.calls[0][1]?.method).toBe('POST')
      expect(new Headers(fetchMock.mock.calls[0][1]?.headers).get('Content-Type')).toBe('application/json')
      expect(new Headers(fetchMock.mock.calls[0][1]?.headers).get('Origin')).toBe(window.location.origin)
      expect(new Headers(fetchMock.mock.calls[1][1]?.headers).get('X-Reauth-Proof')).toBe('download-proof')
    } finally {
      unsubscribe()
    }
  })

  it('生成任务使用稳定幂等键并发送真实复核上下文', async () => {
    const details = { reauth: {
      actionCode: 'platform.export.generate', resourceType: 'export_member_directory', resourceId: 'tenant-1',
      surface: 'platform', method: 'POST', path: '/platform/exports/member-directory',
    } }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(428, { code: 'REAUTH_REQUIRED', message: '生成需要复核', details }))
      .mockResolvedValueOnce(response(201, { ...baseTask, kind: 'member_directory', status: 'pending' }))
    vi.stubGlobal('fetch', fetchMock)
    const unsubscribe = subscribeReauth(async () => 'generate-proof')
    try {
      const task = await exportApi.create({ audience: 'platform', kind: 'members', tenantId: 'tenant-1' }, 'idem-1')
      expect(task.status).toBe('pending')
      expect(fetchMock.mock.calls[0][0]).toBe('/api/platform/exports/member-directory')
      expect(new Headers(fetchMock.mock.calls[0][1]?.headers).get('Idempotency-Key')).toBe('idem-1')
      expect(new Headers(fetchMock.mock.calls[1][1]?.headers).get('X-Reauth-Proof')).toBe('generate-proof')
      expect(new Headers(fetchMock.mock.calls[1][1]?.headers).get('Idempotency-Key')).toBe('idem-1')
    } finally {
      unsubscribe()
    }
  })

  it('无导出权限时不渲染生成按钮', () => {
    render(<CsvExportPanel context={{ audience: 'tenant', kind: 'audit' }} onExpired={vi.fn()} />)
    expect(screen.queryByRole('button', { name: '生成 CSV' })).not.toBeInTheDocument()
    expect(screen.getByText('本会话尚未创建导出任务。')).toBeInTheDocument()
  })

  it('刷新恢复列表中的 ready 任务后仍可下载', async () => {
    const ready = { ...baseTask, kind: 'member_directory', status: 'ready' }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async () => response(200, { items: [ready] }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const first = render(<CsvExportPanel context={{ audience: 'platform', kind: 'members' }} canDownload onExpired={vi.fn()} />)
    expect(await screen.findByRole('button', { name: '下载' })).toBeInTheDocument()
    first.unmount()
    render(<CsvExportPanel context={{ audience: 'platform', kind: 'members' }} canDownload onExpired={vi.fn()} />)
    expect(await screen.findByRole('button', { name: '下载' })).toBeInTheDocument()
    expect(fetchMock.mock.calls.filter((call) => String(call[0]) === '/api/platform/exports').length).toBeGreaterThanOrEqual(2)
  })
})
