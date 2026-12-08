import { apiRequest, type Account } from './auth'
import type { ScopeType } from './workspace'

export type PlatformAccountStatus = 'active' | 'disabled'
export type RoleSurface = 'platform' | 'tenant_template' | 'tenant_custom'
export type RoleStatus = 'active' | 'disabled'
export type ActionRisk = 'low' | 'medium' | 'high'
export type GrantStatus = 'pending' | 'effective' | 'expired' | 'revoked'

export interface RoleSummary {
  id: string
  code: string
  name: string
  surface: RoleSurface
  version: number
}

export interface PlatformRoleBinding {
  role: RoleSummary
  scopeType: ScopeType
  organizationId: string | null
  storeId: string | null
  departmentId: string | null
  status: 'active' | 'revoked'
}

export interface PlatformAccount extends Account {
  contact: string
  status: PlatformAccountStatus
  authEpoch: number
  version: number
  lastAdmin: boolean
  roles: PlatformRoleBinding[]
  createdAt: string
  lastLoginAt: string | null
}

export interface AccountPermissions {
  canCreate: boolean
  canUpdate: boolean
  canChangeStatus: boolean
  canBindRoles: boolean
}

export interface AccountList {
  items: PlatformAccount[]
  total: number
  page: number
  pageSize: number
  permissions: AccountPermissions
}

export interface AccountFilters {
  q: string
  status: PlatformAccountStatus | ''
  roleId: string
  page: number
  pageSize: number
}

export interface AccountCreateInput {
  username: string
  displayName: string
  contact: string
  roleIds: string[]
}

export interface AccountRoleBindingInput {
  roleId: string
  scopeType: ScopeType
  organizationId: string | null
  storeId: string | null
  departmentId: string | null
}

export const accountApi = {
  list: (filters: AccountFilters, signal?: AbortSignal) => {
    const params = new URLSearchParams({ page: String(filters.page), pageSize: String(filters.pageSize) })
    if (filters.q) params.set('q', filters.q)
    if (filters.status) params.set('status', filters.status)
    if (filters.roleId) params.set('roleId', filters.roleId)
    return apiRequest<AccountList>('/platform/accounts?' + params.toString(), { signal })
  },
  detail: (id: string, signal?: AbortSignal) =>
    apiRequest<PlatformAccount>('/platform/accounts/' + encodeURIComponent(id), { signal }),
  create: (input: AccountCreateInput) => write<PlatformAccount>('/platform/accounts', 'POST', input),
  update: (id: string, displayName: string, contact: string, version: number) =>
    write<PlatformAccount>('/platform/accounts/' + encodeURIComponent(id), 'PATCH', { displayName, contact, version }),
  changeStatus: (id: string, version: number, status: PlatformAccountStatus, reason: string) =>
    write<PlatformAccount>('/platform/accounts/' + encodeURIComponent(id) + '/status', 'POST', { version, status, reason }),
  bindRoles: (id: string, version: number, bindings: AccountRoleBindingInput[], reason: string) =>
    write<PlatformAccount>('/platform/accounts/' + encodeURIComponent(id) + '/roles', 'PUT', { version, bindings, reason }),
}

export interface PermissionAction {
  code: string
  name: string
  description: string
  risk: ActionRisk
  surface: RoleSurface
  highRisk: boolean
}

export interface Role {
  id: string
  code: string
  name: string
  description: string
  surface: RoleSurface
  tenantId: string | null
  tenantName: string | null
  status: RoleStatus
  version: number
  actionCodes: string[]
  affectedMemberCount: number
  builtIn: boolean
}

export interface RolePermissions {
  canCreate: boolean
  canEdit: boolean
  canDisable: boolean
  canPreview: boolean
}

export interface RoleList {
  items: Role[]
  total: number
  page: number
  pageSize: number
  permissions: RolePermissions
}

export interface RoleFilters {
  q: string
  surface: RoleSurface
  status: RoleStatus | ''
  tenantId: string
  page: number
  pageSize: number
}

export interface RolePreview {
  previewToken: string
  expiresAt: string
  roleVersion: number
  nextVersion: number
  affectedMemberCount: number
  addedActions: PermissionAction[]
  removedActions: PermissionAction[]
  addedHighRiskActions: PermissionAction[]
}

export interface RoleWriteInput {
  code: string
  name: string
  description: string
  surface: RoleSurface
  tenantId: string | null
  actionCodes: string[]
  version: number
  previewToken: string
}

export interface RoleOptionContext {
  kind: 'tenant' | 'platform'
  tenantId?: string
}

