import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import {
  deliveryStatusLabels,
  memberApi,
  memberStatusLabels,
  type MemberDetail,
  type MemberFilters,
  type MemberPermissions,
  type MemberScopeContext,
  type MemberStatus,
  type TeamMember,
} from './members'
import {
  MemberDetailPanel,
  MemberFormFields,
  emptyMemberForm,
  newMemberForm,
  scopeInputFromForm,
  type MemberFormState,
} from './MemberActions'
import { ApiError } from './auth'
import { CsvExportPanel } from './CsvExportPanel'
import { roleApi, type Role } from './governance'
import { MemberGrantsPanel } from './MemberGrantsPanel'
import { managedSessionApi } from './security'
import { SessionsPage } from './SessionsPage'
import { handleTenantError, isVersionConflict, tenantError } from './tenants'
import type { VisibleScope } from './workspace'

const pageSize = 20

export function MemberManagement({ scope, permissions, visibleScopes, onExpired, embedded = false, canExport = false, canManageSessions = false }: {
  scope: MemberScopeContext
  permissions: MemberPermissions
  visibleScopes: VisibleScope[]
  onExpired: () => void
  embedded?: boolean
  canExport?: boolean
  canManageSessions?: boolean
}) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<MemberStatus | ''>('')
  const [filters, setFilters] = useState<MemberFilters>({ q: '', status: '', page: 1, pageSize })
  const [items, setItems] = useState<TeamMember[]>([])
  const [roles, setRoles] = useState<Role[]>([])
  const [rolesPending, setRolesPending] = useState(true)
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pending, setPending] = useState(permissions.canRead)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState<MemberDetail>()
  const [detailPending, setDetailPending] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [detailRevision, setDetailRevision] = useState(0)
  const [profile, setProfile] = useState({ displayName: '', contact: '' })
  const [profileBusy, setProfileBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [actionNotice, setActionNotice] = useState('')
  const [conflict, setConflict] = useState(false)
  const [statusReason, setStatusReason] = useState('')
  const [creating, setCreating] = useState(false)
  const [form, setForm] = useState<MemberFormState>(emptyMemberForm)
  const [formBusy, setFormBusy] = useState(false)
  const [formError, setFormError] = useState('')
  const createAttempt = useRef({ fingerprint: '', key: '' })
  const selectedSessionApi = useMemo(() => selected
    ? managedSessionApi(scope.kind, selected.id, scope.tenantId)
    : undefined, [scope.kind, scope.tenantId, selected?.id])

  useEffect(() => {
    if (!permissions.canRead) {
      setPending(false)
      return
    }
    const controller = new AbortController()
    setPending(true)
    setError('')
    memberApi.list(scope, filters, controller.signal).then((result) => {
      setItems(result.items)
      setTotal(result.total)
      setPage(result.page)
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && (failure.status === 403 || failure.status === 404)) {
        setItems([])
        setTotal(0)
        setSelected(undefined)
        setError(tenantError(failure))
      } else handleTenantError(failure, onExpired, setError)
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [filters, onExpired, permissions.canRead, revision, scope])

  useEffect(() => {
    if (!permissions.canRead) {
      setRolesPending(false)
      return
    }
    const controller = new AbortController()
    setRolesPending(true)
    roleApi.options(scope, controller.signal).then((data) => setRoles(data.items)).catch(() => setRoles([])).finally(() => {
      if (!controller.signal.aborted) setRolesPending(false)
    })
    return () => controller.abort()
  }, [scope])
  useEffect(() => {
    if (!selected) return
    const controller = new AbortController()
    setDetailPending(true)
    setDetailError('')
    memberApi.detail(scope, selected.id, controller.signal).then((data) => {
      setSelected(data)
      setProfile({ displayName: data.displayName, contact: data.contact })
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && (failure.status === 403 || failure.status === 404)) {
        setSelected(undefined)
        setItems([])
        setTotal(0)
        setError(tenantError(failure))
      } else handleTenantError(failure, onExpired, setDetailError)
    }).finally(() => {
      if (!controller.signal.aborted) setDetailPending(false)
    })
    return () => controller.abort()
  }, [detailRevision, onExpired, scope, selected?.id])

  if (!permissions.canRead) {
    return (
      <section className={`detail-section ${embedded ? '' : 'panel members-page'}`} aria-labelledby="members-permission-heading">
        <h3 id="members-permission-heading">成员与账号</h3>
        <p className="permission-note" role="status">无权限查看租户成员。</p>
      </section>
    )
  }

  function clearActionState() {
    setActionError('')
    setActionNotice('')
    setConflict(false)
  }

  function updateSelected(member: MemberDetail, notice: string) {
    setSelected(member)
    setProfile({ displayName: member.displayName, contact: member.contact })
    setActionNotice(notice)
    setRevision((value) => value + 1)
  }

  function refreshList() {
    setRevision((value) => value + 1)
    if (selected) setDetailRevision((value) => value + 1)
    clearActionState()
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || profileBusy) return
    setProfileBusy(true)
    clearActionState()
    try {
      const result = await memberApi.update(scope, selected.id, profile.displayName.trim(), profile.contact.trim(), selected.version)
      updateSelected(result, '成员资料已更新。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setProfileBusy(false)
    }
  }

  async function renewInvitation() {
    if (!selected || profileBusy) return
    setProfileBusy(true)
    clearActionState()
    try {
      const result = await memberApi.renewInvitation(scope, selected.id, selected.version)
      updateSelected(result.member, '邀请已续期，请关注投递状态。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setProfileBusy(false)
    }
  }

  async function changeStatus(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || profileBusy) return
    const reason = statusReason.trim()
    if (!reason || Array.from(reason).length > 500) {
      setActionError('请输入 1 至 500 字的状态变更原因。')
      return
    }
    const targetStatus: MemberStatus = selected.status === 'disabled' ? 'active' : 'disabled'
    setProfileBusy(true)
    clearActionState()
    try {
      const result = await memberApi.changeStatus(scope, selected.id, selected.version, targetStatus, reason)
      setStatusReason('')
      updateSelected(result, targetStatus === 'disabled' ? '成员已停用。' : '成员已恢复。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setProfileBusy(false)
    }
  }

  async function replaceScope(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || profileBusy) return
    const input = scopeInputFromForm(form, visibleScopes)
    if (!input) {
      setActionError('请选择授权范围并填写角色 ID。')
      return
    }
    setProfileBusy(true)
    clearActionState()
    try {
      const result = await memberApi.replaceScope(scope, selected.id, selected.version, input.roleId, input.scopeType,
        input.organizationId, input.storeId, input.departmentId, input.validUntil)
      updateSelected(result, '成员基础范围已替换。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setProfileBusy(false)
    }
  }

  async function createMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (formBusy) return
    const input = scopeInputFromForm(form, visibleScopes)
    if (!input) {
      setFormError('请选择基础授权范围并填写角色 ID。')
      return
    }
    setFormBusy(true)
    setFormError('')
    try {
      const body = {
        username: form.username.trim(),
        displayName: form.displayName.trim(),
        contact: form.contact.trim(),
        roleId: input.roleId,
        scopeType: input.scopeType,
        organizationId: input.organizationId,
        storeId: input.storeId,
        departmentId: input.departmentId,
        validUntil: input.validUntil,
      }
      const fingerprint = JSON.stringify(body)
      if (createAttempt.current.fingerprint !== fingerprint) {
        createAttempt.current = { fingerprint, key: crypto.randomUUID() }
      }
      const result = await memberApi.create(scope, body, createAttempt.current.key)
      createAttempt.current = { fingerprint: '', key: '' }
      setCreating(false)
      setForm(emptyMemberForm)
      setSelected(result.member)
      setRevision((value) => value + 1)
      setActionNotice('成员已创建并生成邀请。')
    } catch (failure) {
      handleTenantError(failure, onExpired, setFormError)
    } finally {
      setFormBusy(false)
    }
  }

  function openCreate() {
    setCreating(true)
    setForm(newMemberForm(visibleScopes))
    setFormError('')
  }

  const pages = Math.max(1, Math.ceil(total / pageSize))
  const canCreate = permissions.canInvite
  return (
    <section className={`${embedded ? 'detail-section' : 'panel members-page'}`} aria-labelledby="members-heading">
      <div className="panel-heading">
        <div><p className="eyebrow">租户成员目录</p><h3 id="members-heading">成员与账号</h3></div>
        {canCreate && <button type="button" className="primary-button" disabled={rolesPending || roles.length === 0 || visibleScopes.length === 0}
          onClick={openCreate}>{rolesPending ? '正在加载角色' : '创建并邀请成员'}</button>}
      </div>
      <form className="tenant-filters member-filters" onSubmit={(event) => {
        event.preventDefault()
        setFilters({ q: query.trim(), status, page: 1, pageSize })
      }}>
        <label>搜索<input value={query} placeholder="账号、姓名或联系方式" onChange={(event) => setQuery(event.target.value)} /></label>
        <label>状态<select value={status} onChange={(event) => {
          const next = event.target.value as MemberStatus | ''
          setStatus(next)
          setFilters((current) => ({ ...current, status: next, page: 1 }))
        }}><option value="">全部状态</option><option value="invited">待激活</option><option value="active">正常</option><option value="disabled">停用</option></select></label>
        <div className="filter-actions"><button className="primary-button" disabled={pending}>查询</button>
          <button type="button" className="quiet-button" disabled={pending} onClick={() => {
            setQuery('')
            setStatus('')
            setFilters({ q: '', status: '', page: 1, pageSize })
          }}>重置</button></div>
      </form>

      {pending && <p role="status">正在加载成员目录</p>}
      {error && <div className="state-message error-state" role="alert"><p>{error}</p><button className="quiet-button" onClick={refreshList}>重试加载</button></div>}
      {!pending && !error && items.length === 0 && <p className="empty-inline">暂无符合条件的成员。</p>}
      {!pending && !error && items.length > 0 && <div className="tenant-table-wrap"><table className="tenant-table">
        <thead><tr><th>成员</th><th>联系方式</th><th>账号状态</th><th>邀请投递</th><th>操作</th></tr></thead>
        <tbody>{items.map((member) => <tr key={member.id}>
          <td><strong>{member.displayName}</strong><div className="cell-subtitle">{member.username}</div></td>
          <td>{member.contact || '—'}</td><td>{memberStatusLabels[member.status]}</td>
          <td>{member.invitation ? deliveryStatusLabels[member.invitation.status] : '无邀请'}</td>
          <td><button type="button" className="quiet-button" onClick={() => {
            setSelected(member)
            setProfile({ displayName: member.displayName, contact: member.contact })
            clearActionState()
          }}>查看详情</button></td>
        </tr>)}</tbody>
      </table></div>}
      {total > 0 && <div className="pagination"><span>共 {total} 位成员</span><div>
        <button type="button" className="quiet-button" disabled={page <= 1}
          onClick={() => setFilters((current) => ({ ...current, page: current.page - 1 }))}>上一页</button>
        <span>第 {page} / {pages} 页</span>
        <button type="button" className="quiet-button" disabled={page >= pages}
          onClick={() => setFilters((current) => ({ ...current, page: current.page + 1 }))}>下一页</button>
      </div></div>}

      {selected && <MemberDetailPanel selected={selected} detailPending={detailPending} detailError={detailError}
        permissions={permissions} visibleScopes={visibleScopes} roles={roles} profile={profile} setProfile={setProfile}
        profileBusy={profileBusy} actionError={actionError} actionNotice={actionNotice} conflict={conflict}
        statusReason={statusReason} setStatusReason={setStatusReason} form={form} setForm={setForm}
        onRefresh={refreshList} onClose={() => setSelected(undefined)} onProfile={saveProfile}
        onRenew={renewInvitation} onChangeStatus={changeStatus} onReplaceScope={replaceScope} />}

      {selected && <MemberGrantsPanel key={selected.id} scope={scope} memberId={selected.id} roles={roles} scopeOptions={visibleScopes} onExpired={onExpired} />}

      {selectedSessionApi && <SessionsPage key={'member-sessions-' + selected?.id} api={selectedSessionApi}
        title="成员登录会话" embedded canManage={canManageSessions} onExpired={onExpired} />}

      {canExport && <CsvExportPanel context={{ audience: scope.kind, tenantId: scope.tenantId, kind: 'members' }} canGenerate onExpired={onExpired} />}

      {creating && <section className="detail-section entity-editor" aria-labelledby="create-member-heading">
        <h3 id="create-member-heading">创建并邀请成员</h3>
        <form className="auth-form" onSubmit={createMember}>
          <MemberFormFields form={form} setForm={setForm} visibleScopes={visibleScopes} roles={roles} busy={formBusy} />
          {formError && <p className="auth-error" role="alert">{formError}</p>}
          <div className="form-actions"><button className="primary-button" disabled={formBusy}>{formBusy ? '正在创建' : '保存并生成邀请'}</button>
            <button type="button" className="quiet-button" disabled={formBusy} onClick={() => setCreating(false)}>取消</button></div>
        </form>
      </section>}
    </section>
  )
}
