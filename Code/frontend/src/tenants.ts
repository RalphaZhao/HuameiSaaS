import { ApiError, apiRequest, authError } from './auth'
import { b3ErrorMessage } from './errors'

export const tenantStatuses = {
  pending: '待开通',
  trial: '试用',
  active: '正常',
  restricted: '受限',
  disabled: '停用',
  exited: '退出',
} as const

export type TenantStatus = keyof typeof tenantStatuses

export const transitions: Record<TenantStatus, TenantStatus[]> = {
  pending: ['trial', 'active', 'disabled'],
  trial: ['active', 'restricted', 'disabled'],
  active: ['trial', 'restricted', 'disabled'],
  restricted: ['trial', 'active', 'disabled'],
  disabled: ['active', 'exited'],
  exited: [],
}

export interface ServiceFields {
  legalName: string
  subjectIdentifier: string
  contactName: string
  contactPhone: string
  validFrom: string
  validUntil: string
}

export interface Tenant extends ServiceFields {
  id: string
  code: string
  name: string
  status: TenantStatus
  version: number
}

export interface OrganizationItem {
  id: string
  code: string
  name: string
  status: string
  version: number
}

export interface StoreItem extends OrganizationItem {
  organizationId: string
  address: string
  confirmedBy: string
}

export interface DepartmentItem extends OrganizationItem {
  organizationId: string
  storeId: string | null
}

export type InvitationStatus = 'pending_delivery' | 'pending' | 'accepted' | 'expired' | 'revoked'
export type MemberStatus = 'invited' | 'active' | 'disabled'

export interface TenantMember {
  id: string
  username: string
  displayName: string
  contact: string
  status: MemberStatus
  invitation: { id: string; status: InvitationStatus; expiresAt: string | null } | null
}

export interface TenantPermissions {
  canUpdate: boolean
  canChangeStatus: boolean
  canReadMembers: boolean
}

export interface TenantDetail {
  tenant: Tenant
  organizations: OrganizationItem[]
  stores: StoreItem[]
  departments: DepartmentItem[]
  members: TenantMember[]
  permissions: TenantPermissions
}

export interface TenantList {
  items: Tenant[]
  total: number
  page: number
  pageSize: number
}

export interface TenantFilters {
  q: string
  status: TenantStatus | ''
  page: number
  pageSize: number
}

export interface Onboarding {
  tenant: ServiceFields & { code: string; name: string }
  organization: { code: string; name: string }
  store: { code: string; name: string; address: string; confirmedBy: string }
  department: { code: string; name: string; scope: 'organization' | 'store' }
  administrator: { username: string; displayName: string; contact: string }
}

export interface TenantCapabilities {
  canOnboardTenants: boolean
}

export interface OnboardingResult {
  tenantId: string
  memberId: string
  invitationId: string
}

function write<T>(path: string, method: string, body: object, key?: string): Promise<T> {
  const headers = new Headers({ 'Content-Type': 'application/json' })
  if (key) headers.set('Idempotency-Key', key)
  return apiRequest<T>(path, { method, headers, body: JSON.stringify(body) })
}

const tenantPath = (id: string) => '/platform/tenants/' + encodeURIComponent(id)

export const tenantApi = {
  capabilities: (signal?: AbortSignal) =>
    apiRequest<TenantCapabilities>('/platform/capabilities', { signal }),

  list: (filters: TenantFilters, signal?: AbortSignal) => {
    const params = new URLSearchParams({
      page: String(filters.page),
      pageSize: String(filters.pageSize),
    })
    if (filters.q) params.set('q', filters.q)
    if (filters.status) params.set('status', filters.status)
    return apiRequest<TenantList>('/platform/tenants?' + params.toString(), { signal })
  },

  detail: (id: string, signal?: AbortSignal) =>
    apiRequest<TenantDetail>(tenantPath(id), { signal }),

  onboard: (body: Onboarding, key: string) =>
    write<OnboardingResult>('/platform/tenants', 'POST', body, key),

  update: (id: string, body: ServiceFields & { version: number }) =>
    write<{ tenant: Tenant }>(tenantPath(id), 'PATCH', body),

  changeStatus: (id: string, version: number, status: TenantStatus, reason: string) =>
    write<{ tenant: Tenant }>(tenantPath(id) + '/status', 'POST', { version, status, reason }),
}

export function tenantError(error: unknown): string {
  if (!(error instanceof ApiError)) return authError(error)
  const mapped = b3ErrorMessage(error.code)
  if (mapped) return mapped
  switch (error.status) {
    case 401: return '登录状态已失效，请重新登录当前后台。'
    case 403: return '当前账号无权执行此操作，或该页面未授予读取权限。'
    case 404: return '资源不存在或当前账号无权查看。'
    case 422: return '提交内容不符合要求，请检查必填项、日期和格式后重试。'
    case 428: return '该操作需要身份复核，请完成安全验证后重试。'
    case 503: return '租户服务暂时不可用，请稍后重试。'
  }
  return error.status === 409 ? '数据发生冲突，请刷新后核对再重试。' : authError(error)
}

export function isVersionConflict(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && (
    error.code === 'VERSION_CONFLICT'
    || error.code === 'SECURITY_POLICY_CONFLICT'
    || error.code === 'POLICY_VERSION_CONFLICT'
  )
}

export function handleTenantError(error: unknown, onExpired: () => void, setError: (message: string) => void) {
  if (error instanceof ApiError && error.status === 401) onExpired()
  else setError(tenantError(error))
}