export const roleApi = {
  options: (context: RoleOptionContext, signal?: AbortSignal) => {
    const params = new URLSearchParams({ status: 'active', page: '1', pageSize: '100' })
    if (context.kind === 'tenant') return apiRequest<RoleList>('/tenant/roles?' + params.toString(), { signal })
    params.set('surface', 'tenant_custom')
    if (context.tenantId) params.set('tenantId', context.tenantId)
    return apiRequest<RoleList>('/platform/roles?' + params.toString(), { signal })
  },
  actions: (signal?: AbortSignal) => apiRequest<{ items: PermissionAction[] }>('/platform/actions', { signal }),
  actionsFor: (context: RoleOptionContext, signal?: AbortSignal) => apiRequest<{ items: PermissionAction[] }>(
    context.kind === 'tenant' ? '/tenant/actions' : '/platform/actions', { signal }),
  list: (filters: RoleFilters, signal?: AbortSignal) => {
    const params = new URLSearchParams({
      surface: filters.surface, page: String(filters.page), pageSize: String(filters.pageSize),
    })
    if (filters.q) params.set('q', filters.q)
    if (filters.status) params.set('status', filters.status)
    if (filters.tenantId) params.set('tenantId', filters.tenantId)
    return apiRequest<RoleList>('/platform/roles?' + params.toString(), { signal })
  },
  detail: (id: string, signal?: AbortSignal) =>
    apiRequest<Role>('/platform/roles/' + encodeURIComponent(id), { signal }),
  preview: (id: string | null, input: Omit<RoleWriteInput, 'previewToken'>) =>
    apiRequest<RolePreview>('/platform/roles/' + (id ? encodeURIComponent(id) : 'new') + '/preview', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input),
    }),
  create: (input: RoleWriteInput) => write<Role>('/platform/roles', 'POST', input),
  update: (id: string, input: RoleWriteInput) =>
    write<Role>('/platform/roles/' + encodeURIComponent(id), 'PATCH', input),
  changeStatus: (id: string, version: number, status: RoleStatus, reason: string) =>
    write<Role>('/platform/roles/' + encodeURIComponent(id) + '/status', 'POST', { version, status, reason }),
}

export interface GrantScope {
  scopeType: ScopeType
  organizationId: string | null
  storeId: string | null
  departmentId: string | null
}

export interface MemberGrant extends GrantScope {
  id: string
  memberId: string
  role: RoleSummary
  startsAt: string
  endsAt: string
  basis: string
  status: GrantStatus
  revokeReason: string | null
  version: number
}

export interface GrantPermissions {
  canAppend: boolean
  canReplace: boolean
  canRevoke: boolean
  canCheckEffective: boolean
}

export interface GrantBundle {
  memberId: string
  grantRevision: number
  grants: MemberGrant[]
  permissions: GrantPermissions
}

export interface GrantDraft extends GrantScope {
  roleId: string
  startsAt: string
  endsAt: string
  basis: string
}

export interface GovernanceScope {
  kind: 'tenant' | 'platform'
  tenantId?: string
}

export interface EffectivePermissionCheckInput extends GrantScope {
  memberId: string
  actionCode: string
  at?: string
}

export interface EffectivePermissionCheck {
  allowed: boolean
  reasons: string[]
  roleVersions: { roleId: string; roleName: string; version: number }[]
  authEpoch: number
  scopeChain: { valid: boolean; message: string }
}

function governanceBase(scope: GovernanceScope): string {
  return scope.kind === 'tenant'
    ? '/tenant'
    : '/platform/tenants/' + encodeURIComponent(scope.tenantId ?? '')
}

function grantBase(scope: GovernanceScope, memberId: string): string {
  return governanceBase(scope) + '/members/' + encodeURIComponent(memberId) + '/grants'
}

export const grantApi = {
  list: (scope: GovernanceScope, memberId: string, signal?: AbortSignal) =>
    apiRequest<GrantBundle>(grantBase(scope, memberId), { signal }),
  append: (scope: GovernanceScope, memberId: string, grantRevision: number, draft: GrantDraft) =>
    write<GrantBundle>(grantBase(scope, memberId), 'POST', { grantRevision, ...draft }),
  replace: (scope: GovernanceScope, memberId: string, grantRevision: number, basis: string, grants: GrantDraft[]) =>
    write<GrantBundle>(grantBase(scope, memberId), 'PUT', { grantRevision, basis, grants }),
  revokeOne: (scope: GovernanceScope, memberId: string, grantId: string, grantRevision: number, reason: string) =>
    write<GrantBundle>(grantBase(scope, memberId) + '/' + encodeURIComponent(grantId), 'DELETE', { grantRevision, reason }),
  revokeAll: (scope: GovernanceScope, memberId: string, grantRevision: number, reason: string) =>
    write<GrantBundle>(grantBase(scope, memberId), 'DELETE', { grantRevision, reason }),
  effectivePermission: (scope: GovernanceScope, input: EffectivePermissionCheckInput) =>
    write<EffectivePermissionCheck>(governanceBase(scope) + '/effective-permissions/check', 'POST', input),
}

function write<T>(path: string, method: string, body: object): Promise<T> {
  return apiRequest<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}