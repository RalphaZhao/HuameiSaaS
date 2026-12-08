import { ApiError, apiBlobRequest, apiRequest } from './auth'
import type { GovernanceAudience } from './security'

export type AuditOutcome = 'success' | 'failed' | 'denied'
export type SnapshotStatus = 'complete' | 'partial' | 'missing' | 'unavailable' | 'available'
export type ExportStatus = 'pending' | 'running' | 'ready' | 'downloaded' | 'failed' | 'expired' | 'revoked'

export interface AuditRecord {
  id: string
  occurredAt: string
  action: string
  outcome: AuditOutcome
  actorName: string | null
  actorType: string
  targetType: string
  targetId: string
  targetName: string | null
  requestId: string
  snapshotStatus: SnapshotStatus
  version: number | null
  policyVersion: number | null
}

export interface RoleVersionSnapshot {
  roleId: string
  roleName?: string
  version: number
}

export interface AuditDetail extends AuditRecord {
  beforeValues: Record<string, unknown> | null
  afterValues: Record<string, unknown> | null
  fullSnapshot: Record<string, unknown> | null
  roleActionVersion: number | null
  roleVersions: RoleVersionSnapshot[]
  authorizationScope: {
    scopeType: string
    organizationId: string | null
    storeId: string | null
    departmentId: string | null
  } | null
  authorizationPeriod: { startsAt: string; endsAt: string } | null
  authorizationSnapshot: Record<string, unknown> | null
  reason: string | null
}

export interface AuditFilters {
  from: string
  to: string
  action: string
  outcome: AuditOutcome | ''
  actor: string
  target: string
  snapshotStatus: SnapshotStatus | ''
  version: string
  page: number
  pageSize: number
}

export interface AuditList {
  items: AuditRecord[]
  total: number
  page: number
  pageSize: number
  permissions: { canRead: boolean; canExport: boolean }
}

function auditBase(audience: GovernanceAudience): string {
  return audience === 'tenant' ? '/tenant/audit-logs' : '/platform/audit-logs'
}

export const auditApi = {
  list: async (audience: GovernanceAudience, filters: AuditFilters, signal?: AbortSignal): Promise<AuditList> => {
    const params = new URLSearchParams({ page: String(filters.page), pageSize: String(filters.pageSize) })
    for (const key of ['from', 'to', 'action', 'outcome', 'actor', 'target', 'snapshotStatus', 'version'] as const) {
      if (filters[key]) params.set(key, filters[key])
    }
    return normalizeAuditList(await apiRequest<unknown>(auditBase(audience) + '?' + params.toString(), { signal }))
  },
  detail: async (audience: GovernanceAudience, id: string, signal?: AbortSignal): Promise<AuditDetail> =>
    normalizeAuditDetail(await apiRequest<unknown>(auditBase(audience) + '/' + encodeURIComponent(id), { signal })),
}

export interface ExportTask {
  id: string
  kind: 'members' | 'audit'
  status: ExportStatus
  createdAt: string
  expiresAt: string | null
  errorCode: string | null
  downloadAvailable: boolean
  downloadCount: number
  maxDownloads: number
}

export interface ExportTaskList {
  items: ExportTask[]
  permissions: { canGenerate: boolean; canDownload: boolean; canRevoke: boolean }
}

export interface ExportContext {
  audience: GovernanceAudience
  tenantId?: string
  kind: 'members' | 'audit'
}

function exportBase(context: ExportContext): string {
  if (context.kind === 'members') {
    return context.audience === 'tenant'
      ? '/tenant/members/exports'
      : '/platform/tenants/' + encodeURIComponent(context.tenantId ?? '') + '/members/exports'
  }
  return auditBase(context.audience) + '/exports'
}

