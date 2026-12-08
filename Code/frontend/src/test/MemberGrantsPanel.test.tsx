import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { MemberGrantsPanel } from '../MemberGrantsPanel'
import type { GrantBundle, MemberGrant, Role } from '../governance'
import type { VisibleScope } from '../workspace'

function response(status: number, body: object): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const role: Role = {
  id: 'role-1', code: 'tenant_admin', name: '租户管理员', description: '', surface: 'tenant_custom',
  tenantId: 'tenant-1', tenantName: '测试租户', status: 'active', version: 2, actionCodes: ['tenant.member.read'],
  affectedMemberCount: 1, builtIn: false,
}
const scopes: VisibleScope[] = [{
  id: 'organization:organization-1:-:-', scopeType: 'organization', organizationId: 'organization-1',
  organizationName: '华东机构', storeId: null, storeName: null, departmentId: null, departmentName: null,
}, {
  id: 'tenant', scopeType: 'tenant', organizationId: null, organizationName: '全租户',
  storeId: null, storeName: null, departmentId: null, departmentName: null,
}]
const statuses = ['pending', 'effective', 'expired', 'revoked'] as const
const grants: MemberGrant[] = statuses.map((status, index) => ({
  id: `grant-${index + 1}`, memberId: 'member-1', role: { id: role.id, code: role.code, name: role.name, surface: role.surface, version: role.version },
  scopeType: 'organization', organizationId: 'organization-1', storeId: null, departmentId: null,
  startsAt: '2026-12-01T00:00:00Z', endsAt: '2027-12-01T00:00:00Z', basis: `依据 ${index + 1}`,
  status, revokeReason: status === 'revoked' ? '岗位调整' : null, version: 1,
}))
const bundle: GrantBundle = {
  memberId: 'member-1', grantRevision: 5, grants,
  permissions: { canAppend: true, canReplace: true, canRevoke: true, canCheckEffective: true },
}

describe('MemberGrantsPanel', () => {
  it('展示四种授权状态并完成追加、替换、按份撤销和全部撤销', async () => {
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
      async (input, init) => {
        const url = String(input)
        const method = init?.method ?? 'GET'
        if (method === 'GET') return response(200, bundle)
        if (method === 'POST' || method === 'PUT') return response(200, { ...bundle, grantRevision: bundle.grantRevision + 1 })
        if (method === 'DELETE') return response(200, { ...bundle, grantRevision: bundle.grantRevision + 1 })
        throw new Error('未预期的请求：' + method + ' ' + url)
      },
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    render(<MemberGrantsPanel scope={{ kind: 'tenant' }} memberId="member-1" roles={[role]} scopeOptions={scopes} onExpired={vi.fn()} />)

    expect(await screen.findByText('待生效')).toBeInTheDocument()
    expect(screen.getByText('有效')).toBeInTheDocument()
    expect(screen.getByText('已过期')).toBeInTheDocument()
    expect(screen.getByText('已撤销')).toBeInTheDocument()

    const appendForm = screen.getByRole('heading', { name: '新增定时授权' }).closest('form') as HTMLFormElement
    const append = within(appendForm)
    await user.type(append.getByLabelText('授权依据'), '新增依据')
    fireEvent.change(append.getByLabelText('开始时间'), { target: { value: '2027-01-01T00:00' } })
    fireEvent.change(append.getByLabelText('结束时间'), { target: { value: '2027-06-01T00:00' } })
    await user.click(append.getByRole('button', { name: '追加一份' }))
    await waitFor(() => expect(fetchMock.mock.calls.some((call) => call[1]?.method === 'POST')).toBe(true))
    const appendCall = fetchMock.mock.calls.find((call) => call[1]?.method === 'POST')!
    expect(new Headers(appendCall[1]?.headers).get('Idempotency-Key')).toMatch(/^[0-9a-f-]{36}$/)
    const appendBody = JSON.parse(String(appendCall[1]?.body)) as Record<string, unknown>
    expect(appendBody).toMatchObject({
      grantRevision: 5, roleId: 'role-1', scopeType: 'organization', organizationId: 'organization-1', basis: '新增依据',
    })
    expect(String(appendBody.startsAt)).toMatch(/Z$/)
    expect(String(appendBody.endsAt)).toMatch(/Z$/)

    const replaceForm = screen.getByRole('heading', { name: '替换全部授权草稿' }).closest('form') as HTMLFormElement
    const replace = within(replaceForm)
    await user.type(replace.getByLabelText('替换依据'), '替换依据')
    await user.selectOptions(replace.getByLabelText('授权范围'), 'tenant')
    await user.click(replace.getByRole('button', { name: '替换全部授权' }))
    await waitFor(() => expect(fetchMock.mock.calls.some((call) => call[1]?.method === 'PUT')).toBe(true))
    const replaceCall = fetchMock.mock.calls.find((call) => call[1]?.method === 'PUT')!
    expect(JSON.parse(String(replaceCall[1]?.body))).toMatchObject({ basis: '替换依据', grants: [{ roleId: 'role-1', scopeType: 'tenant', organizationId: null, storeId: null, departmentId: null }] })

    await user.click(screen.getAllByRole('button', { name: '按份撤销' })[0])
    await user.type(screen.getByLabelText('撤销原因'), '单份撤销')
    await user.click(screen.getByRole('button', { name: '确认撤销' }))
    await waitFor(() => expect(fetchMock.mock.calls.some((call) => call[1]?.method === 'DELETE' && String(call[0]).includes('/grant-'))).toBe(true))

    await user.type(screen.getByLabelText('撤销原因'), '全部撤销')
    await user.click(screen.getByRole('button', { name: '撤销全部授权' }))
    await waitFor(() => expect(fetchMock.mock.calls.filter((call) => call[1]?.method === 'DELETE').length).toBe(2))
  })
})