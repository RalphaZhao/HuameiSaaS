import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { TenantsPage } from '../TenantsPage'
import type { TenantDetail } from '../tenants'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function membersDetail(): TenantDetail {
  return {
    tenant: {
      id: 'tenant-1',
      code: 'TENANT-001',
      name: '新开通租户',
      status: 'pending',
      version: 1,
      legalName: '新开通服务有限公司',
      subjectIdentifier: '91310000NEW001',
      contactName: '张经理',
      contactPhone: '13800000000',
      validFrom: '2026-12-01',
      validUntil: '2027-12-01',
    },
    organizations: [],
    stores: [],
    departments: [],
    members: [{
      id: 'member-1',
      username: 'admin',
      displayName: '首位管理员',
      contact: '13900000000',
      status: 'invited',
      invitation: {
        id: 'invitation-1',
        status: 'pending_delivery',
        expiresAt: '2026-12-15T12:00:00Z',
      },
    }],
    permissions: { canUpdate: true, canChangeStatus: true, canReadMembers: true },

  }
}

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{location.pathname + location.search}</output>
}

async function fillFirstStep(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('租户编码'), 'TENANT-001')
  await user.type(screen.getByLabelText('租户名称'), '新开通租户')
  await user.type(screen.getByLabelText('服务主体'), '新开通服务有限公司')
  await user.type(screen.getByLabelText('主体标识'), '91310000NEW001')
  await user.type(screen.getByLabelText('联系人'), '张经理')
  await user.type(screen.getByLabelText('联系电话'), '13800000000')
  fireEvent.change(screen.getByLabelText('有效期开始'), { target: { value: '2026-12-01' } })
  fireEvent.change(screen.getByLabelText('有效期结束'), { target: { value: '2027-12-01' } })
  await user.click(screen.getByRole('button', { name: '下一步' }))
}

async function fillSecondStep(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('机构编码'), 'ORG-001')
  await user.type(screen.getByLabelText('机构名称'), '初始机构')
  await user.type(screen.getByLabelText('门店编码'), 'STORE-001')
  await user.type(screen.getByLabelText('门店名称'), '初始门店')
  await user.type(screen.getByLabelText('门店地址'), '测试路 1 号')
  await user.type(screen.getByLabelText('资料确认人'), '王确认')
  await user.type(screen.getByLabelText('部门编码'), 'DEPT-001')
  await user.type(screen.getByLabelText('部门名称'), '初始部门')
  await user.click(screen.getByRole('button', { name: '下一步' }))
}

describe('TenantsPage 开通结果', () => {
  it('开通后进入成员页并以中文展示 invited 与 pending_delivery', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input, init) => {
        const url = String(input)
        const method = init?.method ?? 'GET'
        if (url === '/api/platform/capabilities') return response(200, { canOnboardTenants: true })
        if (url.startsWith('/api/platform/tenants?')) {
          return response(200, { items: [], total: 0, page: 1, pageSize: 20 })
        }
        if (url === '/api/platform/tenants' && method === 'POST') {
          return response(201, { tenantId: 'tenant-1', memberId: 'member-1', invitationId: 'invitation-1' })
        }
        if (url === '/api/platform/tenants/tenant-1/workspace') {
          return response(200, {
            account: { id: 'account-1', username: 'operator', displayName: '平台运营' },
            tenant: { id: 'tenant-1', code: 'TENANT-001', name: '新开通租户', status: 'pending' },
            permissions: {
              actions: ['tenant.member.read', 'tenant.member.create'],
              canReadOrganizations: true,
              canManageOrganizations: true,
              canReadStores: true,
              canManageStores: true,
              canReadDepartments: true,
              canManageDepartments: true,
              canReadMembers: true,
              canManageMembers: true,
            },
            visibleScopes: [],
          })
        }
        if (url.startsWith('/api/platform/tenants/tenant-1/members?')) {
          return response(200, {
            items: [{
              id: 'member-1',
              tenantId: 'tenant-1',
              username: 'admin',
              displayName: '首位管理员',
              contact: '13900000000',
              status: 'invited',
              version: 1,
              invitation: {
                id: 'invitation-1',
                status: 'pending_delivery',
                expiresAt: '2026-12-15T12:00:00Z',
                deliveredAt: null,
                deliveryProvider: null,
              },
              scopes: [],
            }],
            total: 1,
            page: 1,
            pageSize: 20,
          })
        }        if (url === '/api/platform/tenants/tenant-1' && method === 'GET') {
          return response(200, membersDetail())
        }
        throw new Error('未预期的请求：' + method + ' ' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    vi.stubGlobal('crypto', {
      randomUUID: vi.fn<() => string>().mockReturnValue('00000000-0000-4000-8000-000000000001'),
    })
    const user = userEvent.setup()

    render(
      <MemoryRouter initialEntries={['/tenants']}>
        <Routes>
          <Route path="/tenants" element={<><TenantsPage onExpired={vi.fn()} /><LocationProbe /></>} />
        </Routes>
      </MemoryRouter>,
    )

    await user.click(await screen.findByRole('button', { name: '开通租户' }))
    await fillFirstStep(user)
    await fillSecondStep(user)
    await user.type(screen.getByLabelText('管理员账号'), 'admin')
    await user.type(screen.getByLabelText('管理员姓名'), '首位管理员')
    await user.type(screen.getByLabelText('管理员联系方式'), '13900000000')
    await user.click(screen.getByRole('button', { name: '确认开通' }))

    await waitFor(() => expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/members?'))).toBe(true))
    const table = await screen.findByRole('table')
    expect(within(table).getByText('待激活')).toBeInTheDocument()
    expect(within(table).getByText('待投递')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: '租户成员' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('location')).toHaveTextContent('/tenants?tenantId=tenant-1&tab=members')
    expect(screen.queryByText('invited')).not.toBeInTheDocument()
    expect(screen.queryByText('pending_delivery')).not.toBeInTheDocument()
  })
})