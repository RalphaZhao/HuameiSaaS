import { apiRequest } from './auth'
import type { ScopeType } from './workspace'

export type MemberStatus = 'invited' | 'active' | 'disabled'
export type InvitationDeliveryStatus = 'pending_delivery' | 'pending' | 'accepted' | 'expired' | 'revoked'
export type GrantStatus = 'pending' | 'active' | 'expired' | 'revoked'

export interface MemberInvitation {
  id: string
  status: InvitationDeliveryStatus
  expiresAt: string | null
  deliveredAt: string | null
  deliveryProvider: string | null
}

export interface MemberScope {
  scopeType: ScopeType
  organizationId: string | null
  storeId: string | null
  departmentId: string | null
  status?: GrantStatus
}

export interface TeamMember {
  id: string
  tenantId: string
  username: string
  displayName: string
  contact: string
  status: MemberStatus
  version: number
  invitation: MemberInvitation | null
  scopes: MemberScope[]
}

export type MemberDetail = TeamMember

export interface MemberList {
  items: TeamMember[]
  total: number
  page: number
  pageSize: number
}

export interface MemberFilters {
  q: string
  status: MemberStatus | ''
  page: number
  pageSize: number
}

export interface MemberScopeContext {
  kind: 'tenant' | 'platform'
  tenantId?: string
}

export interface MemberCreateInput {
  username: string
  displayName: string
  contact: string
  roleId: string
  scopeType: ScopeType
  organizationId: string | null
  storeId: string | null
  departmentId: string | null
  validUntil: string | null
}

export interface MemberPermissions {
  canRead: boolean
  canManage: boolean
  canUpdate: boolean
  canInvite: boolean
  canRenew: boolean
  canChangeStatus: boolean
  canReplaceGrants: boolean
}

export interface MemberCreateResult {
  member: TeamMember
  invitation: MemberInvitation
}

export const memberStatusLabels: Record<MemberStatus, string> = {
  invited: '待激活',
  active: '正常',
  disabled: '停用',
}

export const deliveryStatusLabels: Record<InvitationDeliveryStatus, string> = {
  pending_delivery: '待投递',
  pending: '待接受',
  accepted: '已接受',
  expired: '已过期',
  revoked: '已撤销',
}

export const grantStatusLabels: Record<GrantStatus, string> = {
  pending: '待生效',
  active: '有效',
  expired: '已过期',
  revoked: '已撤销',
}

function basePath(scope: MemberScopeContext): string {
  return scope.kind === 'tenant'
    ? '/tenant/members'
    : '/platform/tenants/' + encodeURIComponent(scope.tenantId ?? '') + '/members'
}

function write<T>(path: string, method: string, body: object, key?: string): Promise<T> {
  const headers = new Headers({ 'Content-Type': 'application/json' })
  if (key) headers.set('Idempotency-Key', key)
  return apiRequest<T>(path, { method, headers, body: JSON.stringify(body) })
}

export const memberApi = {
  list: (scope: MemberScopeContext, filters: MemberFilters, signal?: AbortSignal) => {
    const params = new URLSearchParams({ page: String(filters.page), pageSize: String(filters.pageSize) })
    if (filters.q) params.set('q', filters.q)
    if (filters.status) params.set('status', filters.status)
    return apiRequest<MemberList>(basePath(scope) + '?' + params.toString(), { signal })
  },

  detail: (scope: MemberScopeContext, id: string, signal?: AbortSignal) =>
    apiRequest<MemberDetail>(basePath(scope) + '/' + encodeURIComponent(id), { signal }),

  create: (scope: MemberScopeContext, input: MemberCreateInput, idempotencyKey: string) =>
    write<MemberCreateResult>(basePath(scope), 'POST', input, idempotencyKey),

  update: (scope: MemberScopeContext, id: string, displayName: string, contact: string, version: number) =>
    write<MemberDetail>(basePath(scope) + '/' + encodeURIComponent(id), 'PATCH', {
      displayName,
      contact,
      version,
    }),

  renewInvitation: (scope: MemberScopeContext, id: string, version: number, deliveryProvider?: string) =>
    write<MemberCreateResult>(basePath(scope) + '/' + encodeURIComponent(id) + '/invitations', 'POST', {
      version,
      deliveryProvider: deliveryProvider ?? null,
    }),

  changeStatus: (scope: MemberScopeContext, id: string, version: number, status: MemberStatus, reason: string) =>
    write<MemberDetail>(basePath(scope) + '/' + encodeURIComponent(id) + '/status', 'POST', {
      version,
      status,
      reason,
    }),

  replaceScope: (scope: MemberScopeContext, id: string, version: number, roleId: string, scopeType: ScopeType,
    organizationId: string | null, storeId: string | null, departmentId: string | null, validUntil: string | null) =>
    write<MemberDetail>(basePath(scope) + '/' + encodeURIComponent(id) + '/scope', 'PUT', {
      version,
      roleId,
      scopeType,
      organizationId,
      storeId,
      departmentId,
      validUntil,
    }),
}