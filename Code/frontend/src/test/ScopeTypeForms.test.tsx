import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MemberManagement } from '../MemberManagement'
import { OrganizationMaintenance } from '../OrganizationMaintenance'
import { clearScopeNameCache, workspaceApi } from '../workspace'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const organizationId = 'organization-1'
const storeId = 'store-1'
const departmentId = 'department-1'
const tenantPermissions = {
  actions: ['tenant.member.create'],
  canReadOrganizations: true,
  canManageOrganizations: true,
  canReadStores: true,
  canManageStores: true,
  canReadDepartments: true,
  canManageDepartments: true,
  canReadMembers: true,
  canManageMembers: true,
}

const tenantScopePayload = {
  account: { id: 'member-admin', username: 'tenant.admin', displayName: '租户管理员' },
  tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
  permissions: tenantPermissions,
  visibleScopes: [{ scopeType: 'tenant', organizationId: null, storeId: null, departmentId: null }],
}

const createdMember = {
  id: 'member-created',
  tenantId: 'tenant-1',
  username: 'new.member',
  displayName: '新成员',
  contact: '13900000000',
  status: 'invited',
  version: 1,
  invitation: {
    id: 'invitation-1', status: 'pending_delivery', expiresAt: null, deliveredAt: null, deliveryProvider: null,
  },
  scopes: [{ scopeType: 'department', organizationId, storeId, departmentId }],
}

function scopeFetchMock() {
  return vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
    async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      if (url === '/api/tenant/workspace') return response(200, tenantScopePayload)
      if (url.startsWith('/api/tenant/roles?')) return response(200, {
        items: [{
          id: 'role-1', code: 'tenant_admin', name: '租户管理员', description: '租户管理', surface: 'tenant_template',
          tenantId: 'tenant-1', tenantName: '测试租户', status: 'active', version: 1,
          actionCodes: ['tenant.member.read'], affectedMemberCount: 1, builtIn: true,
        }, {
          id: 'role-2', code: 'tenant_viewer', name: '租户查看员', description: '自定义查看角色', surface: 'tenant_custom',
          tenantId: 'tenant-1', tenantName: '测试租户', status: 'active', version: 1,
          actionCodes: ['tenant.member.read'], affectedMemberCount: 1, builtIn: false,
        }],
        total: 2, page: 1, pageSize: 100,
        permissions: { canCreate: false, canEdit: false, canDisable: false, canPreview: false },
      })
      if (url.startsWith('/api/tenant/organizations?')) return response(200, {
        items: [{ id: organizationId, tenantId: 'tenant-1', code: 'ORG-001', name: '华东机构', status: 'active', effectiveStatus: 'active', version: 1 }],
        total: 1, page: 1, pageSize: 100,
      })
      if (url.startsWith('/api/tenant/stores?') && method === 'GET') return response(200, {
        items: [{ id: storeId, tenantId: 'tenant-1', organizationId, code: 'STORE-001', name: '上海门店', address: '测试路', confirmedBy: '确认人', status: 'active', effectiveStatus: 'active', version: 1 }],
        total: 1, page: 1, pageSize: 100,
      })
      if (url.startsWith('/api/tenant/departments?') && method === 'GET') return response(200, {
        items: [{ id: departmentId, tenantId: 'tenant-1', organizationId, storeId, code: 'DEPT-001', name: '销售部', scope: 'store', status: 'active', effectiveStatus: 'active', version: 1 }],
        total: 1, page: 1, pageSize: 100,
      })
      if (url.startsWith('/api/tenant/members?') && method === 'GET') return response(200, {
        items: [], total: 0, page: 1, pageSize: 20,
      })
      if (url === '/api/tenant/members' && method === 'POST') return response(201, {
        member: createdMember,
        invitation: createdMember.invitation,
      })
      if (url === '/api/tenant/members/member-created' && method === 'GET') return response(200, createdMember)
      if (url === '/api/tenant/stores' && method === 'POST') return response(201, {
        id: 'store-created', tenantId: 'tenant-1', organizationId, code: 'STORE-NEW', name: '新门店',
        address: '新地址', confirmedBy: '确认人', status: 'active', effectiveStatus: 'active', version: 1,
      })
      if (url === '/api/tenant/departments' && method === 'POST') return response(201, {
        id: 'department-created', tenantId: 'tenant-1', organizationId, storeId, code: 'DEPT-NEW', name: '新部门',
        scope: 'store', status: 'active', effectiveStatus: 'active', version: 1,
      })
      throw new Error('未预期的请求：' + method + ' ' + url)
    },
  )
}

function submittedBody(fetchMock: ReturnType<typeof scopeFetchMock>, path: string): Record<string, unknown> {
  const call = fetchMock.mock.calls.find((entry) => String(entry[0]) === path && entry[1]?.method === 'POST')
  if (!call) throw new Error('未找到提交请求：' + path)
  return JSON.parse(String(call[1]?.body)) as Record<string, unknown>
}

