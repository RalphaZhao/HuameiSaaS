import { ApiError, apiRequest, authError } from './auth'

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
  switch (error.code) {
    case 'TENANT_CONFLICT': return '租户编码或主体标识已存在。'
    case 'VERSION_CONFLICT': return '资料已被其他人更新，请刷新并核对后再提交。'
    case 'INVALID_TRANSITION': return '当前租户状态无法执行此变更。'
    case 'IDEMPOTENCY_CONFLICT': return '本次请求与另一组资料冲突，请核对后重新提交。'
    case 'MEMBER_CONFLICT': return '成员账号已存在，请更换账号或核对现有成员。'
    case 'LAST_ADMIN_PROTECTED': return '不能停用、移除或收窄最后一位有效租户管理员。'
    case 'SCOPE_EXPANSION_DENIED': return '不能授予超出当前账号授权范围的机构、门店或部门。'
    case 'INVALID_MEMBER_STATUS': return '当前成员状态不允许执行该操作。'
    case 'PASSWORD_POLICY': return '密码需为 12 至 128 个字符，并符合安全要求。'
    case 'ORGANIZATION_CONFLICT': return '机构编码已存在，请更换编码。'
    case 'STORE_CONFLICT': return '门店编码已存在，请更换编码。'
    case 'VALIDATION_ERROR': return '提交内容不符合要求，请检查必填项、日期和格式后重试。'
  }
  switch (error.status) {
    case 401: return '会话已结束，请重新登录。'
    case 403: return '当前账号无权执行此操作。'
    case 404: return '租户不存在或当前账号无权查看。'
    case 422: return '提交内容不符合要求，请检查必填项、日期和格式后重试。'
    case 503: return '租户服务暂时不可用，请稍后重试。'
  }
  return error.status === 409 ? '数据发生冲突，请刷新后重试。' : authError(error)
}

export function isVersionConflict(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && error.code === 'VERSION_CONFLICT'
}

export function handleTenantError(error: unknown, onExpired: () => void, setError: (message: string) => void) {
  if (error instanceof ApiError && error.status === 401) onExpired()
  else setError(tenantError(error))
}