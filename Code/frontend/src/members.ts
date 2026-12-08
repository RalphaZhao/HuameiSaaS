import { apiRequest } from './auth'

export type MemberStatus = 'invited' | 'active' | 'disabled'
export type InvitationDeliveryStatus = 'pending_delivery' | 'delivered' | 'accepted' | 'expired' | 'revoked'
export type GrantStatus = 'pending' | 'active' | 'expired' | 'revoked'

export interface MemberInvitation {
  id: string
  deliveryStatus: InvitationDeliveryStatus
  expiresAt: string | null
  deliveredAt: string | null
}

export interface MemberGrant {
  id?: string
  roleCode: string
  roleName: string
  organizationId: string
  organizationName: string
  storeId: string | null
  storeName: string | null
  departmentId: string | null
  departmentName: string | null
  status: GrantStatus
  validFrom: string
  validUntil: string
}

export interface TeamMember {
  id: string
  username: string
  displayName: string
  contact: string
  status: MemberStatus
  version: number
  invitation: MemberInvitation | null
}

export interface MemberDetail extends TeamMember {
  grants: MemberGrant[]
}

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

export interface MemberScope {
  kind: 'tenant' | 'platform'
  tenantId?: string
}

export interface GrantInput {
  roleCode: string
  organizationId: string
  storeId: string | null
  departmentId: string | null
  validFrom: string
  validUntil: string
}

export interface MemberCreateInput {
  username: string
  displayName: string
  contact: string
  invitationNote: string
  grant: GrantInput
}

export interface MemberPermissions {
  canRead: boolean
  canManage: boolean
  canInvite: boolean
  canRenew: boolean
  canChangeStatus: boolean
  canReplaceGrants: boolean
}

export const memberStatusLabels: Record<MemberStatus, string> = {
  invited: '待激活',
  active: '正常',
  disabled: '停用',
}

export const deliveryStatusLabels: Record<InvitationDeliveryStatus, string> = {
  pending_delivery: '待投递',
  delivered: '已投递',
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

function basePath(scope: MemberScope): string {
  return scope.kind === 'tenant'
    ? '/tenant/members'
    : '/platform/tenants/' + encodeURIComponent(scope.tenantId ?? '') + '/members'
}

function write<T>(path: string, method: string, body: object): Promise<T> {
  return apiRequest<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export const memberApi = {
  list: (scope: MemberScope, filters: MemberFilters, signal?: AbortSignal) => {
    const params = new URLSearchParams({ page: String(filters.page), pageSize: String(filters.pageSize) })
    if (filters.q) params.set('q', filters.q)
    if (filters.status) params.set('status', filters.status)
    return apiRequest<MemberList>(basePath(scope) + '?' + params.toString(), { signal })
  },

  detail: (scope: MemberScope, id: string, signal?: AbortSignal) =>
    apiRequest<MemberDetail>(basePath(scope) + '/' + encodeURIComponent(id), { signal }),

  create: (scope: MemberScope, input: MemberCreateInput) =>
    write<{ member: MemberDetail }>(basePath(scope), 'POST', input),

  update: (scope: MemberScope, id: string, displayName: string, contact: string, version: number) =>
    write<{ member: MemberDetail }>(basePath(scope) + '/' + encodeURIComponent(id), 'PATCH', {
      displayName,
      contact,
      version,
    }),

  renewInvitation: (scope: MemberScope, id: string, version: number) =>
    write<{ member: MemberDetail }>(basePath(scope) + '/' + encodeURIComponent(id) + '/invitations/renew', 'POST', { version }),

  changeStatus: (scope: MemberScope, id: string, version: number, status: MemberStatus, reason: string) =>
    write<{ member: MemberDetail }>(basePath(scope) + '/' + encodeURIComponent(id) + '/status', 'POST', {
      version,
      status,
      reason,
    }),

  replaceGrants: (scope: MemberScope, id: string, version: number, reason: string, grants: GrantInput[]) =>
    write<{ member: MemberDetail }>(basePath(scope) + '/' + encodeURIComponent(id) + '/grants', 'PUT', {
      version,
      reason,
      grants,
    }),
}