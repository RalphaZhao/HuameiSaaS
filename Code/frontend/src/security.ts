import { apiRequest, type ReauthRequestContext, type Session } from './auth'
import type { Account } from './auth'

export type AdminReviewMode = 'off' | 'required'
export type GovernanceAudience = 'platform' | 'tenant'

export interface SecurityPolicy {
  idleTimeoutMinutes: number
  absoluteTimeoutMinutes: number
  abnormalThreshold: number
  abnormalWindowMinutes: number
  lockoutMinutes: number
  adminReviewMode: AdminReviewMode
  reauthMethod: 'password'
  reauthTtlSeconds: number
  recoveryTtlSeconds: number
  reauthMaxAttempts: number
  recoveryEnabled: boolean
  version: number
  id?: string
  scopeKind?: GovernanceAudience
  tenantId?: string | null
  updatedBy?: string | null
  updatedAt?: string
}

export interface SecurityPolicyPermissions {
  canRead: boolean
  canEdit: boolean
}

export interface SecurityPolicyResponse {
  policy: SecurityPolicy
  permissions: SecurityPolicyPermissions
  permissionEnvelope: boolean
}

export type SecurityPolicyInput = Omit<SecurityPolicy, 'version' | 'id' | 'scopeKind' | 'tenantId' | 'updatedBy' | 'updatedAt'> & { version: number }

type PolicyWire = Record<string, unknown>

export function securityBase(audience: GovernanceAudience): string {
  return audience === 'tenant' ? '/tenant/security' : '/platform/security'
}

export const securityPolicyApi = {
  get: async (audience: GovernanceAudience, signal?: AbortSignal): Promise<SecurityPolicyResponse> => {
    const data = await apiRequest<unknown>(securityBase(audience) + '/policy', { signal })
    return normalizePolicyResponse(data)
  },
  update: async (audience: GovernanceAudience, input: SecurityPolicyInput): Promise<SecurityPolicyResponse> => {
    const data = await write<unknown>(securityBase(audience) + '/policy', 'PUT', policyPayload(input))
    return normalizePolicyResponse(data)
  },
}

export interface RecoveryRequest {
  accepted: boolean
  recoveryEnabled?: boolean
  message?: string
}

export interface RecoveryCapabilities {
  enabled: boolean
  provider: 'manual' | 'disabled'
  tokenTtlSeconds: number
}

export const recoveryApi = {
  request: (audience: GovernanceAudience, tenantCode: string, username: string) =>
    write<RecoveryRequest>('/auth/recovery/requests', 'POST', audience === 'tenant'
      ? { scope: 'tenant', tenantCode, username }
      : { scope: 'platform', username }),
  reset: (_audience: GovernanceAudience, token: string, newPassword: string) =>
    write<void>('/auth/recovery/complete', 'POST', { token, newPassword }),
  capabilities: (audience: GovernanceAudience, tenantCode = '', signal?: AbortSignal) => {
    const query = new URLSearchParams()
    if (audience === 'tenant' && tenantCode.trim()) query.set('tenantCode', tenantCode.trim())
    const suffix = query.toString() ? '?' + query.toString() : ''
    return apiRequest<RecoveryCapabilities>('/auth/recovery/capabilities' + suffix, { signal })
  },
}

export interface ReauthChallenge {
  challengeId: string
  expiresAt: string
  proofExpiresAt?: string
  maxAttempts: number
  status?: 'pending' | 'verified' | 'used' | 'expired' | 'failed'
}

export interface ReauthProof {
  proof: string
  expiresAt: string
}

export const reauthApi = {
  createChallenge: async (_audience: GovernanceAudience, request: ReauthRequestContext) => {
    const data = await write<unknown>('/auth/reauth/challenges', 'POST', {
      surface: request.surface,
      action: request.actionCode,
      resourceType: request.resourceType,
      resourceId: request.resourceId,
      resourceVersion: request.resourceVersion ?? null,
    })
    return normalizeChallenge(data)
  },
  verify: (audience: GovernanceAudience, challengeId: string, password: string) => write<ReauthProof>(
    (audience === 'tenant' ? '/auth/reauth/challenges/' : '/auth/reauth/challenges/')
      + encodeURIComponent(challengeId) + '/verify',
    'POST', { challengeId, password },
  ),
}

export interface ManagedSession extends Session {
  status?: 'active' | 'expired' | 'revoked'
  accountId?: string | null
  memberId?: string | null
  tenantId?: string | null
}

