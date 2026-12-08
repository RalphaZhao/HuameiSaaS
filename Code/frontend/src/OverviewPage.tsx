import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from './auth'
import { tenantError } from './tenants'
import { overviewApi, permissionLabels, type OverviewData, type TenantWorkspace } from './workspace'
import type { Page } from './pages'

interface OverviewProps {
  audience: 'platform' | 'tenant'
  workspace?: TenantWorkspace
  quickLinks: Page[]
  onExpired: () => void
}

export function OverviewPage({ audience, workspace, quickLinks, onExpired }: OverviewProps) {
  const [data, setData] = useState<OverviewData>()
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setPending(true)
    setError('')
    const request = audience === 'platform' ? overviewApi.platform(controller.signal) : overviewApi.tenant(controller.signal)
    request.then(setData).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(tenantError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [audience, onExpired, revision])

  return (
    <section className="panel overview-panel" aria-labelledby="overview-heading" aria-busy={pending}>
      <div className="panel-heading">
        <div>
          <p className="eyebrow">{audience === 'platform' ? '平台管理范围' : '租户可见范围'}</p>
          <h2 id="overview-heading">{audience === 'platform' ? '平台总览' : '租户总览'}</h2>
        </div>
        <button type="button" className="quiet-button" disabled={pending}
          onClick={() => setRevision((value) => value + 1)}>刷新总览</button>
      </div>

      {pending && !data && <p role="status">正在加载范围化统计</p>}
      {error && (
        <div className="state-message error-state" role="alert">
          <p>{error}</p>
          <button type="button" className="quiet-button" onClick={() => setRevision((value) => value + 1)}>重试加载</button>
        </div>
      )}
      {data && !error && (
        <div className="overview-stack">
          <p className="overview-scope">{data.scopeLabel}</p>
          <section aria-labelledby="overview-stats-heading">
            <h3 id="overview-stats-heading">范围统计</h3>
            <div className="overview-stats">
              {data.stats.tenantCount !== undefined && <Stat label="租户" value={data.stats.tenantCount} />}
              <Stat label="机构" value={data.stats.organizationCount} />
              <Stat label="门店" value={data.stats.storeCount} />
              <Stat label="部门" value={data.stats.departmentCount} />
              <Stat label="成员" value={data.stats.memberCount} />
              <Stat label="可见范围" value={data.stats.visibleScopeCount} />
            </div>
          </section>

          <div className="overview-columns">
            <section className="detail-section" aria-labelledby="overview-identity-heading">
              <h3 id="overview-identity-heading">当前身份</h3>
              <dl className="service-grid">
                <div><dt>姓名</dt><dd>{data.identity.displayName}</dd></div>
                <div><dt>账号</dt><dd>@{data.identity.username}</dd></div>
                {data.identity.tenantName && <div><dt>租户</dt><dd>{data.identity.tenantName}</dd></div>}
                {data.identity.tenantCode && <div><dt>租户编码</dt><dd>{data.identity.tenantCode}</dd></div>}
              </dl>
            </section>

            <section className="detail-section" aria-labelledby="overview-auth-heading">
              <h3 id="overview-auth-heading">当前授权</h3>
              {data.authorizations.length === 0 && <p className="empty-inline">暂无授权摘要。</p>}
              {data.authorizations.length > 0 && (
                <ul className="authorization-list">
                  {data.authorizations.map((item) => (
                    <li key={`${item.name}-${item.scope}`}>
                      <strong>{item.name}</strong>
                      <span>{item.scope}</span>
                      <span>{authorizationStatus(item.status)}</span>
                    </li>
                  ))}
                </ul>
              )}
              <PermissionSummary data={data} workspace={workspace} />
            </section>
          </div>

          {quickLinks.length > 0 && (
            <section aria-labelledby="overview-quick-heading">
              <h3 id="overview-quick-heading">快捷入口</h3>
              <div className="overview-quick-links">
                {quickLinks.map((page) => <Link className="quiet-button inline-block" to={page.path} key={page.path}>{page.title}</Link>)}
              </div>
            </section>
          )}
        </div>
      )}
    </section>
  )
}

function Stat({ label, value }: { label: string; value: number }) {
  return <div className="overview-stat"><strong>{value}</strong><span>{label}</span></div>
}

function PermissionSummary({ data, workspace }: { data: OverviewData; workspace?: TenantWorkspace }) {
  const permissions = data.permissions.length > 0 ? data.permissions : workspace ? permissionLabels(workspace.permissions) : []
  if (permissions.length === 0) return null
  return <ul className="permission-tags" aria-label="有效权限">{permissions.map((permission) => <li key={permission}>{permission}</li>)}</ul>
}

const authorizationStatuses: Record<string, string> = {
  active: '有效',
  pending: '待生效',
  expired: '已过期',
  revoked: '已撤销',
}

function authorizationStatus(status: string): string {
  return authorizationStatuses[status] ?? '状态待确认'
}