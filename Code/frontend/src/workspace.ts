import { apiRequest, type Account } from './auth'
import { entityApi, type EntityRecord, type EntityScope, type OrganizationKind } from './organizations'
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

export type ScopeType = 'tenant' | 'organization' | 'store' | 'department'

export interface VisibleScope {
  id: string
  scopeType: ScopeType
  organizationId: string | null
  organizationName: string
  storeId: string | null
  storeName: string | null
  departmentId: string | null
  departmentName: string | null
}

export interface SelectableScope extends VisibleScope {
  scopeType: 'organization' | 'store' | 'department'
  organizationId: string
}

interface VisibleScopePayload {
  scopeType?: ScopeType
  organizationId?: string | null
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
  scopeOptions: SelectableScope[]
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
  return permissions.canManageOrganizations
    && permissions.actions.includes('tenant.organization.create')
    && scopes.some((scope) => scope.scopeType === 'tenant')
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
    if (permissions.actions.includes('access.effective.check')) {
      securityPages.push({ path: '/tenant/effective-permissions', title: '有效权限检查', name: 'tenant-effective-permissions' })
    }
  }
  if (permissions.actions.includes('tenant.role.read')) {
    securityPages.push({ path: '/tenant/roles', title: '角色与权限', name: 'tenant-roles' })
  }
  securityPages.push({ path: '/tenant/sessions', title: '本人会话', name: 'tenant-sessions' })
  if (permissions.actions.some((action) => action === 'tenant.security.policy.read' || action === 'security.policy.read')) {
    securityPages.push({ path: '/tenant/security', title: '安全策略', name: 'tenant-security' })
  }
  if (permissions.actions.some((action) => action === 'tenant.audit.read' || action === 'audit.read')) {
    securityPages.push({ path: '/tenant/audit', title: '操作记录', name: 'tenant-audit' })
  }
  groups.push({ name: '成员与安全', icon: 'users', pages: securityPages })
  return groups
}

interface ScopeCatalog {
  organizations: EntityRecord[]
  stores: EntityRecord[]
  departments: EntityRecord[]
  organizationNames: Map<string, string>
  storeNames: Map<string, string>
  departmentNames: Map<string, string>
}

const scopeCatalogCache = new Map<string, Promise<ScopeCatalog>>()

export function clearScopeNameCache(): void {
  scopeCatalogCache.clear()
}

async function loadAllEntities(kind: OrganizationKind, entityScope: EntityScope = { kind: 'tenant' }): Promise<EntityRecord[]> {
  const items: EntityRecord[] = []
  let page = 1
  while (true) {
    const result = await entityApi.list(entityScope, kind, {
      q: '', status: '', page, pageSize: 100,
    })
    items.push(...result.items)
    if (items.length >= result.total || result.items.length === 0) return items
    page += 1
  }
}

function emptyCatalog(): ScopeCatalog {
  return {
    organizations: [], stores: [], departments: [],
    organizationNames: new Map(), storeNames: new Map(), departmentNames: new Map(),
  }
}

async function resolveScopeCatalog(payload: WorkspacePayload): Promise<ScopeCatalog> {
  const permissions = payload.permissions
  const readable = [permissions.canReadOrganizations, permissions.canReadStores, permissions.canReadDepartments]
  const cacheKey = `${payload.tenant.id}:${readable.map((value) => value ? '1' : '0').join('')}`
  const cached = scopeCatalogCache.get(cacheKey)
  if (cached) return cached

  const request = Promise.all([
    permissions.canReadOrganizations ? loadAllEntities('organizations').catch(() => []) : Promise.resolve([]),
    permissions.canReadStores ? loadAllEntities('stores').catch(() => []) : Promise.resolve([]),
    permissions.canReadDepartments ? loadAllEntities('departments').catch(() => []) : Promise.resolve([]),
  ]).then(([organizations, stores, departments]) => {
    const catalog = emptyCatalog()
    catalog.organizations = organizations
    catalog.stores = stores
    catalog.departments = departments
    for (const item of organizations) catalog.organizationNames.set(item.id, item.name)
    for (const item of stores) catalog.storeNames.set(item.id, item.name)
    for (const item of departments) catalog.departmentNames.set(item.id, item.name)
    return catalog
  })
  scopeCatalogCache.set(cacheKey, request)
  return request
}

