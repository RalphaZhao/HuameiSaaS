import { describe, expect, it } from 'vitest'
import { accessError } from '../access'
import { ApiError } from '../auth'
import { b3ErrorMessage } from '../errors'
import { tenantError } from '../tenants'

const b3Codes = [
  'DEPARTMENT_CONFLICT',
  'FORBIDDEN',
  'FORBIDDEN_ORIGIN',
  'IDEMPOTENCY_CONFLICT',
  'INVALID_CREDENTIALS',
  'INVALID_MEMBER_STATUS',
  'INVALID_TRANSITION',
  'INVITATION_DELIVERY_UNAVAILABLE',
  'INVITATION_EXPIRED',
  'INVITATION_INVALID',
  'INVITATION_OUTBOX_KEY_INVALID',
  'INVITATION_OUTBOX_UNAVAILABLE',
  'INVITATION_REQUIRED',
  'INVITATION_REVOKED',
  'INVITATION_USED',
  'LAST_ADMIN_PROTECTED',
  'MEMBER_CONFLICT',
  'ORGANIZATION_CONFLICT',
  'PASSWORD_POLICY',
  'RESOURCE_NOT_FOUND',
  'SCOPE_EXPANSION_DENIED',
  'SERVICE_UNAVAILABLE',
  'SESSION_NOT_FOUND',
  'STORE_CONFLICT',
  'UNAUTHENTICATED',
  'UNSUPPORTED_MEDIA_TYPE',
  'VALIDATION_ERROR',
  'VERSION_CONFLICT',
]

describe('B3 error mappings', () => {
  it.each(b3Codes)('为后端 B3 错误码 %s 提供中文提示', (code) => {
    const message = b3ErrorMessage(code)
    expect(message).toBeTruthy()
    expect(message).not.toBe(code)
    expect(message).not.toContain('_')
  })

  it.each([
    ['MEMBER_CONFLICT', '成员账号已存在'],
    ['DEPARTMENT_CONFLICT', '部门编码已存在'],
    ['INVITATION_REQUIRED', '必须通过邀请激活'],
    ['LAST_ADMIN_PROTECTED', '最后一位有效租户管理员'],
    ['SCOPE_EXPANSION_DENIED', '超出当前账号授权范围'],
    ['INVALID_MEMBER_STATUS', '当前成员状态不允许'],
    ['PASSWORD_POLICY', '至少三类'],
    ['INVITATION_OUTBOX_UNAVAILABLE', '邀请加密配置不可用'],
    ['INVITATION_OUTBOX_KEY_INVALID', '邀请加密配置不可用'],
  ])('将 %s 映射为明确中文提示', (code, message) => {
    expect(tenantError(new ApiError(409, code, 'raw server message'))).toContain(message)
  })

  it('激活流程的密码规则错误显示统一安全要求', () => {
    expect(accessError(new ApiError(422, 'PASSWORD_POLICY', 'raw server message'))).toContain('至少三类')
  })
})