export const exportApi = {
  list: async (context: ExportContext, signal?: AbortSignal): Promise<ExportTaskList> =>
    normalizeExportList(await apiRequest<unknown>(exportBase(context), { signal })),
  create: async (context: ExportContext): Promise<ExportTask> => {
    const data = await apiRequest<unknown>(exportBase(context), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
    })
    return normalizeExportTask(data)
  },
  revoke: async (context: ExportContext, id: string, reason: string): Promise<ExportTask> => {
    const data = await apiRequest<unknown>(exportBase(context) + '/' + encodeURIComponent(id) + '/revoke', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason }),
    })
    return normalizeExportTask(data)
  },
  download: (context: ExportContext, id: string): Promise<Blob> =>
    apiBlobRequest(exportBase(context) + '/' + encodeURIComponent(id) + '/download'),
}

export const exportStatusLabels: Record<ExportStatus, string> = {
  pending: '等待生成',
  running: '正在生成',
  ready: '可下载',
  downloaded: '已下载',
  failed: '生成失败',
  expired: '已过期',
  revoked: '已撤销',
}

function normalizeAuditList(value: unknown): AuditList {
  const record = objectValue(value)
  const permissionRecord = objectValue(record.permissions)
  return {
    items: Array.isArray(record.items) ? record.items.map(normalizeAuditRecord) : [],
    total: numberValue(record.total) ?? 0,
    page: numberValue(record.page) ?? 1,
    pageSize: numberValue(record.pageSize) ?? numberValue(record.page_size) ?? 20,
    permissions: {
      canRead: booleanValue(permissionRecord.canRead, true),
      canExport: booleanValue(permissionRecord.canExport, false),
    },
  }
}

function normalizeAuditRecord(value: unknown): AuditRecord {
  const record = objectValue(value)
  const outcome = stringValue(record.outcome)
  const snapshot = normalizeSnapshot(record.snapshotStatus ?? record.snapshot_status)
  return {
    id: stringValue(record.id) ?? '',
    occurredAt: stringValue(record.occurredAt) ?? stringValue(record.happenedAt)
      ?? stringValue(record.happened_at) ?? '',
    action: stringValue(record.action) ?? '未知操作',
    outcome: outcome === 'failed' || outcome === 'denied' ? outcome : 'success',
    actorName: stringValue(record.actorName) ?? stringValue(record.actor_name) ?? null,
    actorType: stringValue(record.actorType) ?? stringValue(record.actor_type) ?? 'system',
    targetType: stringValue(record.targetType) ?? stringValue(record.target_type) ?? 'resource',
    targetId: stringValue(record.targetId) ?? stringValue(record.target_id) ?? '',
    targetName: stringValue(record.targetName) ?? stringValue(record.target_name) ?? null,
    requestId: stringValue(record.requestId) ?? stringValue(record.request_id) ?? '',
    snapshotStatus: snapshot,
    version: numberValue(record.version) ?? null,
    policyVersion: numberValue(record.policyVersion) ?? numberValue(record.policy_version) ?? null,
  }
}

function normalizeAuditDetail(value: unknown): AuditDetail {
  const record = objectValue(value)
  const summary = normalizeAuditRecord(value)
  const roleVersions = Array.isArray(record.roleVersions)
    ? record.roleVersions.map(normalizeRoleVersion)
    : Array.isArray(record.role_versions) ? record.role_versions.map(normalizeRoleVersion) : []
  return {
    ...summary,
    beforeValues: objectOrNull(record.beforeValues ?? record.before_values),
    afterValues: objectOrNull(record.afterValues ?? record.after_values),
    fullSnapshot: objectOrNull(record.fullSnapshot ?? record.full_snapshot),
    roleActionVersion: numberValue(record.roleActionVersion) ?? numberValue(record.role_action_version) ?? null,
    roleVersions,
    authorizationScope: normalizeAuthorizationScope(record.authorizationScope ?? record.authorization_scope),
    authorizationPeriod: normalizeAuthorizationPeriod(record.authorizationPeriod ?? record.authorization_period),
    authorizationSnapshot: objectOrNull(record.authorizationSnapshot ?? record.authorization_snapshot),
    reason: stringValue(record.reason) ?? null,
  }
}

