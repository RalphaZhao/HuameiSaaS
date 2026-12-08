import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError } from './auth'
import { MemberManagement } from './MemberManagement'
import { OrganizationMaintenance } from './OrganizationMaintenance'
import {
  handleTenantError,
  isVersionConflict,
  tenantApi,
  tenantError,
  tenantStatuses,
  transitions,
  type ServiceFields,
  type Tenant,
  type TenantDetail as TenantDetailData,
  type TenantStatus,
} from './tenants'
import { canCreateOrganization, hasAction, memberActions, workspaceApi, type TenantWorkspace, type VisibleScope } from './workspace'

export type DetailTab = 'service' | 'organization' | 'members'

const tabs: { id: DetailTab; label: string }[] = [
  { id: 'service', label: '服务资料' },
  { id: 'organization', label: '机构与部门' },
  { id: 'members', label: '租户成员' },
]

interface LoadError {
  message: string
  status?: number
}

export function TenantDetail({ tenantId, tab, onTabChange, onBack, onExpired }: {
  tenantId: string
  tab: DetailTab
  onTabChange: (tab: DetailTab) => void
  onBack: () => void
  onExpired: () => void
}) {
  const [detail, setDetail] = useState<TenantDetailData>()
  const [pending, setPending] = useState(true)
  const [loadError, setLoadError] = useState<LoadError>()
  const [revision, setRevision] = useState(0)
  const [workspace, setWorkspace] = useState<TenantWorkspace>()
  const [workspacePending, setWorkspacePending] = useState(true)
  const [workspaceError, setWorkspaceError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    setPending(true)
    setLoadError(undefined)
    tenantApi.detail(tenantId, controller.signal).then(setDetail).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setLoadError({ message: tenantError(failure), status: failure instanceof ApiError ? failure.status : undefined })
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [onExpired, revision, tenantId])

  useEffect(() => {
    if (tab === 'service') return
    const controller = new AbortController()
    setWorkspace(undefined)
    setWorkspacePending(true)
    setWorkspaceError('')
    workspaceApi.platformTenant(tenantId, controller.signal).then(setWorkspace).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else if (failure instanceof ApiError && (failure.status === 403 || failure.status === 404)) setWorkspaceError('当前账号无权限查看该租户的组织和成员。')
      else setWorkspaceError(tenantError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setWorkspacePending(false)
    })
    return () => controller.abort()
  }, [onExpired, tab, tenantId])

  function replaceTenant(tenant: Tenant) {
    setDetail((current) => current ? { ...current, tenant } : current)
  }

  if (pending && !detail) {
    return <section className="panel tenant-detail" aria-label="租户详情" aria-busy="true">
      <p role="status">正在加载租户详情</p>
      <button type="button" className="quiet-button" onClick={onBack}>返回租户列表</button>
    </section>
  }

  if (loadError || !detail) {
    return <section className="panel tenant-detail" aria-labelledby="tenant-load-error">
      <p className="eyebrow">租户上下文</p>
      <h2 id="tenant-load-error">无法打开租户</h2>
      <p className="auth-error" role="alert">{loadError?.message ?? '租户详情不可用。'}</p>
      <div className="form-actions">
        {loadError?.status !== 403 && loadError?.status !== 404 && (
          <button type="button" className="primary-button" onClick={() => setRevision((value) => value + 1)}>重试加载</button>
        )}
        <button type="button" className="quiet-button" onClick={onBack}>返回租户列表</button>
      </div>
    </section>
  }

  return (
    <section className="panel tenant-detail" aria-labelledby="tenant-detail-heading" aria-busy={pending}>
      <header className="tenant-detail-header">
        <div>
          <button type="button" className="back-button" onClick={onBack}>← 返回租户列表</button>
          <p className="eyebrow">租户上下文 · {detail.tenant.code}</p>
          <h2 id="tenant-detail-heading">{detail.tenant.name}</h2>
          <div className="tenant-meta">
            <StatusBadge status={detail.tenant.status} />
            <span>资料版本 {detail.tenant.version}</span>
            <span>{detail.tenant.legalName}</span>
          </div>
        </div>
        <button type="button" className="quiet-button" disabled={pending}
          onClick={() => setRevision((value) => value + 1)}>刷新详情</button>
      </header>

      <div className="detail-tabs" role="tablist" aria-label="租户详情页签">
        {tabs.map((item) => (
          <button key={item.id} type="button" role="tab" id={`tenant-tab-${item.id}`}
            aria-selected={tab === item.id} aria-controls={`tenant-panel-${item.id}`}
            className={tab === item.id ? 'active' : ''} onClick={() => onTabChange(item.id)}>
            {item.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id={`tenant-panel-${tab}`} aria-labelledby={`tenant-tab-${tab}`}>
        {tab === 'service' && (
          <ServicePanel tenant={detail.tenant} permissions={detail.permissions}
            onUpdated={replaceTenant} onRefresh={() => setRevision((value) => value + 1)} onExpired={onExpired} />
        )}
        {tab === 'organization' && (
          workspace ? <OrganizationPanel detail={detail} workspace={workspace} onExpired={onExpired} />
            : <WorkspaceAccessState pending={workspacePending} error={workspaceError} />
        )}
        {tab === 'members' && (
          workspace ? <MemberPanel detail={detail} workspace={workspace} onExpired={onExpired} />
            : <WorkspaceAccessState pending={workspacePending} error={workspaceError} />
        )}
      </div>
    </section>
  )
}

function StatusBadge({ status }: { status: TenantStatus }) {
  return <span className={`tenant-status status-${status}`}>{tenantStatuses[status]}</span>
}

const serviceLabels: Record<keyof ServiceFields, string> = {
  legalName: '服务主体',
  subjectIdentifier: '主体标识',
  contactName: '联系人',
  contactPhone: '联系电话',
  validFrom: '有效期开始',
  validUntil: '有效期结束',
}

function toDraft(tenant: Tenant): ServiceFields {
  return {
    legalName: tenant.legalName,
    subjectIdentifier: tenant.subjectIdentifier,
    contactName: tenant.contactName,
    contactPhone: tenant.contactPhone,
    validFrom: tenant.validFrom,
    validUntil: tenant.validUntil,
  }
}

function ServicePanel({ tenant, permissions, onUpdated, onRefresh, onExpired }: {
  tenant: Tenant
  permissions: TenantDetailData['permissions']
  onUpdated: (tenant: Tenant) => void
  onRefresh: () => void
  onExpired: () => void
}) {
  const [draft, setDraft] = useState(() => toDraft(tenant))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [conflict, setConflict] = useState(false)
  const [nextStatus, setNextStatus] = useState<TenantStatus | ''>(transitions[tenant.status][0] ?? '')
  const [reason, setReason] = useState('')
  const [statusError, setStatusError] = useState('')
  const [statusNotice, setStatusNotice] = useState('')
  const [statusBusy, setStatusBusy] = useState(false)
  const [statusConflict, setStatusConflict] = useState(false)
  const syncedVersion = useRef(`${tenant.id}:${tenant.version}`)

  useEffect(() => {
    const versionKey = `${tenant.id}:${tenant.version}`
    if (syncedVersion.current === versionKey) return
    syncedVersion.current = versionKey
    setDraft(toDraft(tenant))
    setNextStatus(transitions[tenant.status][0] ?? '')
  }, [tenant.id, tenant.status, tenant.version])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setError('')
    setNotice('')
    setConflict(false)
    if (draft.validFrom > draft.validUntil) {
      setError('有效期结束日期应晚于或等于开始日期。')
      return
    }
    setBusy(true)
    try {
      const result = await tenantApi.update(tenant.id, { ...draft, version: tenant.version })
      onUpdated(result.tenant)
      setDraft(toDraft(result.tenant))
      setNotice('服务资料已更新。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setError)
    } finally {
      setBusy(false)
    }
  }

  async function changeStatus(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (statusBusy || !nextStatus) return
    const submittedReason = reason.trim()
    if (!submittedReason || Array.from(submittedReason).length > 200) {
      setStatusError('请输入 1 至 200 字的状态变更原因。')
      return
    }
    setStatusBusy(true)
    setStatusError('')
    setStatusNotice('')
    setStatusConflict(false)
    try {
      const result = await tenantApi.changeStatus(tenant.id, tenant.version, nextStatus, submittedReason)
      onUpdated(result.tenant)
      setReason('')
      setStatusNotice(`租户状态已变更为${tenantStatuses[result.tenant.status]}。`)
    } catch (failure) {
      setStatusConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setStatusError)
    } finally {
      setStatusBusy(false)
    }
  }

  return (
    <div className="detail-stack">
      <section className="detail-section" aria-labelledby="service-info-heading">
        <div className="section-heading">
          <div><h3 id="service-info-heading">服务资料</h3><p>租户编码和名称在开通后不可修改。</p></div>
          {!permissions.canUpdate && <span className="permission-note">当前账号无编辑权限</span>}
        </div>
        <dl className="identity-grid">
          <div><dt>租户编码</dt><dd>{tenant.code}</dd></div>
          <div><dt>租户名称</dt><dd>{tenant.name}</dd></div>
        </dl>
        {permissions.canUpdate ? (
          <form className="auth-form tenant-fields" onSubmit={save}>
            {(Object.keys(serviceLabels) as (keyof ServiceFields)[]).map((name) => (
              <label key={name}>{serviceLabels[name]}
                <input required type={name.startsWith('valid') ? 'date' : 'text'} value={draft[name]} disabled={busy}
                  onChange={(event) => {
                    setDraft((current) => ({ ...current, [name]: event.target.value }))
                    setNotice('')
                    setError('')
                    setConflict(false)
                  }} />
              </label>
            ))}
            {error && <p className="auth-error" role="alert">{error}</p>}
            {notice && <p className="success-message" role="status">{notice}</p>}
            <div className="form-actions">
              {conflict && <button type="button" className="quiet-button" disabled={busy} onClick={() => {
                setConflict(false)
                setError('')
                onRefresh()
              }}>刷新资料</button>}
              <button className="primary-button" disabled={busy}>{busy ? '正在保存' : '保存资料'}</button>
            </div>
          </form>
        ) : (
          <dl className="service-grid">
            {(Object.keys(serviceLabels) as (keyof ServiceFields)[]).map((name) => (
              <div key={name}><dt>{serviceLabels[name]}</dt><dd>{tenant[name]}</dd></div>
            ))}
          </dl>
        )}
      </section>

      <section className="detail-section" aria-labelledby="status-change-heading">
        <div className="section-heading">
          <div><h3 id="status-change-heading">状态变更</h3><p>状态变更会校验当前版本并记录原因。</p></div>
          <StatusBadge status={tenant.status} />
        </div>
        {!permissions.canChangeStatus && <p className="permission-note">当前账号无状态变更权限。</p>}
        {permissions.canChangeStatus && transitions[tenant.status].length === 0 && <p>租户已退出，不能再次变更状态。</p>}
        {permissions.canChangeStatus && transitions[tenant.status].length > 0 && (
          <form className="auth-form status-form" onSubmit={changeStatus}>
            <label>目标状态
              <select required value={nextStatus} disabled={statusBusy}
                onChange={(event) => setNextStatus(event.target.value as TenantStatus)}>
                {transitions[tenant.status].map((status) => <option key={status} value={status}>{tenantStatuses[status]}</option>)}
              </select>
            </label>
            <label>变更原因
              <textarea required maxLength={200} value={reason} disabled={statusBusy}
                onChange={(event) => { setReason(event.target.value); setStatusError(''); setStatusNotice('') }} />
            </label>
            {statusError && <p className="auth-error" role="alert">{statusError}</p>}
            {statusNotice && <p className="success-message" role="status">{statusNotice}</p>}
            <div className="form-actions">
              {statusConflict && <button type="button" className="quiet-button" disabled={statusBusy} onClick={() => {
                setStatusConflict(false)
                setStatusError('')
                onRefresh()
              }}>刷新详情</button>}
              <button className="primary-button" disabled={statusBusy}>{statusBusy ? '正在变更' : '确认变更'}</button>
            </div>
          </form>
        )}
      </section>
    </div>
  )
}

function OrganizationPanel({ detail, workspace, onExpired }: { detail: TenantDetailData; workspace: TenantWorkspace; onExpired: () => void }) {
  const scopes = platformScopes(detail)
  const scope = { kind: 'platform' as const, tenantId: detail.tenant.id }
  return (
    <div className="detail-stack">
      <OrganizationMaintenance kind="organizations" scope={scope} visibleScopes={scopes} onExpired={onExpired} embedded
        permissions={{ canRead: workspace.permissions.canReadOrganizations, canManage: workspace.permissions.canManageOrganizations }} />
      <OrganizationMaintenance kind="stores" scope={scope} visibleScopes={scopes} onExpired={onExpired} embedded
        permissions={{ canRead: workspace.permissions.canReadStores, canManage: workspace.permissions.canManageStores }} />
      <OrganizationMaintenance kind="departments" scope={scope} visibleScopes={scopes} onExpired={onExpired} embedded
        permissions={{ canRead: workspace.permissions.canReadDepartments, canManage: workspace.permissions.canManageDepartments }} />
    </div>
  )
}

function platformScopes(detail: TenantDetailData): VisibleScope[] {
  const scopes: VisibleScope[] = detail.organizations.map((organization) => ({
    id: 'organization:' + organization.id,
    scopeType: 'organization',
    organizationId: organization.id,
    organizationName: organization.name,
    storeId: null,
    storeName: null,
    departmentId: null,
    departmentName: null,
  }))
  for (const store of detail.stores) {
    scopes.push({
      id: 'store:' + store.id,
      scopeType: 'store',
      organizationId: store.organizationId,
      organizationName: detail.organizations.find((item) => item.id === store.organizationId)?.name ?? store.organizationId,
      storeId: store.id,
      storeName: store.name,
      departmentId: null,
      departmentName: null,
    })
  }
  for (const department of detail.departments) {
    scopes.push({
      id: 'department:' + department.id,
      scopeType: 'department',
      organizationId: department.organizationId,
      organizationName: detail.organizations.find((item) => item.id === department.organizationId)?.name ?? department.organizationId,
      storeId: department.storeId,
      storeName: detail.stores.find((item) => item.id === department.storeId)?.name ?? null,
      departmentId: department.id,
      departmentName: department.name,
    })
  }
  return scopes
}
function MemberPanel({ detail, workspace, onExpired }: { detail: TenantDetailData; workspace: TenantWorkspace; onExpired: () => void }) {
  return (
    <MemberManagement scope={{ kind: 'platform', tenantId: detail.tenant.id }} visibleScopes={platformScopes(detail)}
      onExpired={onExpired} embedded canExport={hasAction(workspace.permissions, 'tenant.audit.export')
        || hasAction(workspace.permissions, 'platform.audit.export')}
      canManageSessions={hasAction(workspace.permissions, 'tenant.session.manage')
        || hasAction(workspace.permissions, 'platform.session.manage')} permissions={{
        canRead: workspace.permissions.canReadMembers,
        canManage: workspace.permissions.canManageMembers,
        canUpdate: hasAction(workspace.permissions, memberActions.update),
        canInvite: hasAction(workspace.permissions, memberActions.create),
        canRenew: hasAction(workspace.permissions, memberActions.invitation),
        canChangeStatus: hasAction(workspace.permissions, memberActions.status),
        canReplaceGrants: hasAction(workspace.permissions, memberActions.scope),
      }} />
  )
}
function WorkspaceAccessState({ pending, error }: { pending: boolean; error: string }) {
  return (
    <section className="detail-section">
      {pending ? <p role="status">正在加载当前租户权限</p> : <p className="permission-note" role="alert">{error || '无权限查看该租户的组织和成员。'}</p>}
    </section>
  )
}
