import { ApiError, apiRequest, authError, type Account, type Session } from './auth'
import type { WorkspacePermissions } from './workspace'

export interface TenantLoginInput {
  tenantCode: string
  username: string
  password: string
}

export interface TenantContext {
  id: string
  code: string
  name: string
  status: string
}

export interface TenantAccessResponse {
  account: Account
  tenant: TenantContext
  permissions: WorkspacePermissions
  visibleScopes: {
    organizationId: string
    storeId: string | null
    departmentId: string | null
  }[]
}

export interface InvitationVerification {
  tenant: TenantContext
  username: string
  displayName: string
  expiresAt: string
}

export interface PasswordRequirement {
  id: string
  label: string
  test: (password: string) => boolean
}

export const passwordRequirements: PasswordRequirement[] = [
  { id: 'length', label: '至少 12 个字符', test: (password) => Array.from(password).length >= 12 },
  { id: 'length-max', label: '不超过 128 个字符', test: (password) => Array.from(password).length <= 128 },
  { id: 'lower', label: '包含小写字母', test: (password) => /[a-z]/.test(password) },
  { id: 'upper', label: '包含大写字母', test: (password) => /[A-Z]/.test(password) },
  { id: 'number', label: '包含数字', test: (password) => /\d/.test(password) },
  { id: 'symbol', label: '包含特殊字符', test: (password) => /[^A-Za-z0-9]/.test(password) },
]

export function passwordValid(password: string): boolean {
  return passwordRequirements.every((requirement) => requirement.test(password))
}

function post<T>(path: string, body: object, signal?: AbortSignal): Promise<T> {
  return apiRequest<T>('/tenant/auth' + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
}

export const tenantAuth = {
  login: (input: TenantLoginInput) => post<TenantAccessResponse>('/login', input),
  me: (signal?: AbortSignal) => apiRequest<TenantAccessResponse>('/tenant/auth/me', { signal }),
  sessions: (signal?: AbortSignal) => apiRequest<{ items: Session[] }>('/tenant/auth/sessions', { signal }),
  revoke: (id: string, reason: string) =>
    post<void>('/sessions/' + encodeURIComponent(id) + '/revoke', { reason }),
  logout: () => post<void>('/logout', {}),
  verifyInvitation: (token: string, signal?: AbortSignal) =>
    post<InvitationVerification>('/invitations/verify', { token }, signal),
  activate: (token: string, password: string) =>
    post<TenantAccessResponse>('/invitations/activate', { token, password }),
}

export function accessError(error: unknown): string {
  if (!(error instanceof ApiError)) return authError(error)
  switch (error.code) {
    case 'LOGIN_ENTRY_MISMATCH':
    case 'WRONG_LOGIN_ENTRY':
      return '该账号不属于当前登录入口，平台账号请使用平台登录，租户账号请使用租户登录。'
    case 'TENANT_RESTRICTED': return '当前租户处于受限状态，暂不能进入租户后台。'
    case 'TENANT_DISABLED': return '当前租户已停用，不能登录。'
    case 'TENANT_EXITED': return '当前租户已退出，不能登录。'
    case 'TENANT_EXPIRED': return '当前租户服务有效期已结束，请联系平台管理员。'
    case 'INVITATION_EXPIRED': return '邀请已过期，请联系租户管理员重新发送邀请。'
    case 'INVITATION_REVOKED': return '邀请已撤销，请联系租户管理员重新发送邀请。'
    case 'INVITATION_USED':
    case 'INVITATION_REPLAYED':
      return '该邀请已使用，不能重复激活。'
    case 'INVITATION_INVALID': return '邀请链接无效，请核对链接后重试。'
    case 'PASSWORD_POLICY': return '密码需为 12 至 128 个字符，并符合安全要求。'
  }
  if (error.status === 401) return '租户编码、账号或密码错误，请确认账号属于租户入口。'
  if (error.status === 403) return '当前请求无权执行，请联系管理员核对登录入口和权限。'
  if (error.status === 404) return '邀请或租户信息不存在，请核对链接。'
  if (error.status === 409) return '该邀请已经处理，不能重复提交。'
  if (error.status === 422) return '提交内容不符合要求，请检查后重试。'
  if (error.status === 429) {
    return error.retryAfter
      ? `操作过于频繁，请在 ${error.retryAfter} 秒后重试。`
      : '操作过于频繁，请稍后重试。'
  }
  if (error.status === 503) return '认证服务暂时不可用，请稍后重试。'
  return authError(error)
}