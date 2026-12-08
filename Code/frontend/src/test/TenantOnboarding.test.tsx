import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { TenantOnboarding } from '../TenantOnboarding'

function jsonResponse(status: number, body: object): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

interface CapturedRequest {
  url: string
  key: string | null
  body: {
    administrator: { displayName: string }
  }
}

function capture(fetchMock: ReturnType<typeof vi.fn>, index: number): CapturedRequest {
  const call = fetchMock.mock.calls[index] as [string, RequestInit]
  return {
    url: call[0],
    key: new Headers(call[1].headers).get('Idempotency-Key'),
    body: JSON.parse(String(call[1].body)) as CapturedRequest['body'],
  }
}

async function fillFirstStep(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('租户编码'), 'TENANT-001')
  await user.type(screen.getByLabelText('租户名称'), '测试租户')
  await user.type(screen.getByLabelText('服务主体'), '测试服务有限公司')
  await user.type(screen.getByLabelText('主体标识'), '91310000TEST001')
  await user.type(screen.getByLabelText('联系人'), '张经理')
  await user.type(screen.getByLabelText('联系电话'), '13800000000')
  fireEvent.change(screen.getByLabelText('有效期开始'), { target: { value: '2026-01-01' } })
  fireEvent.change(screen.getByLabelText('有效期结束'), { target: { value: '2027-01-01' } })
  await user.click(screen.getByRole('button', { name: '下一步' }))
}

async function fillSecondStep(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('机构编码'), 'ORG-001')
  await user.type(screen.getByLabelText('机构名称'), '测试机构')
  await user.type(screen.getByLabelText('门店编码'), 'STORE-001')
  await user.type(screen.getByLabelText('门店名称'), '测试门店')
  await user.type(screen.getByLabelText('门店地址'), '测试路 1 号')
  await user.type(screen.getByLabelText('资料确认人'), '王确认')
  await user.type(screen.getByLabelText('部门编码'), 'DEPT-001')
  await user.type(screen.getByLabelText('部门名称'), '测试部门')
  await user.click(screen.getByRole('button', { name: '下一步' }))
}

describe('TenantOnboarding', () => {
  it('提交中阻止重复请求，失败保留正文，正文变化时更换幂等键', async () => {
    let resolveFirst: (response: Response) => void = () => undefined
    const firstRequest = new Promise<Response>((resolve) => { resolveFirst = resolve })
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockReturnValueOnce(firstRequest)
      .mockResolvedValueOnce(jsonResponse(503, { code: 'SERVICE_UNAVAILABLE' }))
      .mockResolvedValueOnce(jsonResponse(201, {
        tenantId: 'tenant-1',
        memberId: 'member-1',
        invitationId: 'invitation-1',
      }))
    vi.stubGlobal('fetch', fetchMock)
    vi.stubGlobal('crypto', {
      randomUUID: vi.fn<() => string>()
        .mockReturnValueOnce('00000000-0000-4000-8000-000000000001')
        .mockReturnValueOnce('00000000-0000-4000-8000-000000000002'),
    })
    const user = userEvent.setup()
    const onCreated = vi.fn()

    render(<TenantOnboarding onCancel={vi.fn()} onCreated={onCreated} onExpired={vi.fn()} />)
    await fillFirstStep(user)
    await fillSecondStep(user)
    await user.type(screen.getByLabelText('管理员账号'), 'admin')
    await user.type(screen.getByLabelText('管理员姓名'), '李经理')
    await user.type(screen.getByLabelText('管理员联系方式'), '13900000000')

    const submit = screen.getByRole('button', { name: '确认开通' })
    await user.click(submit)
    expect(screen.getByRole('button', { name: '正在开通' })).toBeDisabled()
    fireEvent.submit(submit.closest('form') as HTMLFormElement)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(capture(fetchMock, 0).url).toBe('/api/platform/tenants')

    resolveFirst(jsonResponse(503, { code: 'SERVICE_UNAVAILABLE' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('租户服务暂时不可用，请稍后重试。')
    expect(screen.getByLabelText('管理员姓名')).toHaveValue('李经理')

    await user.click(screen.getByRole('button', { name: '确认开通' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    expect(capture(fetchMock, 1).key).toBe(capture(fetchMock, 0).key)
    expect(capture(fetchMock, 1).body).toEqual(capture(fetchMock, 0).body)

    const displayName = screen.getByLabelText('管理员姓名')
    await user.clear(displayName)
    await user.type(displayName, '赵经理')
    await user.click(screen.getByRole('button', { name: '确认开通' }))
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith('tenant-1'))

    expect(capture(fetchMock, 2).key).not.toBe(capture(fetchMock, 1).key)
    expect(capture(fetchMock, 2).body.administrator.displayName).toBe('赵经理')
  })
})