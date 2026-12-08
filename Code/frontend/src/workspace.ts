import { apiRequest, type Account } from './auth'
import type { MenuGroup, Page } from './pages'
import type { TenantStatus } from './tenants'

export interface VisibleScope {
  id: string
  organizationId: string
  organizationName: string
  storeId: string | null
  storeName: string | null
  departmentId: string | null
  departmentName: string | null
}

export interface WorkspacePermissions {
  canReadOrganizations: boolean
  canManageOrganizations: boolean
  canReadStores: boolean
  canManageStores: boolean
  canReadDepartments: boolean
  canManageDepartments: boolean
  canReadMembers: boolean
  canManageMembers: boolean
  canInviteMembers: boolean
  canRenewInvitations: boolean
  canChangeMemberStatus: boolean
  canReplaceMemberGrants: boolean
  canManageSessions: boolean
}

export interface TenantWorkspace {
  account: Account
  tenant: {
    id: string
    code: string
    name: string
    status: TenantStatus
  }
  permissions: WorkspacePermissions
  visibleScopes: VisibleScope[]
}

export interface OverviewStats {
  tenantCount?: number
  organizationCount: number
  storeCount: number
  departmentCount: number
  memberCount: number
  visibleScopeCount: number
}

export interface OverviewIdentity {
  accountId: string
  username: string
  displayName: string
  audience: 'platform' | 'tenant'
  tenantCode?: string
  tenantName?: string
}

export interface AuthorizationSummary {
  name: string
  scope: string
  status: string
}

export interface OverviewData {
  scopeLabel: string
  stats: OverviewStats
  identity: OverviewIdentity
  authorizations: AuthorizationSummary[]
  permissions: string[]
}

export const tenantHomePage: Page = {
  path: '/tenant/overview',
  title: '租户总览',
  name: 'tenant-overview',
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

  const groups: MenuGroup[] = [
    { name: '工作台', icon: 'grid', pages: [tenantHomePage] },
  ]
  if (organizationPages.length > 0) {
    groups.push({ name: '机构与部门', icon: 'building', pages: organizationPages })
  }
  const memberPages: Page[] = []
  if (permissions.canReadMembers || permissions.canManageMembers) {
    memberPages.push({ path: '/tenant/members', title: '成员与账号', name: 'tenant-members' })
  }
  if (permissions.canManageSessions) {
    memberPages.push({ path: '/tenant/sessions', title: '本人会话', name: 'tenant-sessions' })
  }
  if (memberPages.length > 0) {
    groups.push({ name: '成员与安全', icon: 'users', pages: memberPages })
  }
  return groups
}

export const workspaceApi = {
  get: (signal?: AbortSignal) => apiRequest<TenantWorkspace>('/tenant/workspace', { signal }),
}

export const overviewApi = {
  platform: (signal?: AbortSignal) => apiRequest<OverviewData>('/platform/overview', { signal }),
  tenant: (signal?: AbortSignal) => apiRequest<OverviewData>('/tenant/overview', { signal }),
}

export function permissionLabels(permissions: WorkspacePermissions): string[] {
  const labels: string[] = []
  if (permissions.canManageOrganizations) labels.push('维护机构')
  if (permissions.canManageStores) labels.push('维护门店')
  if (permissions.canManageDepartments) labels.push('维护部门')
  if (permissions.canReadMembers) labels.push('查看成员')
  if (permissions.canManageMembers) labels.push('维护成员')
  if (permissions.canInviteMembers) labels.push('邀请成员')
  if (permissions.canRenewInvitations) labels.push('续期邀请')
  if (permissions.canChangeMemberStatus) labels.push('变更成员状态')
  if (permissions.canReplaceMemberGrants) labels.push('替换成员范围')
  if (permissions.canManageSessions) labels.push('管理本人会话')
  return labels
}