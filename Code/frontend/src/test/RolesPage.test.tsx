import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { RolesPage } from '../RolesPage'
import type { PermissionAction, Role } from '../governance'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const lowAction: PermissionAction = {
  code: 'platform.account.read', name: '查看平台账号', description: '读取账号', risk: 'low', surface: 'platform', highRisk: false,
}
const highAction: PermissionAction = {
  code: 'platform.role.manage', name: '管理平台角色', description: '修改角色', risk: 'high', surface: 'platform', highRisk: true,
}
const role: Role = {
  id: 'role-1', code: 'platform_operator', name: '平台运营角色', description: '平台管理', surface: 'platform',
  tenantId: null, tenantName: null, status: 'active', version: 3, actionCodes: [lowAction.code],
  affectedMemberCount: 2, builtIn: false,
}

function roleList() {
  return {
    items: [role], total: 1, page: 1, pageSize: 20,
    permissions: { canCreate: true, canEdit: true, canDisable: true, canPreview: true },
  }
}

describe('RolesPage', () => {
  it('保存前必须预览，并显示新增、移除、高风险与版本变化', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input, init) => {
        const url = String(input)
        if (url.startsWith('/api/access/roles?')) return response(200, roleList())
        if (url === '/api/access/actions?surface=platform') return response(200, { items: [lowAction, highAction] })
        if (url === '/api/access/roles/revision-preview') return response(200, {
          previewToken: 'preview-token-1', expiresAt: '2026-12-10T00:00:00Z', roleVersion: 3, nextVersion: 4,
          affectedMemberCount: 2, addedActions: [highAction], removedActions: [lowAction], addedHighRiskActions: [highAction],
        })
        if (url === '/api/access/roles/role-1' && init?.method === 'PUT') return response(200, {
          ...role, version: 4, actionCodes: [highAction.code],
        })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<RolesPage onExpired={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: '编辑' }))
    const save = screen.getByRole('button', { name: '保存角色' })
    expect(save).toBeDisabled()
    await user.click(screen.getByLabelText(/管理平台角色/))
    await user.click(screen.getByLabelText(/查看平台账号/))
    await user.click(screen.getByRole('button', { name: '打开差异预览' }))

    expect(await screen.findByText('差异预览')).toBeInTheDocument()
    expect(screen.getByText(/版本 3 → 4/)).toBeInTheDocument()
    expect(screen.getByText('新增高风险动作')).toBeInTheDocument()
    expect(screen.getAllByText(/管理平台角色/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/查看平台账号/).length).toBeGreaterThan(0)
    expect(save).toBeEnabled()
    await user.click(save)

    await waitFor(() => expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/access/roles/role-1' && call[1]?.method === 'PUT')).toBe(true))
    const call = fetchMock.mock.calls.find((entry) => String(entry[0]) === '/api/access/roles/role-1' && entry[1]?.method === 'PUT')!
    expect(new Headers(call[1]?.headers).get('Idempotency-Key')).toBeNull()
    expect(JSON.parse(String(call[1]?.body))).toMatchObject({ version: 3, previewToken: 'preview-token-1', actionCodes: [highAction.code] })
  })

  it('内置管理员角色隐藏编辑和停用入口并展示保护说明', async () => {
    const builtIn = { ...role, code: 'platform_admin', name: '平台管理员', builtIn: true }
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url.startsWith('/api/access/roles?')) return response(200, {
          ...roleList(), items: [builtIn],
        })
        if (url === '/api/access/actions?surface=platform') return response(200, { items: [lowAction] })
        if (url === '/api/access/roles/role-1') return response(200, builtIn)
        if (url === '/api/access/roles/role-1/members') return response(200, { items: [{
          id: 'member-1', memberId: null, accountId: 'account-1', subjectType: 'platform_account',
          username: 'platform.one', displayName: '平台成员', status: 'active', authEpoch: 4, roleVersion: 2,
        }] })
        if (url === '/api/access/roles/role-1/versions') return response(200, { items: [{
          roleId: 'role-1', version: 2, surface: 'platform', code: 'platform_admin', name: '平台管理员',
          description: '平台管理', status: 'active', actionCodes: [lowAction.code], createdAt: '2026-12-01T00:00:00Z',
        }] })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<RolesPage onExpired={vi.fn()} />)

    await screen.findByText('平台管理员')
    expect(screen.queryByRole('button', { name: '编辑' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '查看详情' }))
    expect(await screen.findByText('内置管理员角色受保护，不能编辑或停用。')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '停用角色' })).not.toBeInTheDocument()
    expect(screen.getByText('平台成员')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '版本历史' })).toBeInTheDocument()
  })

  it('租户角色页只使用明确租户角色和动作接口', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url.startsWith('/api/tenant/roles?')) return response(200, roleList())
        if (url === '/api/tenant/actions') return response(200, { items: [lowAction] })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<RolesPage context="tenant" tenantId="tenant-1" onExpired={vi.fn()} />)

    await screen.findByText('平台运营角色')
    const roleListCall = fetchMock.mock.calls.find((call) => String(call[0]).startsWith('/api/tenant/roles?'))
    expect(String(roleListCall?.[0]).startsWith('/api/tenant/roles?')).toBe(true)
    expect(String(roleListCall?.[0])).toContain('surface=tenant_custom')
    await user.click(screen.getByRole('tab', { name: '租户模板' }))
    await waitFor(() => expect(fetchMock.mock.calls.some((call) =>
      String(call[0]).startsWith('/api/tenant/roles?') && String(call[0]).includes('surface=tenant_template'))).toBe(true))
    expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/actions')).toBe(true)
  })

  it('租户模板和专属角色没有 tenantId 时不查询', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input) => {
        const url = String(input)
        if (url.startsWith('/api/access/roles?')) return response(200, roleList())
        if (url === '/api/access/actions?surface=platform' || url === '/api/access/actions?surface=tenant') {
          return response(200, { items: [lowAction] })
        }
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<RolesPage onExpired={vi.fn()} />)

    await screen.findByText('平台运营角色')
    await user.click(screen.getByRole('tab', { name: '租户模板' }))
    expect(await screen.findByText('租户模板和租户专属角色必须先指定租户。')).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('surface=tenant_template'))).toBe(false)
  })
})