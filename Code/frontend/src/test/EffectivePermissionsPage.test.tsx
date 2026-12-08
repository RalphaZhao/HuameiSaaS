import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { EffectivePermissionsPage } from '../EffectivePermissionsPage'
import type { SelectableScope } from '../workspace'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const scope: SelectableScope = {
  id: 'department:organization-1:store-1:department-1', scopeType: 'department',
  organizationId: 'organization-1', organizationName: '华东机构', storeId: 'store-1', storeName: '上海门店',
  departmentId: 'department-1', departmentName: '销售部',
}

describe('EffectivePermissionsPage', () => {
  it('显示允许结果、原因、角色版本、authEpoch 和范围链', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input, init) => {
        const url = String(input)
        if (url.startsWith('/api/tenant/members?')) return response(200, {
          items: [{
            id: 'member-1', tenantId: 'tenant-1', username: 'member.one', displayName: '成员一', contact: '13900000000',
            status: 'active', version: 1, invitation: null, scopes: [],
          }], total: 1, page: 1, pageSize: 100,
        })
        if (url === '/api/access/actions?surface=tenant') return response(200, {
          items: [{ code: 'tenant.member.read', name: '查看成员', description: '读取成员', risk: 'low', surface: 'tenant_custom', highRisk: false }],
        })
        if (url === '/api/tenant/effective-permissions/check' && init?.method === 'POST') return response(200, {
          allowed: true, reasons: ['角色授权有效', '范围链匹配'], deniedReasons: [], authEpoch: 9,
          roleVersions: [{ roleId: 'role-1', roleName: '租户管理员', version: 3 }],
          scopeChain: { valid: true, message: '机构、门店、部门归属一致' },
        })
        throw new Error('未预期的请求：' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<EffectivePermissionsPage scope={{ kind: 'tenant' }} scopeOptions={[scope]} onExpired={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: '检查有效权限' }))
    expect(await screen.findByText('允许')).toBeInTheDocument()
    expect(screen.getByText('角色授权有效')).toBeInTheDocument()
    expect(screen.getByText('租户管理员 · v3')).toBeInTheDocument()
    expect(screen.getByText('认证纪元 authEpoch：9')).toBeInTheDocument()
    expect(screen.getByText(/机构、门店、部门归属一致/)).toBeInTheDocument()
    expect(screen.getByText('无拒绝原因。')).toBeInTheDocument()
    await waitFor(() => expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/tenant/effective-permissions/check')).toBe(true))
  })
})