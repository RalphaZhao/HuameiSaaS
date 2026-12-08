import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { OrganizationMaintenance } from '../OrganizationMaintenance'
import type { Organization } from '../organizations'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const organization: Organization = {
  id: 'organization-1',
  tenantId: 'tenant-1',
  code: 'ORG-001',
  name: '初始机构',
  status: 'active',
  effectiveStatus: 'active',
  version: 1,
}

const scope = { kind: 'platform' as const, tenantId: 'tenant-1' }
const visibleScopes = [{
  id: 'organization-1::', scopeType: 'organization' as const, organizationId: 'organization-1', organizationName: '初始机构',
  storeId: null, storeName: null, departmentId: null, departmentName: null,
}]

describe('OrganizationMaintenance', () => {
  it('无读取权限时不请求机构数据并显示权限态', () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    render(
      <OrganizationMaintenance kind="organizations" scope={scope} visibleScopes={visibleScopes}
        permissions={{ canRead: false, canManage: false }} onExpired={vi.fn()} />,
    )
    expect(screen.getByText('当前账号无权限查看机构。')).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('显示配置与生效状态，版本冲突后可刷新列表', async () => {
    let listCalls = 0
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (_input, init) => {
        if (init?.method === 'PATCH') return response(409, { code: 'VERSION_CONFLICT' })
        listCalls += 1
        return response(200, {
          items: [{ ...organization, version: listCalls, name: listCalls > 1 ? '已刷新机构' : organization.name }],
          total: 1, page: 1, pageSize: 20,
        })
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(
      <OrganizationMaintenance kind="organizations" scope={scope} visibleScopes={visibleScopes}
        permissions={{ canRead: true, canManage: true }} onExpired={vi.fn()} />,
    )

    const table = await screen.findByRole('table')
    expect(table).toHaveTextContent('正常')
    expect(screen.getByRole('button', { name: '新增机构' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: '编辑' }))
    const name = screen.getByLabelText('名称')
    fireEvent.change(name, { target: { value: '本地修改机构' } })
    await user.click(screen.getByRole('button', { name: '保存' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('资料已被其他人更新，请刷新并核对后再提交。')
    await user.click(screen.getByRole('button', { name: '刷新列表' }))
    await waitFor(() => expect(screen.getByLabelText('名称')).toHaveValue('已刷新机构'))
    expect(screen.getByRole('button', { name: '保存' })).toBeInTheDocument()
  })

  it('门店或部门范围管理员只能查看机构，不能新增机构', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, { items: [organization], total: 1, page: 1, pageSize: 20 }))
    vi.stubGlobal('fetch', fetchMock)
    render(
      <OrganizationMaintenance kind="organizations" scope={scope} visibleScopes={visibleScopes}
        permissions={{ canRead: true, canManage: true }} canCreate={false} onExpired={vi.fn()} />,
    )

    await screen.findByRole('table')
    expect(screen.queryByRole('button', { name: '新增机构' })).not.toBeInTheDocument()
    expect(screen.getByText('当前为门店或部门范围，只能查看机构，不能新增机构。')).toBeInTheDocument()
  })
})