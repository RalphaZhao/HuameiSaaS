import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { OverviewPage } from '../OverviewPage'
import type { TenantWorkspace } from '../workspace'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const workspace: TenantWorkspace = {
  account: { id: 'member-1', username: 'member.one', displayName: '租户成员' },
  tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
  permissions: {
    actions: ['tenant.organization.manage', 'tenant.member.read'],
    canReadOrganizations: true,
    canManageOrganizations: true,
    canReadStores: true,
    canManageStores: false,
    canReadDepartments: true,
    canManageDepartments: false,
    canReadMembers: true,
    canManageMembers: false,
  },
  visibleScopes: [],
  scopeOptions: [],
}

describe('OverviewPage', () => {
  it('展示租户范围统计、身份、授权与快捷入口', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, {
        tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
        organizations: 2, stores: 3, departments: 4, members: 5,
      }))
    vi.stubGlobal('fetch', fetchMock)

    render(
      <MemoryRouter>
        <OverviewPage audience="tenant" account={workspace.account} workspace={workspace}
          quickLinks={[{ path: '/tenant/members', title: '成员与账号', name: 'tenant-members' }]} onExpired={vi.fn()} />
      </MemoryRouter>,
    )

    expect(await screen.findByText('测试租户（TENANT-001）')).toBeInTheDocument()
    expect(screen.getByText('机构').closest('.overview-stat')).toHaveTextContent('2')
    expect(screen.getByText('成员').closest('.overview-stat')).toHaveTextContent('5')
    expect(screen.getByText('维护机构')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '成员与账号' })).toHaveAttribute('href', '/tenant/members')
    const call = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(call[0]).toBe('/api/tenant/overview')
  })
})