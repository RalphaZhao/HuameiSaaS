import { describe, expect, it } from 'vitest'
import { accessError } from '../access'
import { ApiError } from '../auth'
import { b3ErrorMessage } from '../errors'
import { tenantError } from '../tenants'

const b3Codes = [
  'AUTH_EPOCH_STALE',
  'BUILT_IN_ROLE_PROTECTED',
  'DUPLICATE_GRANT',
  'DUPLICATE_ROLE_BINDING',
  'INVALID_GRANT_PERIOD',
  'LAST_PLATFORM_ADMIN_PROTECTED',
  'PREVIEW_TOKEN_USED',
  'ACCOUNT_CONFLICT',
  'ACTION_NOT_FOUND',
  'GRANT_NOT_FOUND',
  'GRANT_REVISION_CONFLICT',
  'INVALID_GRANT_STATUS',
  'PREVIEW_EXPIRED',
  'PREVIEW_REQUIRED',
  'PREVIEW_TOKEN_EXPIRED',
  'PREVIEW_TOKEN_INVALID',
  'ROLE_CONFLICT',
  'ROLE_VERSION_CONFLICT',
  'SCOPE_CHAIN_INVALID',
  'DEPARTMENT_CONFLICT',
  'FORBIDDEN',
  'FORBIDDEN_ORIGIN',
  'IDEMPOTENCY_CONFLICT',
  'IDEMPOTENCY_REQUIRED',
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
  'REAUTH_REQUIRED',
  'REAUTH_CHALLENGE_EXPIRED',
  'REAUTH_PROOF_EXPIRED',
  'REAUTH_PROOF_INVALID',
  'REAUTH_INVALID_PROOF',
  'REAUTH_PROOF_USED',
  'REAUTH_PROOF_STALE',
  'REAUTH_SURFACE_REQUIRED',
  'REAUTH_INVALID_PROOF',
  'REAUTH_REPLAYED',
  'REAUTH_ATTEMPTS_EXCEEDED',
  'REAUTH_INVALID_CREDENTIALS',
  'REAUTH_INVALID_PASSWORD',
  'REAUTH_CHALLENGE_USED',
  'SECURITY_POLICY_CONFLICT',
  'POLICY_VERSION_CONFLICT',
  'SECURITY_POLICY_VERSION_CONFLICT',
  'RECOVERY_DISABLED',
  'RECOVERY_RATE_LIMITED',
  'RESET_TOKEN_EXPIRED',
  'RESET_TOKEN_USED',
  'INVALID_RESET_TOKEN',
  'RECOVERY_TOKEN_EXPIRED',
  'RECOVERY_TOKEN_USED',
  'RECOVERY_TOKEN_INVALID',
  'RECOVERY_TOKEN_REVOKED',
  'RECOVERY_DELIVERY_INVALID',
  'EXPORT_NOT_READY',
  'EXPORT_EXPIRED',
  'EXPORT_REVOKED',
  'EXPORT_ALREADY_DOWNLOADED',
  'EXPORT_DOWNLOAD_LIMIT',
  'EXPORT_FORBIDDEN',
  'EXPORT_PERMISSION_REVOKED',
  'EXPORT_TASK_NOT_FOUND',
  'EXPORT_JOB_NOT_FOUND',
  'EXPORT_JOB_EXPIRED',
  'EXPORT_JOB_REVOKED',
  'EXPORT_DOWNLOAD_FORBIDDEN',
  'EXPORT_UNAVAILABLE',
  'EXPORT_NOT_DOWNLOADABLE',
  'EXPORT_INTEGRITY_FAILED',
  'IDEMPOTENCY_IN_PROGRESS',
  'SESSION_ALREADY_REVOKED',
  'SESSION_REVOKE_FORBIDDEN',
  'CURRENT_SESSION_REVOKED',
  'AUDIT_NOT_FOUND',
  'AUDIT_FORBIDDEN',
  'AUDIT_SNAPSHOT_UNAVAILABLE',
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

  it('AUTH_EPOCH_STALE 和预览过期使用明确中文提示', () => {
    expect(tenantError(new ApiError(401, 'AUTH_EPOCH_STALE', 'stale'))).toContain('重新登录')
    expect(tenantError(new ApiError(428, 'PREVIEW_REQUIRED', 'preview'))).toContain('差异预览')
    expect(tenantError(new ApiError(409, 'GRANT_REVISION_CONFLICT', 'conflict'))).toContain('刷新')
  })

  it('激活流程的密码规则错误显示统一安全要求', () => {
    expect(accessError(new ApiError(422, 'PASSWORD_POLICY', 'raw server message'))).toContain('至少三类')
  })

  it('复核证明失效与导出服务不可用使用明确中文提示', () => {
    expect(tenantError(new ApiError(409, 'REAUTH_PROOF_INVALID', 'invalid'))).toContain('身份复核证明无效')
    expect(accessError(new ApiError(503, 'EXPORT_UNAVAILABLE', 'unavailable'))).toContain('导出服务暂时不可用')
  })
})
