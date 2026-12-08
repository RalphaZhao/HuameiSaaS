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
  id: 'role-1', code: 'platform_admin', name: '平台管理员', description: '平台管理', surface: 'platform',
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
        if (url.startsWith('/api/platform/roles?')) return response(200, roleList())
        if (url === '/api/platform/actions') return response(200, { items: [lowAction, highAction] })
        if (url === '/api/platform/roles/role-1/preview') return response(200, {
          previewToken: 'preview-token-1', expiresAt: '2026-12-10T00:00:00Z', roleVersion: 3, nextVersion: 4,
          affectedMemberCount: 2, addedActions: [highAction], removedActions: [lowAction], addedHighRiskActions: [highAction],
        })
        if (url === '/api/platform/roles/role-1' && init?.method === 'PATCH') return response(200, {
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

    await waitFor(() => expect(fetchMock.mock.calls.some((call) => String(call[0]) === '/api/platform/roles/role-1' && call[1]?.method === 'PATCH')).toBe(true))
    const call = fetchMock.mock.calls.find((entry) => String(entry[0]) === '/api/platform/roles/role-1' && entry[1]?.method === 'PATCH')!
    expect(JSON.parse(String(call[1]?.body))).toMatchObject({ version: 3, previewToken: 'preview-token-1', actionCodes: [highAction.code] })
  })
})