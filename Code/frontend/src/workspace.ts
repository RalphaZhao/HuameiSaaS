import { apiRequest, type Account } from './auth'
import type { MenuGroup, Page } from './pages'
import type { TenantStatus } from './tenants'

export interface WorkspacePermissions {
  actions: string[]
  canReadOrganizations: boolean
  canManageOrganizations: boolean
  canReadStores: boolean
  canManageStores: boolean
  canReadDepartments: boolean
  canManageDepartments: boolean
  canReadMembers: boolean
  canManageMembers: boolean
}

export interface VisibleScope {
  id: string
  organizationId: string
  organizationName: string
  storeId: string | null
  storeName: string | null
  departmentId: string | null
  departmentName: string | null
}

interface VisibleScopePayload {
  organizationId: string
  storeId: string | null
  departmentId: string | null
}

interface WorkspacePayload {
  account: Account
  tenant: {
    id: string
    code: string
    name: string
    status: TenantStatus
  }
  permissions: WorkspacePermissions
  visibleScopes: VisibleScopePayload[]
}

export interface TenantWorkspace extends Omit<WorkspacePayload, 'visibleScopes'> {
  visibleScopes: VisibleScope[]
}

export interface TenantOverviewData {
  tenant: {
    id: string
    code: string
    name: string
    status: TenantStatus
  }
  organizations: number
  stores: number
  departments: number
  members: number
}

export interface PlatformOverviewData {
  tenants: number
  trialTenants: number
  activeTenants: number
  organizations: number
  stores: number
  departments: number
  members: number
}

export const tenantHomePage: Page = {
  path: '/tenant/overview',
  title: '租户总览',
  name: 'tenant-overview',
}

export const memberActions = {
  create: 'tenant.member.create',
  update: 'tenant.member.update',
  status: 'tenant.member.status',
  scope: 'tenant.member.scope',
  invitation: 'tenant.member.invitation',
} as const

export function hasAction(permissions: WorkspacePermissions, action: string): boolean {
  return permissions.actions.includes(action)
}

export function tenantGroups(workspace: TenantWorkspace): MenuGroup[] {
  const permissions = workspace.permissions
  const organizationPages: Page[] = []
  if (permissions.canReadOrganizations || permissions.canManageOrganizations) {
    organizationPages.push({ path: '/tenant/organizations', title: '机构', name: 'tenant-organizations' })
  }
  if (permissions.canReadStores || permissions.canManageStores) {
    organizationPages.push({ path: '/tenant/stores', title: '门店', name: 'tenant-stores' })
  }
  if (permissions.canReadDepartments || permissions.canManageDepartments) {
    organizationPages.push({ path: '/tenant/departments', title: '部门', name: 'tenant-departments' })
  }

  const groups: MenuGroup[] = [{ name: '工作台', icon: 'grid', pages: [tenantHomePage] }]
  if (organizationPages.length > 0) {
    groups.push({ name: '机构与部门', icon: 'building', pages: organizationPages })
  }
  const securityPages: Page[] = []
  if (permissions.canReadMembers || permissions.canManageMembers) {
    securityPages.push({ path: '/tenant/members', title: '成员与账号', name: 'tenant-members' })
  }
  securityPages.push({ path: '/tenant/sessions', title: '本人会话', name: 'tenant-sessions' })
  groups.push({ name: '成员与安全', icon: 'users', pages: securityPages })
  return groups
}

function normalizeScope(scope: VisibleScopePayload): VisibleScope {
  return {
    id: `${scope.organizationId}:${scope.storeId ?? ''}:${scope.departmentId ?? ''}`,
    organizationId: scope.organizationId,
    organizationName: scope.organizationId,
    storeId: scope.storeId,
    storeName: scope.storeId,
    departmentId: scope.departmentId,
    departmentName: scope.departmentId,
  }
}

function normalizeWorkspace(payload: WorkspacePayload): TenantWorkspace {
  return { ...payload, visibleScopes: payload.visibleScopes.map(normalizeScope) }
}

export const workspaceApi = {
  get: (signal?: AbortSignal) => apiRequest<WorkspacePayload>('/tenant/workspace', { signal })
    .then(normalizeWorkspace),
  platformTenant: (tenantId: string, signal?: AbortSignal) =>
    apiRequest<WorkspacePayload>('/platform/tenants/' + encodeURIComponent(tenantId) + '/workspace', { signal })
      .then(normalizeWorkspace),
}

export const overviewApi = {
  platform: (signal?: AbortSignal) => apiRequest<PlatformOverviewData>('/platform/overview', { signal }),
  tenant: (signal?: AbortSignal) => apiRequest<TenantOverviewData>('/tenant/overview', { signal }),
}

const actionLabels: Record<string, string> = {
  'tenant.organization.read': '查看机构',
  'tenant.organization.manage': '维护机构',
  'tenant.store.read': '查看门店',
  'tenant.store.manage': '维护门店',
  'tenant.department.read': '查看部门',
  'tenant.department.manage': '维护部门',
  'tenant.member.read': '查看成员',
  'tenant.member.create': '创建成员',
  'tenant.member.update': '维护成员资料',
  'tenant.member.status': '变更成员状态',
  'tenant.member.scope': '替换成员范围',
  'tenant.member.invitation': '续期邀请',
  'tenant.role.read': '查看角色',
  'tenant.role.manage': '维护角色',
}

export function permissionLabels(permissions: WorkspacePermissions): string[] {
  return Array.from(new Set(permissions.actions.map((action) => actionLabels[action] ?? '其他授权')))
}