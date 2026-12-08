import { useEffect, useState, type FormEvent } from 'react'
import { ApiError } from './auth'
import {
  handleTenantError,
  isVersionConflict,
  tenantApi,
  tenantError,
  tenantStatuses,
  transitions,
  type DepartmentItem,
  type InvitationStatus,
  type MemberStatus,
  type OrganizationItem,
  type ServiceFields,
  type StoreItem,
  type Tenant,
  type TenantDetail as TenantDetailData,
  type TenantMember,
  type TenantStatus,
} from './tenants'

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
          <OrganizationPanel organizations={detail.organizations} stores={detail.stores} departments={detail.departments} />
        )}
        {tab === 'members' && (
          <MembersPanel members={detail.members} canRead={detail.permissions.canReadMembers} />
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

  useEffect(() => {
    setDraft(toDraft(tenant))
    setNextStatus(transitions[tenant.status][0] ?? '')
  }, [tenant])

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

function OrganizationPanel({ organizations, stores, departments }: {
  organizations: OrganizationItem[]
  stores: StoreItem[]
  departments: DepartmentItem[]
}) {
  const organizationName = (id: string) => organizations.find((item) => item.id === id)?.name ?? id
  const storeName = (id: string | null) => id ? stores.find((item) => item.id === id)?.name ?? id : '机构共用'
  return (
    <div className="detail-stack">
      <section className="detail-section">
        <h3>机构</h3>
        {organizations.length === 0 ? <p className="empty-inline">暂无机构。</p> : (
          <div className="tenant-table-wrap"><table className="tenant-table">
            <thead><tr><th>机构编码</th><th>机构名称</th><th>状态</th><th>版本</th></tr></thead>
            <tbody>{organizations.map((item) => <tr key={item.id}><td>{item.code}</td><td>{item.name}</td><td>{entityStatusLabel(item.status)}</td><td>{item.version}</td></tr>)}</tbody>
          </table></div>
        )}
      </section>
      <section className="detail-section">
        <h3>门店</h3>
        {stores.length === 0 ? <p className="empty-inline">暂无门店。</p> : (
          <div className="tenant-table-wrap"><table className="tenant-table">
            <thead><tr><th>门店</th><th>所属机构</th><th>地址</th><th>资料确认人</th><th>状态</th></tr></thead>
            <tbody>{stores.map((item) => <tr key={item.id}><td>{item.name}<div className="cell-subtitle">{item.code}</div></td><td>{organizationName(item.organizationId)}</td><td>{item.address}</td><td>{item.confirmedBy}</td><td>{entityStatusLabel(item.status)}</td></tr>)}</tbody>
          </table></div>
        )}
      </section>
      <section className="detail-section">
        <h3>部门</h3>
        {departments.length === 0 ? <p className="empty-inline">暂无部门。</p> : (
          <div className="tenant-table-wrap"><table className="tenant-table">
            <thead><tr><th>部门</th><th>所属机构</th><th>归属范围</th><th>状态</th></tr></thead>
            <tbody>{departments.map((item) => <tr key={item.id}><td>{item.name}<div className="cell-subtitle">{item.code}</div></td><td>{organizationName(item.organizationId)}</td><td>{storeName(item.storeId)}</td><td>{entityStatusLabel(item.status)}</td></tr>)}</tbody>
          </table></div>
        )}
      </section>
    </div>
  )
}

const entityStatusLabels: Record<string, string> = {
  pending: '待启用',
  active: '正常',
  disabled: '停用',
}
const invitationLabels: Record<InvitationStatus, string> = {
  pending_delivery: '待投递',
  pending: '待接受',
  accepted: '已接受',
  expired: '已过期',
  revoked: '已撤销',
}
const memberStatusLabels: Record<MemberStatus, string> = {
  invited: '待激活',
  active: '正常',
  disabled: '停用',
}

function entityStatusLabel(status: string): string {
  return entityStatusLabels[status] ?? '状态待确认'
}

function memberStatusLabel(status: MemberStatus): string {
  return memberStatusLabels[status] ?? '成员状态待确认'
}

function invitationStatusLabel(status: InvitationStatus): string {
  return invitationLabels[status] ?? '邀请状态待确认'
}

function MembersPanel({ members, canRead }: { members: TenantMember[]; canRead: boolean }) {
  if (!canRead) {
    return (
      <section className="detail-section" aria-labelledby="members-permission-heading">
        <h3 id="members-permission-heading">租户成员</h3>
        <p className="permission-note" role="status">无权限查看租户成员。</p>
      </section>
    )
  }
  if (members.length === 0) return <p className="empty-inline">暂无租户成员。</p>
  return (
    <section className="detail-section">
      <div className="section-heading"><div><h3>租户成员</h3><p>同一租户上下文下的成员与邀请状态。</p></div><span>{members.length} 位成员</span></div>
      <div className="tenant-table-wrap"><table className="tenant-table">
        <thead><tr><th>成员</th><th>联系方式</th><th>账号状态</th><th>邀请状态</th><th>邀请有效期</th></tr></thead>
        <tbody>{members.map((member) => (
          <tr key={member.id}>
            <td><strong>{member.displayName}</strong><div className="cell-subtitle">{member.username}</div></td>
            <td>{member.contact || '—'}</td>
            <td>{memberStatusLabel(member.status)}</td>
            <td>{member.invitation ? invitationStatusLabel(member.invitation.status) : '无邀请'}</td>
            <td>{formatDate(member.invitation?.expiresAt ?? null)}</td>
          </tr>
        ))}</tbody>
      </table></div>
    </section>
  )
}

const dateTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function formatDate(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateTime.format(date)
}