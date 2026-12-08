import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { auditApi } from '../audit'
import { AuditPage } from '../AuditPage'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const item = {
  id: 'audit-1', happenedAt: '2026-01-01T00:00:00Z', action: 'tenant.member.status',
  outcome: 'success', actorName: '平台运营', actorType: 'platform', targetType: 'member',
  targetId: 'member-1', targetName: '成员甲', requestId: 'request-1', snapshotStatus: 'missing', policyVersion: 2,
}

afterEach(() => vi.unstubAllGlobals())

describe('B5 操作记录', () => {
  it('缺失快照时明确提示，不伪造 before/after 值', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, {
        items: [item], total: 1, page: 1, pageSize: 20,
        permissions: { canRead: true, canExport: false },
      }))
      .mockResolvedValueOnce(response(200, {
        ...item, beforeValues: null, afterValues: null, fullSnapshot: null,
        roleVersions: [{ roleId: 'role-1', roleName: '租户管理员', version: 3 }],
        authorizationSnapshot: { scopeType: 'tenant' }, reason: '状态纠错',
      }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<AuditPage audience="tenant" onExpired={vi.fn()} />)

    expect(await screen.findByText('tenant.member.status')).toBeInTheDocument()
    expect(fetchMock.mock.calls[0][0]).toMatch(/^\/api\/tenant\/audit-events\?/)
    expect(screen.getByText('历史快照缺失')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '详情' }))
    expect(await screen.findByText('该历史记录未采集字段快照，无法展示修改前后的值。')).toBeInTheDocument()
    expect(screen.getAllByText('角色动作版本')).toHaveLength(2)
    expect(screen.getByText('授权范围快照')).toBeInTheDocument()
    expect(screen.queryByText('修改前字段值')).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'CSV 导出' })).not.toBeInTheDocument()
  })

  it('无读取权限时显示权限态而不是空结果', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(200, {
      items: [], total: 0, page: 1, pageSize: 20,
      permissions: { canRead: false, canExport: true },
    })))
    render(<AuditPage audience="platform" onExpired={vi.fn()} />)
    expect(await screen.findByText('当前账号无权限查看操作记录。')).toBeInTheDocument()
    expect(screen.queryByText('暂无符合条件的操作记录。')).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'CSV 导出' })).not.toBeInTheDocument()
  })

  it('使用真实审计路径与角色/策略版本参数', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValue(response(200, {
        items: [], total: 0, page: 1, pageSize: 20,
      }))
    vi.stubGlobal('fetch', fetchMock)
    await auditApi.list('platform', {
      from: '2026-01-01T00:00:00Z', to: '2026-01-02T00:00:00Z', action: 'role.update',
      outcome: 'rejected', actor: 'operator', target: 'member-1', snapshotStatus: 'complete',
      roleVersion: '7', policyVersion: '9', page: 1, pageSize: 20,
    })
    const url = String(fetchMock.mock.calls[0][0])
    expect(url).toContain('/api/platform/audit-events?')
    expect(url).toContain('startAt=2026-01-01T00%3A00%3A00Z')
    expect(url).toContain('endAt=2026-01-02T00%3A00%3A00Z')
    expect(url).toContain('from=2026-01-01T00%3A00%3A00Z')
    expect(url).toContain('to=2026-01-02T00%3A00%3A00Z')
    expect(url).toContain('roleVersion=7')
    expect(url).toContain('policyVersion=9')
    expect(url).toContain('outcome=rejected')
  })

  it('保留 rejected，未知结果不归为成功', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(200, {
      items: [
        { ...item, id: 'audit-rejected', outcome: 'rejected' },
        { ...item, id: 'audit-unknown', outcome: 'future_outcome' },
      ],
      total: 2, page: 1, pageSize: 20,
    })))
    const result = await auditApi.list('tenant', {
      from: '', to: '', action: '', outcome: '', actor: '', target: '',
      snapshotStatus: '', roleVersion: '', policyVersion: '', page: 1, pageSize: 20,
    })
    expect(result.items.map((record) => record.outcome)).toEqual(['rejected', 'unknown'])
  })
})
