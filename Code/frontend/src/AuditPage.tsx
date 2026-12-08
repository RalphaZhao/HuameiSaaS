import { useEffect, useState, type FormEvent } from 'react'
import { ApiError } from './auth'
import {
  auditApi,
  auditError,
  type AuditDetail,
  type AuditFilters,
  type AuditList,
  type AuditOutcome,
  type SnapshotStatus,
} from './audit'
import { CsvExportPanel } from './CsvExportPanel'
import type { GovernanceAudience } from './security'

const pageSize = 20
const initialList: AuditList = {
  items: [], total: 0, page: 1, pageSize,
  permissions: { canRead: false, canExport: false },
  permissionEnvelope: false,
}
const emptyFilters: AuditFilters = {
  from: '', to: '', action: '', outcome: '', actor: '', target: '',
  snapshotStatus: '', roleVersion: '', policyVersion: '', page: 1, pageSize,
}
const outcomeLabels: Record<AuditOutcome, string> = {
  success: '成功', failed: '失败', denied: '拒绝', rejected: '已拒绝', unknown: '未知结果',
}
const actorTypeLabels: Record<string, string> = {
  platform: '平台账号', platform_account: '平台账号', tenant: '租户成员', tenant_member: '租户成员', system: '系统',
}
const scopeTypeLabels: Record<string, string> = {
  tenant: '全租户', organization: '机构', store: '门店', department: '部门',
}
const snapshotLabels: Record<SnapshotStatus, string> = {
  complete: '快照完整', partial: '快照部分缺失', missing: '历史快照缺失',
  unavailable: '无权查看快照', available: '快照可用',
}