function normalizeRoleVersion(value: unknown): RoleVersionSnapshot {
  const record = objectValue(value)
  return {
    roleId: stringValue(record.roleId) ?? stringValue(record.role_id) ?? '',
    roleName: stringValue(record.roleName) ?? stringValue(record.role_name),
    version: numberValue(record.version) ?? 0,
  }
}

function normalizeAuthorizationScope(value: unknown): AuditDetail['authorizationScope'] {
  const record = objectValue(value)
  if (Object.keys(record).length === 0) return null
  return {
    scopeType: stringValue(record.scopeType) ?? stringValue(record.scope_type) ?? 'unknown',
    organizationId: stringValue(record.organizationId) ?? stringValue(record.organization_id) ?? null,
    storeId: stringValue(record.storeId) ?? stringValue(record.store_id) ?? null,
    departmentId: stringValue(record.departmentId) ?? stringValue(record.department_id) ?? null,
  }
}

function normalizeAuthorizationPeriod(value: unknown): AuditDetail['authorizationPeriod'] {
  const record = objectValue(value)
  const startsAt = stringValue(record.startsAt) ?? stringValue(record.starts_at)
  const endsAt = stringValue(record.endsAt) ?? stringValue(record.ends_at)
  return startsAt && endsAt ? { startsAt, endsAt } : null
}

function normalizeExportList(value: unknown): ExportTaskList {
  const record = objectValue(value)
  const permissionRecord = objectValue(record.permissions)
  return {
    items: Array.isArray(record.items) ? record.items.map(normalizeExportTask) : [],
    permissions: {
      canGenerate: booleanValue(permissionRecord.canGenerate, false),
      canDownload: booleanValue(permissionRecord.canDownload, false),
      canRevoke: booleanValue(permissionRecord.canRevoke, false),
    },
  }
}

function normalizeExportTask(value: unknown): ExportTask {
  const record = objectValue(value)
  const kind = stringValue(record.kind)
  const status = stringValue(record.status)
  const normalizedKind: ExportTask['kind'] = kind === 'audit' || kind === 'audit_events' ? 'audit' : 'members'
  const normalizedStatus: ExportStatus = status === 'running' || status === 'ready' || status === 'downloaded'
    || status === 'failed' || status === 'expired' || status === 'revoked' ? status : 'pending'
  const downloadCount = numberValue(record.downloadCount) ?? numberValue(record.download_count) ?? 0
  const maxDownloads = numberValue(record.maxDownloads) ?? numberValue(record.max_downloads) ?? 1
  return {
    id: stringValue(record.id) ?? '',
    kind: normalizedKind,
    status: normalizedStatus,
    createdAt: stringValue(record.createdAt) ?? stringValue(record.created_at) ?? '',
    expiresAt: stringValue(record.expiresAt) ?? stringValue(record.expires_at) ?? null,
    errorCode: stringValue(record.errorCode) ?? stringValue(record.error_code) ?? null,
    downloadAvailable: booleanValue(record.downloadAvailable, normalizedStatus === 'ready' && downloadCount < maxDownloads),
    downloadCount,
    maxDownloads,
  }
}

function normalizeSnapshot(value: unknown): SnapshotStatus {
  return value === 'complete' || value === 'partial' || value === 'missing'
    || value === 'unavailable' || value === 'available' ? value : 'missing'
}

function objectValue(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? value as Record<string, unknown> : {}
}

function objectOrNull(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' ? value as Record<string, unknown> : null
}

function stringValue(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}

function numberValue(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function booleanValue(value: unknown, fallback: boolean): boolean {
  return typeof value === 'boolean' ? value : fallback
}

export function auditError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return '登录状态已失效，请重新登录当前后台。'
    if (error.status === 403) return '当前账号无权查看该操作记录。'
    if (error.status === 404) return '操作记录或导出任务不存在。'
    if (error.status === 409) return '操作记录状态已变化，请刷新后重试。'
    if (error.status === 428) return '该操作需要身份复核，请完成安全验证后重试。'
    if (error.status === 503) return '安全审计服务暂时不可用，请稍后重试。'
  }
  return '安全审计请求失败，请稍后重试。'
}
