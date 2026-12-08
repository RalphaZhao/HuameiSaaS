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
  id: string | null
  role: RoleSummary
  tenantId: string | null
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
  bindings: PlatformRoleBinding[]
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
  initialPassword: string
  roleIds: string[]
}

export interface AccountRoleBindingInput {
  roleId: string
  tenantId: string | null
  scopeType: ScopeType
  organizationId: string | null
  storeId: string | null
  departmentId: string | null
}

export interface AccountBindingDraft extends AccountRoleBindingInput {
  status: 'active' | 'revoked'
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
  create: (input: AccountCreateInput, idempotencyKey: string) =>
    write<PlatformAccount>('/platform/accounts', 'POST', input, idempotencyKey),
  update: (id: string, displayName: string, contact: string, version: number, idempotencyKey: string) =>
    write<PlatformAccount>('/platform/accounts/' + encodeURIComponent(id), 'PATCH', { displayName, contact, version }, idempotencyKey),
  changeStatus: (id: string, version: number, status: PlatformAccountStatus, reason: string, idempotencyKey: string) =>
    write<PlatformAccount>('/platform/accounts/' + encodeURIComponent(id) + '/status', 'POST', { version, status, reason }, idempotencyKey),
  bindRoles: (id: string, version: number, bindings: AccountRoleBindingInput[], reason: string, idempotencyKey: string) =>
    write<PlatformAccount>('/platform/accounts/' + encodeURIComponent(id) + '/role-bindings', 'PUT', { version, bindings, reason }, idempotencyKey),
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

export interface RoleVersion {
  roleId: string
  version: number
  surface: RoleSurface
  code: string
  name: string
  description: string
  status: RoleStatus
  actionCodes: string[]
  createdAt: string
}

export interface RoleMember {
  id: string
  memberId: string | null
  accountId: string | null
  subjectType: 'platform_account' | 'tenant_member'
  username: string
  displayName: string
  status: string
  authEpoch: number
  roleVersion: number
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

export interface RoleOptionContext {
  kind: 'tenant' | 'platform'
  tenantId?: string
}

export const roleApi = {
  actions: (surface: 'platform' | 'tenant', signal?: AbortSignal) =>
    apiRequest<{ items: PermissionAction[] }>(`/access/actions?surface=${surface}`, { signal }),

  actionsFor: (context: RoleOptionContext, surface: 'platform' | 'tenant', signal?: AbortSignal) => {
    void context
    return roleApi.actions(surface, signal)
  },

  list: (filters: RoleFilters, signal?: AbortSignal) => {
    const params = new URLSearchParams({
      surface: filters.surface, page: String(filters.page), pageSize: String(filters.pageSize),
    })
    if (filters.q) params.set('q', filters.q)
    if (filters.status) params.set('status', filters.status)
    if (filters.tenantId) params.set('tenantId', filters.tenantId)
    return apiRequest<RoleList>('/access/roles?' + params.toString(), { signal })
  },

  options: (context: RoleOptionContext, signal?: AbortSignal) => {
    const surface = context.kind === 'tenant' ? 'tenant_custom' : 'tenant_custom'
    const params = new URLSearchParams({ surface, status: 'active', page: '1', pageSize: '100' })
    if (context.tenantId) params.set('tenantId', context.tenantId)
    return apiRequest<RoleList>('/access/roles?' + params.toString(), { signal })
  },

  detail: (id: string, signal?: AbortSignal) =>
    apiRequest<Role>('/access/roles/' + encodeURIComponent(id), { signal }),

  preview: (input: Omit<RoleWriteInput, 'previewToken'> & { roleId: string | null }) =>
    apiRequest<RolePreview>('/access/roles/revision-preview', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input),
    }),

  create: (input: RoleWriteInput, idempotencyKey: string) =>
    write<Role>('/access/roles', 'POST', input, idempotencyKey),

  update: (id: string, input: RoleWriteInput, idempotencyKey: string) =>
    write<Role>('/access/roles/' + encodeURIComponent(id), 'PUT', input, idempotencyKey),

  changeStatus: (id: string, version: number, status: RoleStatus, reason: string, idempotencyKey: string) =>
    write<Role>('/access/roles/' + encodeURIComponent(id) + '/status', 'POST', { version, status, reason }, idempotencyKey),

  members: (id: string, signal?: AbortSignal) =>
    apiRequest<{ items: RoleMember[] }>('/access/roles/' + encodeURIComponent(id) + '/members', { signal }),

  versions: (id: string, signal?: AbortSignal) =>
    apiRequest<{ items: RoleVersion[] }>('/access/roles/' + encodeURIComponent(id) + '/versions', { signal }),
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
  deniedReasons: string[]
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
  append: (scope: GovernanceScope, memberId: string, grantRevision: number, draft: GrantDraft, idempotencyKey: string) =>
    write<GrantBundle>(grantBase(scope, memberId), 'POST', { grantRevision, ...draft }, idempotencyKey),
  replace: (scope: GovernanceScope, memberId: string, grantRevision: number, basis: string, grants: GrantDraft[], idempotencyKey: string) =>
    write<GrantBundle>(grantBase(scope, memberId), 'PUT', { grantRevision, basis, grants }, idempotencyKey),
  revokeOne: (scope: GovernanceScope, memberId: string, grantId: string, grantRevision: number, reason: string, idempotencyKey: string) =>
    write<GrantBundle>(grantBase(scope, memberId) + '/' + encodeURIComponent(grantId), 'DELETE', { grantRevision, reason }, idempotencyKey),
  revokeAll: (scope: GovernanceScope, memberId: string, grantRevision: number, reason: string, idempotencyKey: string) =>
    write<GrantBundle>(grantBase(scope, memberId), 'DELETE', { grantRevision, reason }, idempotencyKey),
  effectivePermission: (scope: GovernanceScope, input: EffectivePermissionCheckInput) =>
    write<EffectivePermissionCheck>(governanceBase(scope) + '/effective-permissions/check', 'POST', input),
}

function write<T>(path: string, method: string, body: object, idempotencyKey?: string): Promise<T> {
  const headers = new Headers({ 'Content-Type': 'application/json' })
  if (idempotencyKey) headers.set('Idempotency-Key', idempotencyKey)
  return apiRequest<T>(path, { method, headers, body: JSON.stringify(body) })
}