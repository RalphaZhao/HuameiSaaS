import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError } from './auth'
import {
  grantApi,
  type GrantBundle,
  type GrantDraft,
  type GovernanceScope,
  type GrantStatus,
  type MemberGrant,
  type Role,
} from './governance'
import { IdempotencyKeys } from './idempotency'
import { handleTenantError, tenantError } from './tenants'
import type { VisibleScope } from './workspace'

const statusLabels: Record<GrantStatus, string> = {
  pending: '待生效', effective: '有效', expired: '已过期', revoked: '已撤销',
}

interface GrantForm {
  roleId: string
  scopeId: string
  startsAt: string
  endsAt: string
  basis: string
}

function newGrantForm(roles: Role[], scopes: VisibleScope[]): GrantForm {
  return { roleId: roles[0]?.id ?? '', scopeId: scopes[0]?.id ?? '', startsAt: today(), endsAt: oneMonthLater(), basis: '' }
}

export function MemberGrantsPanel({ scope, memberId, roles, scopeOptions, onExpired }: {
  scope: GovernanceScope
  memberId: string
  roles: Role[]
  scopeOptions: VisibleScope[]
  onExpired: () => void
}) {
  const [bundle, setBundle] = useState<GrantBundle>()
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [form, setForm] = useState<GrantForm>(() => newGrantForm(roles, scopeOptions))
  const [appendBasis, setAppendBasis] = useState('')
  const [replaceBasis, setReplaceBasis] = useState('')
  const [replaceDrafts, setReplaceDrafts] = useState<GrantForm[]>(() => [newGrantForm(roles, scopeOptions)])
  const idempotency = useRef(new IdempotencyKeys())
  const currentBundle = bundle?.memberId === memberId ? bundle : undefined
  const [revokeTarget, setRevokeTarget] = useState<MemberGrant>()
  const [revokeReason, setRevokeReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [conflict, setConflict] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    idempotency.current.clear()
    setBundle(undefined)
    setPending(true)
    setError('')
    setNotice('')
    setActionError('')
    grantApi.list(scope, memberId, controller.signal).then((data) => {
      setBundle(data)
      if (!form.roleId && data.grants.length > 0) {
        setForm(newGrantForm(roles, scopeOptions))
      }
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && (failure.status === 403 || failure.status === 404)) {
        setBundle(undefined)
        setError(tenantError(failure))
      } else handleTenantError(failure, onExpired, setError)
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [memberId, onExpired, revision, scope.kind, scope.tenantId])

  useEffect(() => {
    setForm((current) => validGrantForm(current, roles, scopeOptions))
    setReplaceDrafts((current) => current.map((draft) => validGrantForm(draft, roles, scopeOptions)))
  }, [roles, scopeOptions])
  if (error && !currentBundle) return <section className="detail-section"><p className="auth-error" role="alert">{error}</p>
    <button className="quiet-button" onClick={() => setRevision((value) => value + 1)}>重试加载</button></section>
  if (!currentBundle) return <section className="detail-section"><p role="status">正在加载成员授权</p></section>

  function selectedScope(source: GrantForm): Omit<GrantDraft, 'roleId' | 'startsAt' | 'endsAt' | 'basis'> | undefined {
    const item = scopeOptions.find((option) => option.id === source.scopeId)
    if (!item) return undefined
    if (item.scopeType === 'tenant') {
      return { scopeType: 'tenant', organizationId: null, storeId: null, departmentId: null }
    }
    if (!item.organizationId) return undefined
    return { scopeType: item.scopeType, organizationId: item.organizationId, storeId: item.storeId, departmentId: item.departmentId }
  }

  function draft(source: GrantForm, basis: string): GrantDraft | undefined {
    const selected = selectedScope(source)
    if (!selected || !source.roleId || !source.startsAt || !source.endsAt || !basis.trim()) return undefined
    return {
      ...selected, roleId: source.roleId,
      startsAt: new Date(source.startsAt).toISOString(), endsAt: new Date(source.endsAt).toISOString(), basis: basis.trim(),
    }
  }

  function applyBundle(data: GrantBundle, message: string) {
    idempotency.current.clear()
    setBundle(data)
    setActionError('')
    setConflict(false)
    setNotice(message)
    setAppendBasis('')
    setReplaceBasis('')
    setReplaceDrafts([newGrantForm(roles, scopeOptions)])
    setRevokeTarget(undefined)
    setRevokeReason('')
    setRevision((value) => value + 1)
  }

  async function submitGrant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const submitter = event.nativeEvent instanceof SubmitEvent ? event.nativeEvent.submitter : null
    const mode = submitter instanceof HTMLButtonElement ? submitter.value : 'append'
    if (mode === 'replace') {
      const drafts = replaceDrafts.map((item) => draft(item, replaceBasis)).filter((item): item is GrantDraft => Boolean(item))
      if (drafts.length !== replaceDrafts.length || drafts.length === 0) {
        setActionError('请为每份替换授权选择角色、范围、起止时间并填写依据。')
        return
      }
      setBusy(true)
      setActionError('')
      setConflict(false)
      try {
        const body = { grants: drafts, basis: replaceBasis.trim(), grantRevision: currentBundle!.grantRevision }
        applyBundle(await grantApi.replace(scope, memberId, body.grantRevision, body.basis, body.grants,
          idempotency.current.keyFor({ operation: 'grant.replace', memberId }, body)), '现有授权已整体替换。')
      } catch (failure) {
        setConflict(isGrantConflict(failure))
        handleTenantError(failure, onExpired, setActionError)
      } finally {
        setBusy(false)
      }
      return
    }
    const value = draft(form, appendBasis)
    if (!value) {
      setActionError('请选择角色、范围、起止时间并填写依据。')
      return
    }
    setBusy(true)
    setActionError('')
    setConflict(false)
    try {
      const body = { grantRevision: currentBundle!.grantRevision, ...value }
      applyBundle(await grantApi.append(scope, memberId, body.grantRevision, value, idempotency.current.keyFor({ operation: 'grant.append', memberId }, body)), '已追加一份定时授权。')
    } catch (failure) {
      setConflict(isGrantConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }
  async function revokeOne(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!revokeTarget) return
    const submittedReason = revokeReason.trim()
    if (!submittedReason) {
      setActionError('请输入撤销原因。')
      return
    }
    setBusy(true)
    setActionError('')
    setConflict(false)
    try {
      const body = { grantRevision: currentBundle!.grantRevision, reason: submittedReason }
      applyBundle(await grantApi.revokeOne(scope, memberId, revokeTarget.id, body.grantRevision, body.reason, idempotency.current.keyFor({ operation: 'grant.revoke', memberId, grantId: revokeTarget.id }, body)), '该份授权已撤销。')
    } catch (failure) {
      setConflict(isGrantConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  async function revokeAll(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const submittedReason = revokeReason.trim()
    if (!submittedReason) {
      setActionError('请输入全部撤销原因。')
      return
    }
    setBusy(true)
    setActionError('')
    setConflict(false)
    try {
      const body = { grantRevision: currentBundle!.grantRevision, reason: submittedReason }
      applyBundle(await grantApi.revokeAll(scope, memberId, body.grantRevision, body.reason, idempotency.current.keyFor({ operation: 'grant.revoke-all', memberId }, body)), '全部授权已撤销。')
    } catch (failure) {
      setConflict(isGrantConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  const canWrite = currentBundle.permissions.canAppend || currentBundle.permissions.canReplace || currentBundle.permissions.canRevoke
  return <section className="detail-section member-grants" aria-labelledby="member-grants-heading">
    <div className="section-heading"><div><h3 id="member-grants-heading">成员授权</h3><p>grantRevision {currentBundle.grantRevision} · {currentBundle.grants.length} 份独立授权</p></div>
      <button className="quiet-button" disabled={pending} onClick={() => setRevision((value) => value + 1)}>刷新授权</button></div>
    {currentBundle.grants.length === 0 ? <p className="empty-inline">暂无授权记录。</p> : <div className="tenant-table-wrap"><table className="tenant-table">
      <thead><tr><th>角色</th><th>范围</th><th>时间</th><th>状态</th><th>依据</th>{canWrite && <th>操作</th>}</tr></thead>
      <tbody>{currentBundle.grants.map((grant) => <tr key={grant.id}>
        <td>{grant.role.name}<div className="cell-subtitle">{grant.role.code} · v{grant.role.version}</div></td>
        <td>{grantScopeText(grant, scopeOptions)}</td><td>{formatDate(grant.startsAt)}<br />至 {formatDate(grant.endsAt)}</td>
        <td>{statusLabels[grant.status]}</td><td>{grant.basis || '—'}</td>
        {canWrite && <td>{grant.status !== 'revoked' && currentBundle.permissions.canRevoke && <button className="quiet-button" onClick={() => {
          setRevokeTarget(grant); setRevokeReason(''); setActionError('')
        }}>按份撤销</button>}</td>}
      </tr>)}</tbody>
    </table></div>}
    {!canWrite && <p className="permission-note">当前账号无成员授权写入权限。</p>}
    {currentBundle.permissions.canAppend && roles.length > 0 && scopeOptions.length > 0 && <form className="auth-form member-action" onSubmit={submitGrant}>
      <h4>新增定时授权</h4><GrantFields form={form} setForm={setForm} roles={roles} scopeOptions={scopeOptions} busy={busy} />
      <label>授权依据<input required value={appendBasis} disabled={busy} onChange={(event) => setAppendBasis(event.target.value)} /></label>
      <button name="grant-write-mode" value="append" className="primary-button" disabled={busy}>追加一份</button>
    </form>}
    {currentBundle.permissions.canReplace && roles.length > 0 && scopeOptions.length > 0 && <form className="auth-form member-action" onSubmit={submitGrant}>
      <h4>替换全部授权草稿</h4>
      {replaceDrafts.map((draft, index) => <div className="replacement-draft" key={`replacement-${index}`}>
        <GrantFields form={draft} setForm={(next) => setReplaceDrafts((current) => current.map((item, position) => position === index ? next : item))}
          roles={roles} scopeOptions={scopeOptions} busy={busy} />
        {replaceDrafts.length > 1 && <button type="button" className="quiet-button" disabled={busy}
          onClick={() => setReplaceDrafts((current) => current.filter((_, position) => position !== index))}>移除这份草稿</button>}
      </div>)}
      <button type="button" className="quiet-button" disabled={busy}
        onClick={() => setReplaceDrafts((current) => [...current, newGrantForm(roles, scopeOptions)])}>增加一份草稿</button>
      <label>替换依据<input required value={replaceBasis} disabled={busy} onChange={(event) => setReplaceBasis(event.target.value)} /></label>
      <button name="grant-write-mode" value="replace" className="primary-button" disabled={busy}>替换全部授权</button>
    </form>}
    {currentBundle.permissions.canRevoke && !revokeTarget && <form className="auth-form member-action" onSubmit={revokeAll}>
      <h4>全部撤销</h4><label>撤销原因<input required value={revokeReason} disabled={busy} onChange={(event) => setRevokeReason(event.target.value)} /></label>
      <button className="primary-button" disabled={busy}>撤销全部授权</button>
    </form>}
    {revokeTarget && <form className="auth-form member-action" onSubmit={revokeOne}>
      <h4>撤销单份授权 · {revokeTarget.role.name}</h4>
      <label>撤销原因<input required value={revokeReason} disabled={busy} onChange={(event) => setRevokeReason(event.target.value)} /></label>
      <div className="form-actions"><button className="primary-button" disabled={busy}>确认撤销</button>
        <button type="button" className="quiet-button" onClick={() => setRevokeTarget(undefined)}>取消</button></div>
    </form>}
    {conflict && <button className="quiet-button" onClick={() => { setConflict(false); setRevision((value) => value + 1) }}>授权版本已变化，刷新后重试</button>}
    {actionError && <p className="auth-error" role="alert">{actionError}</p>}
    {notice && <p className="success-message" role="status">{notice}</p>}
  </section>
}

function GrantFields({ form, setForm, roles, scopeOptions, busy }: {
  form: GrantForm
  setForm: (value: GrantForm) => void
  roles: Role[]
  scopeOptions: VisibleScope[]
  busy: boolean
}) {
  return <div className="tenant-fields"><label>角色<select required value={form.roleId} disabled={busy}
    onChange={(event) => setForm({ ...form, roleId: event.target.value })}><option value="">请选择角色</option>
    {roles.map((role) => <option key={role.id} value={role.id}>{role.name}（v{role.version}）</option>)}</select></label>
    <label>授权范围<select required value={form.scopeId} disabled={busy}
      onChange={(event) => setForm({ ...form, scopeId: event.target.value })}><option value="">请选择范围</option>
      {scopeOptions.map((scope) => <option key={scope.id} value={scope.id}>{scopeText(scope)}</option>)}</select></label>
    <label>开始时间<input required type="datetime-local" value={form.startsAt} disabled={busy}
      onChange={(event) => setForm({ ...form, startsAt: event.target.value })} /></label>
    <label>结束时间<input required type="datetime-local" value={form.endsAt} disabled={busy}
      onChange={(event) => setForm({ ...form, endsAt: event.target.value })} /></label></div>
}

function isGrantConflict(error: unknown): boolean {
  return error instanceof ApiError && (error.code === 'GRANT_REVISION_CONFLICT'
    || error.code === 'VERSION_CONFLICT' || error.status === 409)
}

function grantScopeText(grant: MemberGrant, scopes: VisibleScope[]): string {
  if (grant.scopeType === 'tenant') return '全租户范围'
  const match = scopes.find((scope) => scope.scopeType === grant.scopeType
    && scope.organizationId === grant.organizationId && scope.storeId === grant.storeId
    && scope.departmentId === grant.departmentId)
  return match ? scopeText(match) : scopeFallback(grant.scopeType)
}

function scopeText(scope: VisibleScope): string {
  return [scope.organizationName, scope.storeName, scope.departmentName].filter(Boolean).join(' / ')
}

function scopeFallback(scopeType: string): string {
  if (scopeType === 'store') return '门店授权范围（名称不可用）'
  if (scopeType === 'department') return '部门授权范围（名称不可用）'
  return '机构授权范围（名称不可用）'
}

const formatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function formatDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : formatter.format(date)
}

function today(): string {
  return new Date().toISOString().slice(0, 16)
}

function oneMonthLater(): string {
  const date = new Date()
  date.setMonth(date.getMonth() + 1)
  return date.toISOString().slice(0, 16)
}
function validGrantForm(form: GrantForm, roles: Role[], scopes: VisibleScope[]): GrantForm {
  const roleId = form.roleId && roles.some((role) => role.id === form.roleId) ? form.roleId : roles[0]?.id ?? ''
  const scopeId = form.scopeId && scopes.some((scope) => scope.id === form.scopeId) ? form.scopeId : scopes[0]?.id ?? ''
  return roleId === form.roleId && scopeId === form.scopeId ? form : { ...form, roleId, scopeId }
}