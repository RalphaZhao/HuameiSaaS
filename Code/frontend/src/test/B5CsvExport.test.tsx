import { render, screen } from '@testing-library/react'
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
  it('过期和撤销任务不提供下载，权限丢失时不显示生成按钮', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(200, {
      items: [
        { ...baseTask, status: 'expired' },
        { ...baseTask, id: 'export-2', status: 'revoked' },
      ],
      permissions: { canGenerate: false, canDownload: false, canRevoke: false },
    })))
    render(<CsvExportPanel context={{ audience: 'tenant', kind: 'audit' }} onExpired={vi.fn()} />)

    expect(await screen.findByText('已过期')).toBeInTheDocument()
    expect(screen.getByText('已撤销')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '下载' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '生成 CSV' })).not.toBeInTheDocument()
  })

  it('下载 428 时获取证明并重试原请求，不渲染私有路径', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(428, { code: 'REAUTH_REQUIRED', message: '下载需要复核' }))
      .mockResolvedValueOnce(new Response(new Blob(['id,name\n1,成员甲'], { type: 'text/csv' }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const unsubscribe = subscribeReauth(async () => 'download-proof')
    try {
      const blob = await exportApi.download({ audience: 'tenant', kind: 'audit' }, 'export-1')
      expect(blob).toBeInstanceOf(Blob)
      expect(fetchMock.mock.calls[0][0]).toBe('/api/tenant/audit-logs/exports/export-1/download')
      expect(new Headers(fetchMock.mock.calls[1][1]?.headers).get('X-Reauth-Proof')).toBe('download-proof')
    } finally {
      unsubscribe()
    }
  })

  it('生成任务发送复核证明并保留可重试状态', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(428, { code: 'REAUTH_REQUIRED', message: '生成需要复核' }))
      .mockResolvedValueOnce(response(202, { ...baseTask, status: 'pending' }))
    vi.stubGlobal('fetch', fetchMock)
    const unsubscribe = subscribeReauth(async () => 'generate-proof')
    try {
      const task = await exportApi.create({ audience: 'platform', kind: 'members', tenantId: 'tenant-1' })
      expect(task.status).toBe('pending')
      expect(new Headers(fetchMock.mock.calls[1][1]?.headers).get('X-Reauth-Proof')).toBe('generate-proof')
    } finally {
      unsubscribe()
    }
  })
})