export interface ManagedSessionsResponse {
  items: ManagedSession[]
  permissions?: { canRead?: boolean; canRevoke?: boolean; canRevokeAll?: boolean }
}

export interface SessionObjectApi {
  sessions: (signal?: AbortSignal) => Promise<ManagedSessionsResponse>
  revoke: (id: string, reason: string) => Promise<void>
  revokeAll: (reason: string) => Promise<void>
}

function managedSessionBase(audience: GovernanceAudience, subjectId: string, tenantId?: string): string {
  if (audience === 'tenant') return '/tenant/members/' + encodeURIComponent(subjectId) + '/sessions'
  if (tenantId) {
    return '/platform/tenants/' + encodeURIComponent(tenantId)
      + '/members/' + encodeURIComponent(subjectId) + '/sessions'
  }
  return '/platform/accounts/' + encodeURIComponent(subjectId) + '/sessions'
}

export function managedSessionApi(audience: GovernanceAudience, subjectId: string, tenantId?: string): SessionObjectApi {
  const base = managedSessionBase(audience, subjectId, tenantId)
  return {
    sessions: (signal?: AbortSignal) => apiRequest<ManagedSessionsResponse>(base, { signal }),
    revoke: (id, reason) => write<void>(base + '/' + encodeURIComponent(id) + '/revoke', 'POST', { reason }),
    revokeAll: (reason) => write<void>(base + '/revoke-all', 'POST', { reason }),
  }
}

export function selfSessionApi(audience: GovernanceAudience): SessionObjectApi {
  const base = audience === 'tenant' ? '/tenant/auth/sessions' : '/auth/sessions'
  return {
    sessions: (signal?: AbortSignal) => apiRequest<ManagedSessionsResponse>(base, { signal }),
    revoke: (id, reason) => write<void>(base + '/' + encodeURIComponent(id) + '/revoke', 'POST', { reason }),
    revokeAll: (reason) => write<void>(base + '/revoke-all', 'POST', { reason }),
  }
}

export const policyFieldLabels = {
  idleTimeoutMinutes: '空闲超时（分钟）',
  absoluteTimeoutMinutes: '绝对会话时长（分钟）',
  abnormalThreshold: '异常尝试阈值',
  abnormalWindowMinutes: '异常统计窗口（分钟）',
  lockoutMinutes: '锁定时长（分钟）',
  adminReviewMode: '管理员复核模式',
  reauthTtlSeconds: '复核挑战/证明有效期（秒）',
  recoveryTtlSeconds: '密码找回凭证有效期（秒）',
  reauthMaxAttempts: '最大复核尝试次数',
  recoveryEnabled: '允许密码找回',
} as const

export const reviewModeLabels: Record<AdminReviewMode, string> = {
  off: '关闭',
  required: '所有高风险写操作',
}

export function validateSecurityPolicy(policy: SecurityPolicyInput): string {
  const numericFields = [
    policy.idleTimeoutMinutes, policy.absoluteTimeoutMinutes, policy.abnormalThreshold,
    policy.abnormalWindowMinutes, policy.lockoutMinutes, policy.reauthTtlSeconds,
    policy.recoveryTtlSeconds, policy.reauthMaxAttempts,
  ]
  if (numericFields.some((value) => !Number.isInteger(value))) return '安全策略中的时长和次数必须是整数。'
  if (policy.idleTimeoutMinutes < 5 || policy.idleTimeoutMinutes > 1440) return '空闲超时必须在 5 至 1440 分钟之间。'
  if (policy.absoluteTimeoutMinutes < 5 || policy.absoluteTimeoutMinutes > 10080) return '绝对会话时长必须在 5 至 10080 分钟之间。'
  if (policy.absoluteTimeoutMinutes < policy.idleTimeoutMinutes) return '绝对会话时长不能小于空闲超时。'
  if (policy.abnormalThreshold < 3 || policy.abnormalThreshold > 20) return '异常尝试阈值必须在 3 至 20 次之间。'
  if (policy.abnormalWindowMinutes < 1 || policy.abnormalWindowMinutes > 1440) return '异常统计窗口必须为 1 至 1440 分钟。'
  if (policy.lockoutMinutes < 1 || policy.lockoutMinutes > 1440) return '锁定时长必须为 1 至 1440 分钟。'
  if (policy.reauthTtlSeconds < 60 || policy.reauthTtlSeconds > 900) return '复核挑战/证明有效期必须为 60 至 900 秒。'
  if (policy.recoveryTtlSeconds < 60 || policy.recoveryTtlSeconds > 3600) return '密码找回凭证有效期必须为 60 至 3600 秒。'
  if (policy.reauthMaxAttempts < 1 || policy.reauthMaxAttempts > 10) return '最大复核尝试次数必须为 1 至 10。'
  return ''
}

