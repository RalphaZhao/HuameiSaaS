import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiRequest, subscribeAuthEpochStale } from '../auth'

function staleResponse(): Response {
  return new Response(JSON.stringify({ code: 'AUTH_EPOCH_STALE', message: 'stale' }), {
    status: 401,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('AUTH_EPOCH_STALE routing', () => {
  it('按请求路径只通知对应的后台入口', async () => {
    const staleDomains: string[] = []
    const unsubscribe = subscribeAuthEpochStale((domain) => staleDomains.push(domain))
    const fetchMock = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(staleResponse())
      .mockResolvedValueOnce(staleResponse())
    vi.stubGlobal('fetch', fetchMock)

    await expect(apiRequest('/platform/accounts')).rejects.toMatchObject({ code: 'AUTH_EPOCH_STALE' })
    await expect(apiRequest('/tenant/members/member-1/grants')).rejects.toMatchObject({ code: 'AUTH_EPOCH_STALE' })

    expect(staleDomains).toEqual(['platform', 'tenant'])
    unsubscribe()
  })
})