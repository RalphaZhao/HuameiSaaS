import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import type { Account } from './auth'
import { ApiError } from './auth'
import { tenantError } from './tenants'
import {
  overviewApi,
  permissionLabels,
  type PlatformOverviewData,
  type TenantOverviewData,
  type TenantWorkspace,
} from './workspace'
import type { Page } from './pages'

interface OverviewProps {
  audience: 'platform' | 'tenant'
  account: Account
  workspace?: TenantWorkspace
  quickLinks: Page[]
  onExpired: () => void
}

type OverviewData = PlatformOverviewData | TenantOverviewData

export function OverviewPage({ audience, account, workspace, quickLinks, onExpired }: OverviewProps) {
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

  const tenantData = data && 'tenant' in data ? data : undefined
  const platformData = data && 'tenants' in data ? data : undefined
  return (
    <section className="panel overview-panel" aria-labelledby="overview-heading" aria-busy={pending}>
      <div className="panel-heading">
        <div><p className="eyebrow">{audience === 'platform' ? '平台管理范围' : '租户可见范围'}</p>
          <h2 id="overview-heading">{audience === 'platform' ? '平台总览' : '租户总览'}</h2></div>
        <button type="button" className="quiet-button" disabled={pending}
          onClick={() => setRevision((value) => value + 1)}>刷新总览</button>
      </div>
      {pending && !data && <p role="status">正在加载范围化统计</p>}
      {error && <div className="state-message error-state" role="alert"><p>{error}</p>
        <button type="button" className="quiet-button" onClick={() => setRevision((value) => value + 1)}>重试加载</button>
      </div>}
      {data && !error && <div className="overview-stack">
        <p className="overview-scope">{tenantData ? `${tenantData.tenant.name}（${tenantData.tenant.code}）` : '授权范围内平台租户'}</p>
        <section aria-labelledby="overview-stats-heading"><h3 id="overview-stats-heading">范围统计</h3>
          <div className="overview-stats">
            {platformData && <>
              <Stat label="租户" value={platformData.tenants} />
              <Stat label="试用租户" value={platformData.trialTenants} />
              <Stat label="正常租户" value={platformData.activeTenants} />
            </>}
            <Stat label="机构" value={platformData?.organizations ?? tenantData?.organizations ?? 0} />
            <Stat label="门店" value={platformData?.stores ?? tenantData?.stores ?? 0} />
            <Stat label="部门" value={platformData?.departments ?? tenantData?.departments ?? 0} />
            <Stat label="成员" value={platformData?.members ?? tenantData?.members ?? 0} />
          </div>
        </section>
        <div className="overview-columns">
          <section className="detail-section" aria-labelledby="overview-identity-heading">
            <h3 id="overview-identity-heading">当前身份</h3>
            <dl className="service-grid">
              <div><dt>姓名</dt><dd>{account.displayName}</dd></div>
              <div><dt>账号</dt><dd>@{account.username}</dd></div>
              {tenantData && <div><dt>租户</dt><dd>{tenantData.tenant.name}</dd></div>}
              {tenantData && <div><dt>租户状态</dt><dd>{tenantStatusText(tenantData.tenant.status)}</dd></div>}
            </dl>
          </section>
          <section className="detail-section" aria-labelledby="overview-auth-heading">
            <h3 id="overview-auth-heading">当前授权</h3>
            {audience === 'platform' && <p>平台范围内授权身份，敏感数据按服务端策略返回。</p>}
            {workspace && <ul className="permission-tags" aria-label="有效权限">
              {permissionLabels(workspace.permissions).map((permission) => <li key={permission}>{permission}</li>)}
            </ul>}
          </section>
        </div>
        {quickLinks.length > 0 && <section aria-labelledby="overview-quick-heading"><h3 id="overview-quick-heading">快捷入口</h3>
          <div className="overview-quick-links">{quickLinks.map((page) => <Link className="quiet-button inline-block" to={page.path} key={page.path}>{page.title}</Link>)}</div>
        </section>}
      </div>}
    </section>
  )
}

function Stat({ label, value }: { label: string; value: number }) {
  return <div className="overview-stat"><strong>{value}</strong><span>{label}</span></div>
}

function tenantStatusText(status: string): string {
  const labels: Record<string, string> = {
    pending: '待开通', trial: '试用', active: '正常', restricted: '受限', disabled: '停用', exited: '退出',
  }
  return labels[status] ?? '状态待确认'
}