afterEach(() => {
  clearScopeNameCache()
  vi.unstubAllGlobals()
})

describe('tenant scope selectable forms', () => {
  it('tenant scope 管理员创建成员时提交真实组织、门店和部门 ID', async () => {
    const fetchMock = scopeFetchMock()
    vi.stubGlobal('fetch', fetchMock)
    const workspace = await workspaceApi.get()
    const user = userEvent.setup()

    render(<MemberManagement scope={{ kind: 'tenant' }} visibleScopes={workspace.scopeOptions} onExpired={vi.fn()}
      permissions={{ canRead: true, canManage: true, canUpdate: true, canInvite: true, canRenew: true, canChangeStatus: true, canReplaceGrants: true }} />)

    const createButton = await screen.findByRole('button', { name: /创建并邀请成员|正在加载角色/ })
    await waitFor(() => expect(createButton).toBeEnabled())
    await user.click(createButton)
    await user.type(screen.getByLabelText('账号'), 'new.member')
    await user.type(screen.getByLabelText('显示名称'), '新成员')
    await user.type(screen.getByLabelText('联系方式'), '13900000000')
    const roleSelect = screen.getByLabelText('角色')
    expect(within(roleSelect).getByRole('option', { name: /租户管理员/ })).toBeInTheDocument()
    expect(within(roleSelect).getByRole('option', { name: /租户查看员/ })).toBeInTheDocument()
    await user.selectOptions(roleSelect, 'role-1')
    await user.selectOptions(screen.getByLabelText('授权范围'), `department:${organizationId}:${storeId}:${departmentId}`)
    fireEvent.change(screen.getByLabelText('有效期至'), { target: { value: '2027-12-31' } })
    await user.click(screen.getByRole('button', { name: '保存并生成邀请' }))

    await waitFor(() => expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/members' && call[1]?.method === 'POST')).toBe(true))
    expect(submittedBody(fetchMock, '/api/tenant/members')).toMatchObject({
      username: 'new.member', scopeType: 'department', organizationId, storeId, departmentId, roleId: 'role-1', validUntil: '2027-12-31',
    })
  })

  it('tenant scope 管理员新增门店时从真实组织列表提交 organizationId', async () => {
    const fetchMock = scopeFetchMock()
    vi.stubGlobal('fetch', fetchMock)
    const workspace = await workspaceApi.get()
    const user = userEvent.setup()

    render(<OrganizationMaintenance kind="stores" scope={{ kind: 'tenant' }} onExpired={vi.fn()}
      permissions={{ canRead: true, canManage: true }} visibleScopes={workspace.scopeOptions} />)

    await user.click(await screen.findByRole('button', { name: '新增门店' }))
    await user.type(screen.getByLabelText('编码'), 'STORE-NEW')
    await user.type(screen.getByLabelText('名称'), '新门店')
    await user.selectOptions(screen.getByLabelText('所属机构'), organizationId)
    await user.type(screen.getByLabelText('门店地址'), '新地址')
    await user.type(screen.getByLabelText('资料确认人'), '确认人')
    await user.click(screen.getByRole('button', { name: '保存' }))

    await waitFor(() => expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/stores' && call[1]?.method === 'POST')).toBe(true))
    expect(submittedBody(fetchMock, '/api/tenant/stores')).toMatchObject({
      organizationId, code: 'STORE-NEW', name: '新门店', address: '新地址', confirmedBy: '确认人',
    })
  })

  it('tenant scope 管理员新增部门时从真实组织和门店列表提交 ID', async () => {
    const fetchMock = scopeFetchMock()
    vi.stubGlobal('fetch', fetchMock)
    const workspace = await workspaceApi.get()
    const user = userEvent.setup()

    render(<OrganizationMaintenance kind="departments" scope={{ kind: 'tenant' }} onExpired={vi.fn()}
      permissions={{ canRead: true, canManage: true }} visibleScopes={workspace.scopeOptions} />)

    await user.click(await screen.findByRole('button', { name: '新增部门' }))
    await user.type(screen.getByLabelText('编码'), 'DEPT-NEW')
    await user.type(screen.getByLabelText('名称'), '新部门')
    await user.selectOptions(screen.getByLabelText('所属机构'), organizationId)
    await user.selectOptions(screen.getByLabelText('部门归属'), 'store')
    await user.selectOptions(screen.getByLabelText('所属门店'), storeId)
    await user.click(screen.getByRole('button', { name: '保存' }))

    await waitFor(() => expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/departments' && call[1]?.method === 'POST')).toBe(true))
    expect(submittedBody(fetchMock, '/api/tenant/departments')).toMatchObject({
      organizationId, storeId, code: 'DEPT-NEW', name: '新部门', scope: 'store',
    })
  })
})