import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { MemberManagement } from '../MemberManagement'
import type { MemberDetail } from '../members'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const member: MemberDetail = {
  id: 'member-1',
  tenantId: 'tenant-1',
  username: 'member.one',
  displayName: '受邀成员',
  contact: '13900000000',
  status: 'invited',
  version: 1,
  invitation: {
    id: 'invitation-1',
    status: 'pending_delivery',
    expiresAt: '2026-12-20T12:00:00Z',
    deliveredAt: null,
    deliveryProvider: null,
  },
  scopes: [{ scopeType: 'organization', organizationId: 'organization-1', storeId: null, departmentId: null }],
}

const permissions = {
  canRead: true,
  canManage: true,
  canUpdate: true,
  canInvite: true,
  canRenew: true,
  canChangeStatus: true,
  canReplaceGrants: true,
}

describe('MemberManagement', () => {
  it('无读取权限时不请求成员数据并显示权限态', () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    render(
      <MemberManagement scope={{ kind: 'tenant' }} visibleScopes={[]} onExpired={vi.fn()}
        permissions={{ ...permissions, canRead: false }} />,
    )
    expect(screen.getByText('无权限查看租户成员。')).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('展示邀请投递与授权状态，并可读取成员详情', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url.startsWith('/api/tenant/members?')) {
          return response(200, { items: [member], total: 1, page: 1, pageSize: 20 })
        }
        if (url === '/api/tenant/members/member-1') return response(200, member)
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(
      <MemberManagement scope={{ kind: 'tenant' }} onExpired={vi.fn()} permissions={permissions}
        visibleScopes={[{
          id: 'organization-1::', scopeType: 'organization', organizationId: 'organization-1', organizationName: '测试机构',
          storeId: null, storeName: null, departmentId: null, departmentName: null,
        }]} />,
    )

    const table = await screen.findByRole('table')
    expect(within(table).getByText('待激活')).toBeInTheDocument()
    expect(within(table).getByText('待投递')).toBeInTheDocument()
    await user.click(within(table).getByRole('button', { name: '查看详情' }))

    expect(await screen.findByRole('heading', { name: '受邀成员' })).toBeInTheDocument()
    expect(screen.getAllByText('测试机构').length).toBeGreaterThan(0)
    expect(screen.getByText('有效')).toBeInTheDocument()
  })

  it('成员详情中的 tenant scope 显示全租户范围', async () => {
    const tenantMember: MemberDetail = {
      ...member,
      id: 'member-tenant',
      username: 'tenant.admin',
      displayName: '租户管理员',
      scopes: [{ scopeType: 'tenant', organizationId: null, storeId: null, departmentId: null }],
    }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url.startsWith('/api/tenant/members?')) {
          return response(200, { items: [tenantMember], total: 1, page: 1, pageSize: 20 })
        }
        if (url === '/api/tenant/members/member-tenant') return response(200, tenantMember)
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(
      <MemberManagement scope={{ kind: 'tenant' }} onExpired={vi.fn()} permissions={permissions}
        visibleScopes={[]} />,
    )

    const table = await screen.findByRole('table')
    await user.click(within(table).getByRole('button', { name: '查看详情' }))
    expect(await screen.findByText('全租户范围')).toBeInTheDocument()
    expect(screen.queryByText('机构授权范围（名称不可用）')).not.toBeInTheDocument()
    expect(screen.queryByText('organization-1')).not.toBeInTheDocument()
  })
})