import { useEffect, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ApiError } from './auth'
import { TenantDetail, type DetailTab } from './TenantDetail'
import { TenantOnboarding } from './TenantOnboarding'
import {
  handleTenantError,
  tenantApi,
  tenantError,
  tenantStatuses,
  type Tenant,
  type TenantList,
  type TenantStatus,
} from './tenants'

const pageSize = 20
const emptyList: TenantList = { items: [], total: 0, page: 1, pageSize }

function detailTab(value: string | null): DetailTab {
  return value === 'organization' || value === 'members' ? value : 'service'
}

export function TenantsPage({ onExpired }: { onExpired: () => void }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const [creating, setCreating] = useState(false)
  const tenantId = searchParams.get('tenantId')

  function openTenant(id: string) {
    setSearchParams({ tenantId: id })
  }

  function created(id: string) {
    setCreating(false)
    setSearchParams({ tenantId: id, tab: 'members' })
  }

  if (creating) {
    return <TenantOnboarding onCancel={() => setCreating(false)} onCreated={created} onExpired={onExpired} />
  }

  if (tenantId) {
    return (
      <TenantDetail
        tenantId={tenantId}
        tab={detailTab(searchParams.get('tab'))}
        onTabChange={(nextTab) => setSearchParams({ tenantId, tab: nextTab })}
        onBack={() => setSearchParams({})}
        onExpired={onExpired}
      />
    )
  }

  return <TenantListPage onExpired={onExpired} onOpen={openTenant} onCreate={() => setCreating(true)} />
}

function TenantListPage({ onExpired, onOpen, onCreate }: {
  onExpired: () => void
  onOpen: (id: string) => void
  onCreate: () => void
}) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<TenantStatus | ''>('')
  const [filters, setFilters] = useState({ q: '', status: '' as TenantStatus | '', page: 1, pageSize })
  const [result, setResult] = useState<TenantList>(emptyList)
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [capability, setCapability] = useState<boolean>()
  const [capabilityError, setCapabilityError] = useState('')
  const [capabilityRevision, setCapabilityRevision] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setPending(true)
    setError('')
    tenantApi.list(filters, controller.signal).then(setResult).catch((failure: unknown) => {
      if (!controller.signal.aborted) handleTenantError(failure, onExpired, setError)
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [filters, onExpired, revision])

  useEffect(() => {
    const controller = new AbortController()
    setCapability(undefined)
    setCapabilityError('')
    tenantApi.capabilities(controller.signal).then((data) => {
      setCapability(data.canOnboardTenants)
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) {
        if (failure instanceof ApiError && failure.status === 401) onExpired()
        else setCapabilityError(tenantError(failure))
      }
    })
    return () => controller.abort()
  }, [capabilityRevision, onExpired])

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFilters((current) => ({ ...current, q: query.trim(), page: 1 }))
  }

  function changeStatus(next: TenantStatus | '') {
    setStatus(next)
    setFilters((current) => ({ ...current, status: next, page: 1 }))
  }

  function reset() {
    setQuery('')
    setStatus('')
    setFilters({ q: '', status: '', page: 1, pageSize })
  }

  const pages = Math.max(1, Math.ceil(result.total / result.pageSize))
  const start = result.total === 0 ? 0 : (result.page - 1) * result.pageSize + 1
  const end = Math.min(result.page * result.pageSize, result.total)

  return (
    <section className="panel tenants-panel" aria-labelledby="tenants-heading" aria-busy={pending}>
      <div className="panel-heading">
        <div>
          <p className="eyebrow">平台租户范围</p>
          <h2 id="tenants-heading">入驻租户</h2>
        </div>
        <div className="tenant-actions">
          {capability === true && <button type="button" className="primary-button" onClick={onCreate}>开通租户</button>}
          {capability === false && <span className="permission-note">当前账号无权开通租户</span>}
          {capability === undefined && !capabilityError && <span className="permission-note" role="status">正在检查开通权限</span>}
          {capabilityError && (
            <div className="inline-error" role="alert">
              <span>{capabilityError}</span>
              <button type="button" className="quiet-button" onClick={() => setCapabilityRevision((value) => value + 1)}>重试权限</button>
            </div>
          )}
        </div>
      </div>

      <form className="tenant-filters" onSubmit={search}>
        <label>搜索
          <input value={query} placeholder="名称、编码或主体" onChange={(event) => setQuery(event.target.value)} />
        </label>
        <label>状态
          <select value={status} onChange={(event) => changeStatus(event.target.value as TenantStatus | '')}>
            <option value="">全部状态</option>
            {Object.entries(tenantStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <div className="filter-actions">
          <button className="primary-button" disabled={pending}>查询</button>
          <button type="button" className="quiet-button" disabled={pending} onClick={reset}>重置</button>
        </div>
      </form>

      {pending && <p className="state-message" role="status">正在加载租户列表</p>}
      {!pending && error && (
        <div className="state-message error-state" role="alert">
          <p>{error}</p>
          <button type="button" className="quiet-button" onClick={() => setRevision((value) => value + 1)}>重试加载</button>
        </div>
      )}
      {!pending && !error && result.items.length === 0 && (
        <div className="state-message">
          <p>没有符合当前条件的租户。</p>
          {(filters.q || filters.status) && <button type="button" className="quiet-button" onClick={reset}>清除筛选</button>}
        </div>
      )}
      {!pending && !error && result.items.length > 0 && (
        <>
          <div className="tenant-table-wrap">
            <table className="tenant-table">
              <thead>
                <tr><th>租户</th><th>主体</th><th>状态</th><th>有效期</th><th>操作</th></tr>
              </thead>
              <tbody>
                {result.items.map((tenant) => (
                  <tr key={tenant.id}>
                    <td><strong>{tenant.name}</strong><div className="cell-subtitle">{tenant.code}</div></td>
                    <td>{tenant.legalName}<div className="cell-subtitle">{tenant.subjectIdentifier}</div></td>
                    <td><StatusBadge tenant={tenant} /></td>
                    <td>{tenant.validFrom}<br />至 {tenant.validUntil}</td>
                    <td><button type="button" className="quiet-button" onClick={() => onOpen(tenant.id)}>查看详情</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pagination" aria-label="租户列表分页">
            <span>共 {result.total} 条，当前 {start}-{end}</span>
            <div>
              <button type="button" className="quiet-button" disabled={pending || result.page <= 1}
                onClick={() => setFilters((current) => ({ ...current, page: current.page - 1 }))}>上一页</button>
              <span>第 {result.page} / {pages} 页</span>
              <button type="button" className="quiet-button" disabled={pending || result.page >= pages}
                onClick={() => setFilters((current) => ({ ...current, page: current.page + 1 }))}>下一页</button>
            </div>
          </div>
        </>
      )}
    </section>
  )
}

function StatusBadge({ tenant }: { tenant: Tenant }) {
  return <span className={`tenant-status status-${tenant.status}`}>{tenantStatuses[tenant.status]}</span>
}