function policyPayload(policy: SecurityPolicyInput): Record<string, unknown> {
  return {
    idleTimeoutMinutes: policy.idleTimeoutMinutes,
    absoluteTimeoutMinutes: policy.absoluteTimeoutMinutes,
    abnormalThreshold: policy.abnormalThreshold,
    abnormalWindowMinutes: policy.abnormalWindowMinutes,
    lockoutMinutes: policy.lockoutMinutes,
    adminReviewMode: policy.adminReviewMode,
    reauthMethod: 'password',
    reauthTtlSeconds: policy.reauthTtlSeconds,
    recoveryTtlSeconds: policy.recoveryTtlSeconds,
    reauthMaxAttempts: policy.reauthMaxAttempts,
    recoveryEnabled: policy.recoveryEnabled,
    version: policy.version,
  }
}

function normalizePolicyResponse(value: unknown): SecurityPolicyResponse {
  const root = objectValue(value)
  const rawPolicy = objectValue(root.policy ?? value)
  const permissions = objectValue(root.permissions)
  return {
    policy: normalizePolicy(rawPolicy),
    permissions: {
      canRead: booleanValue(permissions.canRead, true),
      canEdit: booleanValue(permissions.canEdit, false),
    },
    permissionEnvelope: root.permissions !== undefined,
  }
}

function normalizePolicy(value: PolicyWire): SecurityPolicy {
  const adminReviewMode = stringValue(value.adminReviewMode)
  const normalizedReview: AdminReviewMode = adminReviewMode === 'required'
    || adminReviewMode === 'high_risk'
    || adminReviewMode === 'all_writes' ? 'required' : 'off'
  const reauthTtl = numberValue(value.reauthTtlSeconds) ?? numberValue(value.challengeTtlSeconds) ?? 300
  return {
    idleTimeoutMinutes: numberValue(value.idleTimeoutMinutes) ?? 30,
    absoluteTimeoutMinutes: numberValue(value.absoluteTimeoutMinutes)
      ?? numberValue(value.absoluteLifetimeMinutes) ?? 480,
    abnormalThreshold: numberValue(value.abnormalThreshold) ?? numberValue(value.anomalyThreshold) ?? 5,
    abnormalWindowMinutes: numberValue(value.abnormalWindowMinutes) ?? numberValue(value.anomalyWindowMinutes) ?? 15,
    lockoutMinutes: numberValue(value.lockoutMinutes) ?? 15,
    adminReviewMode: normalizedReview,
    reauthMethod: 'password',
    reauthTtlSeconds: reauthTtl,
    recoveryTtlSeconds: numberValue(value.recoveryTtlSeconds) ?? numberValue(value.proofTtlSeconds) ?? 900,
    reauthMaxAttempts: numberValue(value.reauthMaxAttempts) ?? numberValue(value.maxAttempts) ?? 5,
    recoveryEnabled: booleanValue(value.recoveryEnabled, true),
    version: numberValue(value.version) ?? 1,
    id: stringValue(value.id),
    scopeKind: stringValue(value.scopeKind) === 'tenant' ? 'tenant' : 'platform',
    tenantId: stringValue(value.tenantId),
    updatedBy: stringValue(value.updatedBy),
    updatedAt: stringValue(value.updatedAt),
  }
}

function normalizeChallenge(value: unknown): ReauthChallenge {
  const record = objectValue(value)
  return {
    challengeId: stringValue(record.challengeId) ?? stringValue(record.id) ?? '',
    expiresAt: stringValue(record.expiresAt) ?? '',
    proofExpiresAt: stringValue(record.proofExpiresAt),
    maxAttempts: numberValue(record.maxAttempts) ?? 5,
    status: normalizeChallengeStatus(stringValue(record.status)),
  }
}

function write<T>(path: string, method: string, body: object): Promise<T> {
  return apiRequest<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

function objectValue(value: unknown): PolicyWire {
  return value && typeof value === 'object' ? value as PolicyWire : {}
}

function stringValue(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}

function numberValue(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function booleanValue(value: unknown, fallback: boolean): boolean {
  return typeof value === 'boolean' ? value : fallback
}

function normalizeChallengeStatus(value: string | undefined): ReauthChallenge['status'] {
  return value === 'pending' || value === 'verified' || value === 'used'
    || value === 'expired' || value === 'failed' ? value : undefined
}