function scopeId(scopeType: ScopeType, organizationId: string | null, storeId: string | null, departmentId: string | null): string {
  if (scopeType === 'tenant') return 'tenant'
  return [scopeType, organizationId ?? 'unknown', storeId ?? '-', departmentId ?? '-'].join(':')
}

export async function loadPlatformScopeOptions(tenantId: string): Promise<SelectableScope[]> {
  const scope: EntityScope = { kind: 'platform', tenantId }
  const [organizations, stores, departments] = await Promise.all([
    loadAllEntities('organizations', scope).catch(() => []),
    loadAllEntities('stores', scope).catch(() => []),
    loadAllEntities('departments', scope).catch(() => []),
  ])
  const catalog = emptyCatalog()
  catalog.organizations = organizations
  catalog.stores = stores
  catalog.departments = departments
  for (const item of organizations) catalog.organizationNames.set(item.id, item.name)
  for (const item of stores) catalog.storeNames.set(item.id, item.name)
  for (const item of departments) catalog.departmentNames.set(item.id, item.name)
  return catalogOptions(catalog)
}
function normalizeScope(scope: VisibleScopePayload, index: number, catalog: ScopeCatalog): VisibleScope {
  const scopeType = scope.scopeType ?? 'organization'
  const organizationId = scope.organizationId ?? null
  if (scopeType === 'tenant') {
    return {
      id: 'tenant', scopeType, organizationId: null, organizationName: '全租户',
      storeId: null, storeName: null, departmentId: null, departmentName: null,
    }
  }
  return {
    id: scopeId(scopeType, organizationId, scope.storeId, scope.departmentId),
    scopeType,
    organizationId,
    organizationName: organizationId
      ? catalog.organizationNames.get(organizationId) ?? `机构 ${index + 1}`
      : `机构 ${index + 1}`,
    storeId: scope.storeId,
    storeName: scope.storeId ? catalog.storeNames.get(scope.storeId) ?? `门店 ${index + 1}` : null,
    departmentId: scope.departmentId,
    departmentName: scope.departmentId ? catalog.departmentNames.get(scope.departmentId) ?? `部门 ${index + 1}` : null,
  }
}

function catalogOptions(catalog: ScopeCatalog): SelectableScope[] {
  const options: SelectableScope[] = []
  for (const item of catalog.organizations) {
    options.push({
      id: scopeId('organization', item.id, null, null), scopeType: 'organization',
      organizationId: item.id, organizationName: item.name,
      storeId: null, storeName: null, departmentId: null, departmentName: null,
    })
  }
  for (const item of catalog.stores) {
    if (!('organizationId' in item)) continue
    options.push({
      id: scopeId('store', item.organizationId, item.id, null), scopeType: 'store',
      organizationId: item.organizationId,
      organizationName: catalog.organizationNames.get(item.organizationId) ?? '所属机构',
      storeId: item.id, storeName: item.name, departmentId: null, departmentName: null,
    })
  }
  for (const item of catalog.departments) {
    if (!('storeId' in item)) continue
    options.push({
      id: scopeId('department', item.organizationId, item.storeId, item.id), scopeType: 'department',
      organizationId: item.organizationId,
      organizationName: catalog.organizationNames.get(item.organizationId) ?? '所属机构',
      storeId: item.storeId,
      storeName: item.storeId ? catalog.storeNames.get(item.storeId) ?? '所属门店' : null,
      departmentId: item.id, departmentName: item.name,
    })
  }
  return options
}

function normalizeWorkspace(payload: WorkspacePayload, catalog: ScopeCatalog): TenantWorkspace {
  const visibleScopes = payload.visibleScopes.map((scope, index) => normalizeScope(scope, index, catalog))
  const options = catalogOptions(catalog)
  for (const scope of visibleScopes) {
    if (scope.scopeType !== 'tenant' && scope.organizationId && !options.some((option) => option.id === scope.id)) {
      options.push({ ...scope, scopeType: scope.scopeType, organizationId: scope.organizationId })
    }
  }
  return { ...payload, visibleScopes, scopeOptions: options }
}

async function workspaceRequest(path: string, resolveNames: boolean, signal?: AbortSignal): Promise<TenantWorkspace> {
  const payload = await apiRequest<WorkspacePayload>(path, { signal })
  const catalog = resolveNames ? await resolveScopeCatalog(payload) : emptyCatalog()
  return normalizeWorkspace(payload, catalog)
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
