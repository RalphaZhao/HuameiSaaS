import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { TenantDetail } from '../TenantDetail'
import type { TenantDetail as TenantDetailData } from '../tenants'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function detail(version: number, legalName: string): TenantDetailData {
  return {
    tenant: {
      id: 'tenant-1',
      code: 'TENANT-001',
      name: '测试租户',
      status: 'active',
      version,
      legalName,
      subjectIdentifier: '91310000TEST001',
      contactName: '张经理',
      contactPhone: '13800000000',
      validFrom: '2026-01-01',
      validUntil: '2027-01-01',
    },
    organizations: [],
    stores: [],
    departments: [],
    members: [],
    permissions: { canUpdate: true, canChangeStatus: false, canReadMembers: true },

  }
}

describe('TenantDetail', () => {
  it('版本冲突时明确提示、保留草稿并支持刷新', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, detail(3, '旧服务主体')))
      .mockResolvedValueOnce(response(409, { code: 'VERSION_CONFLICT' }))
      .mockResolvedValueOnce(response(200, detail(4, '新服务主体')))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    const onUpdated = vi.fn()

    render(
      <TenantDetail
        tenantId="tenant-1"
        tab="service"
        onTabChange={vi.fn()}
        onBack={vi.fn()}
        onExpired={vi.fn()}
      />,
    )

    const legalName = await screen.findByLabelText('服务主体')
    expect(legalName).toHaveValue('旧服务主体')
    fireEvent.change(legalName, { target: { value: '本地未保存主体' } })
    await user.click(screen.getByRole('button', { name: '保存资料' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('资料已被其他人更新，请刷新并核对后再提交。')
    expect(screen.getByLabelText('服务主体')).toHaveValue('本地未保存主体')
    expect(onUpdated).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: '刷新资料' })).toBeInTheDocument()

    const updateCall = fetchMock.mock.calls[1] as [string, RequestInit]
    expect(updateCall[0]).toBe('/api/platform/tenants/tenant-1')
    expect(updateCall[1].method).toBe('PATCH')
    expect(JSON.parse(String(updateCall[1].body))).toMatchObject({ version: 3, legalName: '本地未保存主体' })

    await user.click(screen.getByRole('button', { name: '刷新资料' }))
    await waitFor(() => expect(screen.getByLabelText('服务主体')).toHaveValue('新服务主体'))
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('保存成功后同步详情并保留成功提示', async () => {
    const updated = detail(4, '已保存主体')
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, detail(3, '旧服务主体')))
      .mockResolvedValueOnce(response(200, { tenant: updated.tenant }))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()

    render(
      <TenantDetail
        tenantId="tenant-1"
        tab="service"
        onTabChange={vi.fn()}
        onBack={vi.fn()}
        onExpired={vi.fn()}
      />,
    )

    const legalName = await screen.findByLabelText('服务主体')
    fireEvent.change(legalName, { target: { value: '已保存主体' } })
    await user.click(screen.getByRole('button', { name: '保存资料' }))

    expect(await screen.findByRole('status')).toHaveTextContent('服务资料已更新。')
    expect(screen.getByLabelText('服务主体')).toHaveValue('已保存主体')
    expect(screen.getByText('资料版本 4')).toBeInTheDocument()
  })

  it('无成员读取权限时显示权限态而不是空结果', async () => {
    const data = detail(1, '测试服务主体')
    data.permissions.canReadMembers = false
    data.members = []
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, data))
      .mockResolvedValueOnce(response(200, {
        account: { id: 'account-1', username: 'operator', displayName: '平台运营' },
        tenant: { id: 'tenant-1', code: 'TENANT-001', name: '测试租户', status: 'active' },
        permissions: {
          actions: [],
          canReadOrganizations: true,
          canManageOrganizations: false,
          canReadStores: true,
          canManageStores: false,
          canReadDepartments: true,
          canManageDepartments: false,
          canReadMembers: false,
          canManageMembers: false,
        },
        visibleScopes: [],
      }))
    vi.stubGlobal('fetch', fetchMock)

    render(
      <TenantDetail
        tenantId="tenant-1"
        tab="members"
        onTabChange={vi.fn()}
        onBack={vi.fn()}
        onExpired={vi.fn()}
      />,
    )

    expect(await screen.findByText('无权限查看租户成员。')).toBeInTheDocument()
    expect(screen.queryByText('暂无租户成员。')).not.toBeInTheDocument()
  })

  it('刷新同版本详情时不覆盖本地草稿', async () => {
    let resolveRefresh: (response: Response) => void = () => undefined
    const refresh = new Promise<Response>((resolve) => { resolveRefresh = resolve })
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(response(200, detail(3, '旧服务主体')))
      .mockReturnValueOnce(refresh)
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()

    render(
      <TenantDetail
        tenantId="tenant-1"
        tab="service"
        onTabChange={vi.fn()}
        onBack={vi.fn()}
        onExpired={vi.fn()}
      />,
    )

    const legalName = await screen.findByLabelText('服务主体')
    fireEvent.change(legalName, { target: { value: '本地草稿主体' } })
    await user.click(screen.getByRole('button', { name: '刷新详情' }))
    expect(screen.getByRole('button', { name: '刷新详情' })).toBeDisabled()

    resolveRefresh(response(200, detail(3, '服务端同版本主体')))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.getByRole('button', { name: '刷新详情' })).not.toBeDisabled())
    expect(screen.getByLabelText('服务主体')).toHaveValue('本地草稿主体')
  })
})
