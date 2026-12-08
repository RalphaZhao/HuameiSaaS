import { apiRequest } from './auth'
import type { VisibleScope } from './workspace'

export type EntityStatus = 'active' | 'disabled'
export type OrganizationKind = 'organizations' | 'stores' | 'departments'

export interface Organization {
  id: string
  code: string
  name: string
  status: EntityStatus
  version: number
}

export interface Store extends Organization {
  organizationId: string
  address: string
  confirmedBy: string
}

export interface Department extends Organization {
  organizationId: string
  storeId: string | null
  scope: 'organization' | 'store'
}

export type EntityRecord = Organization | Store | Department

export interface OrganizationInput {
  code: string
  name: string
}

export interface StoreInput extends OrganizationInput {
  organizationId: string
  address: string
  confirmedBy: string
}

export interface DepartmentInput extends OrganizationInput {
  organizationId: string
  storeId: string | null
  scope: 'organization' | 'store'
}

export type EntityInput = OrganizationInput | StoreInput | DepartmentInput

export interface EntityList {
  items: EntityRecord[]
  total: number
  page: number
  pageSize: number
}

export interface EntityFilters {
  q: string
  status: EntityStatus | ''
  organizationId: string
  page: number
  pageSize: number
}

export interface EntityScope {
  kind: 'tenant' | 'platform'
  tenantId?: string
}

interface EntityResponse {
  item: EntityRecord
}

export const entityStatusLabels: Record<EntityStatus, string> = {
  active: '正常',
  disabled: '停用',
}

function basePath(scope: EntityScope, kind: OrganizationKind): string {
  const prefix = scope.kind === 'tenant'
    ? '/tenant'
    : '/platform/tenants/' + encodeURIComponent(scope.tenantId ?? '')
  return prefix + '/' + kind
}

function write<T>(path: string, method: string, body: object): Promise<T> {
  return apiRequest<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export const entityApi = {
  list: (scope: EntityScope, kind: OrganizationKind, filters: EntityFilters, signal?: AbortSignal) => {
    const path = basePath(scope, kind)
    const params = new URLSearchParams({
      page: String(filters.page),
      pageSize: String(filters.pageSize),
    })
    if (filters.q) params.set('q', filters.q)
    if (filters.status) params.set('status', filters.status)
    if (filters.organizationId) params.set('organizationId', filters.organizationId)
    return apiRequest<EntityList>(path + '?' + params.toString(), { signal })
  },

  create: (scope: EntityScope, kind: OrganizationKind, input: EntityInput) =>
    write<EntityResponse>(basePath(scope, kind), 'POST', input),

  update: (scope: EntityScope, kind: OrganizationKind, id: string, input: EntityInput, version: number) =>
    write<EntityResponse>(basePath(scope, kind) + '/' + encodeURIComponent(id), 'PATCH', { ...input, version }),

  changeStatus: (scope: EntityScope, kind: OrganizationKind, id: string, version: number,
    status: EntityStatus, reason: string) =>
    write<EntityResponse>(basePath(scope, kind) + '/' + encodeURIComponent(id) + '/status', 'POST', {
      version,
      status,
      reason,
    }),
}

export function uniqueOrganizations(scopes: VisibleScope[]): { id: string; name: string }[] {
  const organizations = new Map<string, string>()
  for (const scope of scopes) organizations.set(scope.organizationId, scope.organizationName)
  return Array.from(organizations, ([id, name]) => ({ id, name }))
}

export function uniqueStores(scopes: VisibleScope[], organizationId: string): { id: string; name: string }[] {
  const stores = new Map<string, string>()
  for (const scope of scopes) {
    if (scope.organizationId === organizationId && scope.storeId) stores.set(scope.storeId, scope.storeName ?? scope.storeId)
  }
  return Array.from(stores, ([id, name]) => ({ id, name }))
}