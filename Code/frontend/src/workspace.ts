import { apiRequest, type Account } from './auth'
import { entityApi, type EntityRecord, type OrganizationKind } from './organizations'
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

export function canCreateOrganization(permissions: WorkspacePermissions, scopes: VisibleScope[]): boolean {
  return permissions.canManageOrganizations && scopes.some((scope) => scope.storeId === null && scope.departmentId === null)
}

export function tenantGroups(workspace: TenantWorkspace): MenuGroup[] {
  const permissions = workspace.permissions
  const organizationPages: Page[] = []
  if (permissions.canReadOrganizations) {
    organizationPages.push({ path: '/tenant/organizations', title: '机构', name: 'tenant-organizations' })
  }
  if (permissions.canReadStores) {
    organizationPages.push({ path: '/tenant/stores', title: '门店', name: 'tenant-stores' })
  }
  if (permissions.canReadDepartments) {
    organizationPages.push({ path: '/tenant/departments', title: '部门', name: 'tenant-departments' })
  }

  const groups: MenuGroup[] = [{ name: '工作台', icon: 'grid', pages: [tenantHomePage] }]
  if (organizationPages.length > 0) {
    groups.push({ name: '机构与部门', icon: 'building', pages: organizationPages })
  }
  const securityPages: Page[] = []
  if (permissions.canReadMembers) {
    securityPages.push({ path: '/tenant/members', title: '成员与账号', name: 'tenant-members' })
  }
  securityPages.push({ path: '/tenant/sessions', title: '本人会话', name: 'tenant-sessions' })
  groups.push({ name: '成员与安全', icon: 'users', pages: securityPages })
  return groups
}

interface ScopeNames {
  organizations: Map<string, string>
  stores: Map<string, string>
  departments: Map<string, string>
}

const scopeNameCache = new Map<string, Promise<ScopeNames>>()

export function clearScopeNameCache(): void {
  scopeNameCache.clear()
}

async function loadAllEntities(kind: OrganizationKind): Promise<EntityRecord[]> {
  const items: EntityRecord[] = []
  let page = 1
  while (true) {
    const result = await entityApi.list({ kind: 'tenant' }, kind, {
      q: '', status: '', page, pageSize: 100,
    })
    items.push(...result.items)
    if (items.length >= result.total || result.items.length === 0) return items
    page += 1
  }
}
async function resolveScopeNames(payload: WorkspacePayload): Promise<ScopeNames> {
  const permissions = payload.permissions
  const readable = [permissions.canReadOrganizations, permissions.canReadStores, permissions.canReadDepartments]
  const cacheKey = `${payload.tenant.id}:${readable.map((value) => value ? '1' : '0').join('')}`
  const cached = scopeNameCache.get(cacheKey)
  if (cached) return cached

  const request = Promise.all([
    permissions.canReadOrganizations ? loadAllEntities('organizations').catch(() => []) : Promise.resolve([]),
    permissions.canReadStores ? loadAllEntities('stores').catch(() => []) : Promise.resolve([]),
    permissions.canReadDepartments ? loadAllEntities('departments').catch(() => []) : Promise.resolve([]),
  ]).then(([organizations, stores, departments]) => {
    const names: ScopeNames = { organizations: new Map(), stores: new Map(), departments: new Map() }
    for (const item of organizations) names.organizations.set(item.id, item.name)
    for (const item of stores) names.stores.set(item.id, item.name)
    for (const item of departments) names.departments.set(item.id, item.name)
    return names
  })
  scopeNameCache.set(cacheKey, request)
  return request
}

function normalizeScope(scope: VisibleScopePayload, index: number, names: ScopeNames): VisibleScope {
  return {
    id: `${scope.organizationId}:${scope.storeId ?? ''}:${scope.departmentId ?? ''}`,
    organizationId: scope.organizationId,
    organizationName: names.organizations.get(scope.organizationId) ?? `机构 ${index + 1}`,
    storeId: scope.storeId,
    storeName: scope.storeId ? names.stores.get(scope.storeId) ?? `门店 ${index + 1}` : null,
    departmentId: scope.departmentId,
    departmentName: scope.departmentId ? names.departments.get(scope.departmentId) ?? `部门 ${index + 1}` : null,
  }
}

function normalizeWorkspace(payload: WorkspacePayload, names: ScopeNames): TenantWorkspace {
  return { ...payload, visibleScopes: payload.visibleScopes.map((scope, index) => normalizeScope(scope, index, names)) }
}

async function workspaceRequest(path: string, resolveNames: boolean, signal?: AbortSignal): Promise<TenantWorkspace> {
  const payload = await apiRequest<WorkspacePayload>(path, { signal })
  const names = resolveNames
    ? await resolveScopeNames(payload)
    : { organizations: new Map(), stores: new Map(), departments: new Map() } as ScopeNames
  return normalizeWorkspace(payload, names)
}

export const workspaceApi = {
  get: (signal?: AbortSignal) => workspaceRequest('/tenant/workspace', true, signal),
  platformTenant: (tenantId: string, signal?: AbortSignal) =>
    workspaceRequest('/platform/tenants/' + encodeURIComponent(tenantId) + '/workspace', false, signal),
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