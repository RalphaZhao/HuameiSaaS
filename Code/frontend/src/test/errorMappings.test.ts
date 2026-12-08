import { describe, expect, it } from 'vitest'
import { accessError } from '../access'
import { ApiError } from '../auth'
import { tenantError } from '../tenants'

describe('B3 error mappings', () => {
  it.each([
    ['MEMBER_CONFLICT', '成员账号已存在'],
    ['LAST_ADMIN_PROTECTED', '最后一位有效租户管理员'],
    ['SCOPE_EXPANSION_DENIED', '超出当前账号授权范围'],
    ['INVALID_MEMBER_STATUS', '当前成员状态不允许'],
    ['PASSWORD_POLICY', '12 至 128 个字符'],
    ['ORGANIZATION_CONFLICT', '机构编码已存在'],
    ['STORE_CONFLICT', '门店编码已存在'],
  ])('将 %s 映射为明确中文提示', (code, message) => {
    expect(tenantError(new ApiError(409, code, 'raw server message'))).toContain(message)
  })

  it('激活流程的密码规则错误显示中文安全要求', () => {
    expect(accessError(new ApiError(422, 'PASSWORD_POLICY', 'raw server message'))).toContain('12 至 128 个字符')
  })
})