export function AuditPage({ audience, onExpired, fallbackCanRead = true, fallbackCanExport = false }: {
  audience: GovernanceAudience
  onExpired: () => void
  fallbackCanRead?: boolean
  fallbackCanExport?: boolean
}) {
  const [filters, setFilters] = useState<AuditFilters>(emptyFilters)
  const [draft, setDraft] = useState<AuditFilters>(emptyFilters)
  const [result, setResult] = useState<AuditList>(initialList)
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [detail, setDetail] = useState<AuditDetail>()
  const [detailPending, setDetailPending] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    setPending(true)
    setError('')
    auditApi.list(audience, filters, controller.signal).then((data) => {
      setResult(data.permissionEnvelope ? data : {
        ...data, permissions: { canRead: fallbackCanRead, canExport: fallbackCanExport },
      })
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(auditError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [audience, fallbackCanExport, fallbackCanRead, filters, onExpired, revision])

  function update<K extends keyof AuditFilters>(key: K, value: AuditFilters[K]) {
    setDraft((current) => ({ ...current, [key]: value }))
  }

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFilters({ ...draft, from: toUtcIso(draft.from), to: toUtcIso(draft.to), page: 1 })
  }

  async function openDetail(id: string) {
    setDetailPending(true)
    setError('')
    try {
      setDetail(await auditApi.detail(audience, id))
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(auditError(failure))
    } finally {
      setDetailPending(false)
    }
  }

  const pages = Math.max(1, Math.ceil(result.total / result.pageSize))
  return <section className="panel audit-page" aria-labelledby="audit-heading">
    <div className="panel-heading"><div><p className="eyebrow">不可变操作记录</p><h2 id="audit-heading">操作记录</h2></div>
      <button className="quiet-button" onClick={() => setRevision((value) => value + 1)}>刷新列表</button></div>
    <form className="tenant-filters audit-filters" onSubmit={search}>
      <label>开始时间<input type="datetime-local" value={draft.from} onChange={(event) => update('from', event.target.value)} /></label>
      <label>结束时间<input type="datetime-local" value={draft.to} onChange={(event) => update('to', event.target.value)} /></label>
      <label>动作<input value={draft.action} onChange={(event) => update('action', event.target.value)} /></label>
      <label>结果<select value={draft.outcome} onChange={(event) => update('outcome', event.target.value as AuditOutcome | '')}>
        <option value="">全部结果</option><option value="success">成功</option><option value="failed">失败</option>
        <option value="denied">拒绝</option><option value="rejected">已拒绝</option><option value="unknown">未知结果</option>
      </select></label>
      <label>执行人<input value={draft.actor} onChange={(event) => update('actor', event.target.value)} /></label>
      <label>对象<input value={draft.target} onChange={(event) => update('target', event.target.value)} /></label>
      <label>快照<select value={draft.snapshotStatus} onChange={(event) => update('snapshotStatus', event.target.value as SnapshotStatus | '')}>
        <option value="">全部快照</option><option value="complete">完整</option><option value="partial">部分缺失</option>
        <option value="missing">历史缺失</option><option value="unavailable">无权查看</option>
      </select></label>
      <label>角色版本<input type="number" min={0} value={draft.roleVersion} onChange={(event) => update('roleVersion', event.target.value)} /></label>
      <label>策略版本<input type="number" min={0} value={draft.policyVersion} onChange={(event) => update('policyVersion', event.target.value)} /></label>
      <div className="filter-actions"><button className="primary-button" disabled={pending}>查询</button>
        <button type="button" className="quiet-button" onClick={() => { setDraft(emptyFilters); setFilters(emptyFilters) }}>重置</button></div>
    </form>
    {pending && <p role="status">正在加载操作记录</p>}
    {error && <p className="auth-error" role="alert">{error}</p>}
    {!pending && !error && !result.permissions.canRead && <p className="permission-note" role="alert">当前账号无权限查看操作记录。</p>}
    {!pending && !error && result.permissions.canRead && result.items.length === 0 && <p className="empty-inline">暂无符合条件的操作记录。</p>}
    {!pending && !error && result.permissions.canRead && result.items.length > 0 && <div className="tenant-table-wrap"><table className="tenant-table">
      <thead><tr><th>时间</th><th>动作</th><th>结果</th><th>执行人</th><th>对象</th><th>快照</th><th>操作</th></tr></thead>
      <tbody>{result.items.map((item) => <tr key={item.id}>
        <td>{formatDate(item.occurredAt)}</td><td>{item.action}</td><td>{outcomeLabels[item.outcome]}</td>
        <td>{item.actorName || '未记录'}<div className="cell-subtitle">{actorTypeLabels[item.actorType] ?? '其他身份'}</div></td>
        <td>{item.targetName || item.targetType}<div className="cell-subtitle">{item.targetId}</div></td>
        <td>{snapshotLabels[item.snapshotStatus]}</td>
        <td><button className="quiet-button" onClick={() => openDetail(item.id)}>详情</button></td>
      </tr>)}</tbody>
    </table></div>}
    {result.total > 0 && <div className="pagination"><span>共 {result.total} 条</span><div>
      <button className="quiet-button" disabled={result.page <= 1} onClick={() => setFilters((current) => ({ ...current, page: current.page - 1 }))}>上一页</button>
      <span>第 {result.page} / {pages} 页</span>
      <button className="quiet-button" disabled={result.page >= pages} onClick={() => setFilters((current) => ({ ...current, page: current.page + 1 }))}>下一页</button>
    </div></div>}
    {detailPending && <p role="status">正在加载审计详情</p>}
    {detail && <AuditDetailPanel detail={detail} onClose={() => setDetail(undefined)} />}
    {result.permissions.canRead && result.permissions.canExport && <CsvExportPanel context={{ audience, kind: 'audit' }}
      canGenerate canDownload canRevoke onExpired={onExpired} />}
  </section>
}

function AuditDetailPanel({ detail, onClose }: { detail: AuditDetail; onClose: () => void }) {
  return <section className="detail-section audit-detail" aria-labelledby="audit-detail-heading">
    <div className="section-heading"><div><h3 id="audit-detail-heading">操作详情</h3><p>{detail.action} · {outcomeLabels[detail.outcome]}</p></div>
      <button className="quiet-button" onClick={onClose}>关闭</button></div>
    <dl className="service-grid">
      <div><dt>执行人</dt><dd>{detail.actorName || '未记录'}（{actorTypeLabels[detail.actorType] ?? '其他身份'}）</dd></div>
      <div><dt>对象</dt><dd>{detail.targetName || detail.targetId}</dd></div>
      <div><dt>请求 ID</dt><dd>{detail.requestId}</dd></div><div><dt>对象版本</dt><dd>{detail.version ?? '—'}</dd></div>
      <div><dt>角色动作版本</dt><dd>{detail.roleActionVersion ?? '—'}</dd></div><div><dt>原因</dt><dd>{detail.reason || '—'}</dd></div>
    </dl>
    {detail.snapshotStatus !== 'complete' && detail.snapshotStatus !== 'available'
      && <p className="risk-banner" role="status">{snapshotMessage(detail.snapshotStatus)}</p>}
    {detail.beforeValues && <ValueBlock title="修改前字段值" value={detail.beforeValues} />}
    {detail.afterValues && <ValueBlock title="修改后字段值" value={detail.afterValues} />}
    {detail.fullSnapshot && <ValueBlock title="完整快照" value={detail.fullSnapshot} />}
    {detail.authorizationScope && <p>授权范围：{scopeTypeLabels[detail.authorizationScope.scopeType] ?? '其他范围'}
      {detail.authorizationScope.scopeType !== 'tenant' && ` / ${detail.authorizationScope.organizationId ?? '—'} / ${detail.authorizationScope.storeId ?? '—'} / ${detail.authorizationScope.departmentId ?? '—'}`}</p>}
    {detail.authorizationPeriod && <p>授权期限：{formatDate(detail.authorizationPeriod.startsAt)} 至 {formatDate(detail.authorizationPeriod.endsAt)}</p>}
    {detail.roleVersions.length > 0 && <div className="audit-values"><h4>角色动作版本</h4><ul>{detail.roleVersions.map((role) => <li key={role.roleId}>
      {role.roleName || role.roleId} · v{role.version}
    </li>)}</ul></div>}
    {detail.authorizationSnapshot && <ValueBlock title="授权范围快照" value={detail.authorizationSnapshot} />}
  </section>
}

function ValueBlock({ title, value }: { title: string; value: Record<string, unknown> }) {
  return <div className="audit-values"><h4>{title}</h4><pre>{JSON.stringify(value, null, 2)}</pre></div>
}

function snapshotMessage(status: SnapshotStatus): string {
  if (status === 'partial') return '历史快照不完整，仅展示已采集的字段值。'
  if (status === 'unavailable') return '当前账号无权查看该历史快照。'
  return '该历史记录未采集字段快照，无法展示修改前后的值。'
}

const formatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'medium' })
function formatDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : formatter.format(date)
}

function toUtcIso(value: string): string {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toISOString()
}
