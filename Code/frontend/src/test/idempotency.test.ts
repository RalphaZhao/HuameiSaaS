import { describe, expect, it, vi } from 'vitest'
import { IdempotencyKeys } from '../idempotency'

describe('IdempotencyKeys', () => {
  it('同一正文在不同成员或授权记录下生成不同的幂等键', () => {
    vi.stubGlobal('crypto', {
      randomUUID: vi.fn<() => string>()
        .mockReturnValueOnce('00000000-0000-4000-8000-000000000001')
        .mockReturnValueOnce('00000000-0000-4000-8000-000000000002')
        .mockReturnValueOnce('00000000-0000-4000-8000-000000000003')
        .mockReturnValueOnce('00000000-0000-4000-8000-000000000004'),
    })
    const keys = new IdempotencyKeys()
    const body = { roleId: 'role-1', scopeType: 'tenant', basis: '同样正文' }
    const memberOne = keys.keyFor({ operation: 'grant.append', memberId: 'member-1' }, body)
    const memberTwo = keys.keyFor({ operation: 'grant.append', memberId: 'member-2' }, body)
    const grantOne = keys.keyFor({ operation: 'grant.revoke', memberId: 'member-1', grantId: 'grant-1' }, body)
    const grantTwo = keys.keyFor({ operation: 'grant.revoke', memberId: 'member-1', grantId: 'grant-2' }, body)

    expect(memberOne).not.toBe(memberTwo)
    expect(grantOne).not.toBe(grantTwo)
    expect(keys.keyFor({ operation: 'grant.append', memberId: 'member-1' }, body)).toBe(memberOne)
  })
})