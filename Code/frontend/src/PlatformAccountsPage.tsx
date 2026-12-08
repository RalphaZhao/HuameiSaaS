import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { passwordPolicyMessage, passwordValid } from './access'
import { ApiError } from './auth'
import {
  accountApi,
  roleApi,
  type AccountFilters,
  type AccountBindingDraft,
  type AccountRoleBindingInput,
  type AccountList,
  type PlatformAccount,
  type PlatformAccountStatus,
  type Role,
  type RoleSummary,
} from './governance'
import { IdempotencyKeys } from './idempotency'
import { managedSessionApi } from './security'
import { SessionsPage } from './SessionsPage'
import { handleTenantError, isVersionConflict, tenantError } from './tenants'

const pageSize = 20
const initialList: AccountList = {
  items: [], total: 0, page: 1, pageSize,
  permissions: { canCreate: false, canUpdate: false, canChangeStatus: false, canBindRoles: false },
}

export function PlatformAccountsPage({ onExpired, canManageSessions = false }: { onExpired: () => void; canManageSessions?: boolean }) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<PlatformAccountStatus | ''>('')
  const [roleId, setRoleId] = useState('')
  const [filters, setFilters] = useState<AccountFilters>({ q: '', status: '', roleId: '', page: 1, pageSize })
  const [result, setResult] = useState<AccountList>(initialList)
  const [roles, setRoles] = useState<Role[]>([])
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState<PlatformAccount>()
  const [creating, setCreating] = useState(false)
  const [form, setForm] = useState({
    username: '', displayName: '', contact: '', initialPassword: '', passwordConfirmation: '', roleIds: [] as string[],
  })
  const [profile, setProfile] = useState({ displayName: '', contact: '' })
  const [bindings, setBindings] = useState<AccountBindingDraft[]>([])
  const [bindingRoleChoices, setBindingRoleChoices] = useState<RoleSummary[]>([])
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [conflict, setConflict] = useState(false)
  const idempotency = useRef(new IdempotencyKeys())
  const selectedSessionApi = useMemo(() => selected
    ? managedSessionApi('platform', selected.id)
    : undefined, [selected?.id])

  useEffect(() => {
    const controller = new AbortController()
    setPending(true)
    setError('')
    accountApi.list(filters, controller.signal).then(setResult).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && (failure.status === 403 || failure.status === 404)) {
        setResult(initialList)
        setSelected(undefined)
        setError(tenantError(failure))
      } else handleTenantError(failure, onExpired, setError)
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [filters, onExpired, revision])

  useEffect(() => {
    const controller = new AbortController()
    roleApi.list({ kind: 'platform' }, { q: '', surface: 'platform', status: 'active', tenantId: '', page: 1, pageSize: 100 }, controller.signal)
      .then((data) => setRoles(data.items)).catch(() => setRoles([]))
    return () => controller.abort()
  }, [])

  const pages = Math.max(1, Math.ceil(result.total / result.pageSize))
  const permissions = result.permissions

  function clearAction() {
    setActionError('')
    setNotice('')
    setConflict(false)
  }

  async function openDetail(account: PlatformAccount) {
    setActionError('')
    setNotice('')
    setReason('')
    try {
      const detail = await accountApi.detail(account.id)
      setSelected(detail)
      setProfile({ displayName: detail.displayName, contact: detail.contact })
      setBindingRoleChoices(detail.bindings.map((binding) => binding.role))
      setBindings(detail.bindings.map((binding) => ({
        roleId: binding.role.id, tenantId: binding.tenantId, scopeType: binding.scopeType,
        organizationId: binding.organizationId, storeId: binding.storeId, departmentId: binding.departmentId,
        status: binding.status,
      })))
    } catch (failure) {
      handleTenantError(failure, onExpired, setActionError)
    }
  }

  async function createAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!passwordValid(form.initialPassword)) {
      setActionError(passwordPolicyMessage)
      return
    }
    if (form.initialPassword !== form.passwordConfirmation) {
      setActionError('两次输入的初始密码不一致。')
      return
    }
    setBusy(true)
    clearAction()
    try {
      const body = {
        username: form.username.trim(), displayName: form.displayName.trim(),
        contact: form.contact.trim(), initialPassword: form.initialPassword, roleIds: form.roleIds,
      }
      const created = await accountApi.create(body, idempotency.current.keyFor({ operation: 'platform.account.create', resourceId: body.username }, body))
      setCreating(false)
      idempotency.current.clear()
      setForm({ username: '', displayName: '', contact: '', initialPassword: '', passwordConfirmation: '', roleIds: [] })
      setSelected(created)
      setRevision((value) => value + 1)
      setNotice('平台账号已创建。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || busy) return
    setBusy(true)
    clearAction()
    try {
      const body = { displayName: profile.displayName.trim(), contact: profile.contact.trim(), version: selected.version }
      const updated = await accountApi.update(selected.id, body.displayName, body.contact, body.version)
      setSelected(updated)
      setRevision((value) => value + 1)
      setNotice('账号资料已更新。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  async function changeStatus(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || busy) return
    const submittedReason = reason.trim()
    if (!submittedReason) {
      setActionError('请输入状态变更原因。')
      return
    }
    const target: PlatformAccountStatus = selected.status === 'active' ? 'disabled' : 'active'
    setBusy(true)
    clearAction()
    try {
      const body = { version: selected.version, status: target, reason: submittedReason }
      const updated = await accountApi.changeStatus(selected.id, body.version, body.status, body.reason)
      setSelected(updated)
      setReason('')
      setRevision((value) => value + 1)
      setNotice(target === 'disabled' ? '账号已停用。' : '账号已启用。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  async function bindRoles(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || busy) return
    const submittedReason = reason.trim()
    if (!submittedReason) {
      setActionError('请输入角色绑定原因。')
      return
    }
    setBusy(true)
    clearAction()
    try {
      const bindingsForApi: AccountRoleBindingInput[] = bindings.map(({ status: _status, ...binding }) => binding)
      const body = { version: selected.version, bindings: bindingsForApi, reason: submittedReason }
      const updated = await accountApi.bindRoles(selected.id, body.version, body.bindings, body.reason)
      setSelected(updated)
      setReason('')
      setRevision((value) => value + 1)
      setNotice('平台角色绑定已更新。')
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  function toggleRole(values: string[], id: string): string[] {
    return values.includes(id) ? values.filter((value) => value !== id) : [...values, id]
  }

  function updateBinding(index: number, next: Partial<AccountBindingDraft>) {
    setBindings((current) => current.map((binding, position) => position === index ? { ...binding, ...next } : binding))
  }

  function addBinding() {
    setBindings((current) => [...current, {
      roleId: '', tenantId: null, scopeType: 'tenant', organizationId: null,
      storeId: null, departmentId: null, status: 'active',
    }])
  }

  const bindingRoles = [...roles.map((role) => ({ id: role.id, code: role.code, name: role.name, surface: role.surface, version: role.version })), ...bindingRoleChoices]
    .filter((role, index, all) => all.findIndex((item) => item.id === role.id) === index)
  return (
    <section className="panel governance-page" aria-labelledby="accounts-heading">
      <div className="panel-heading"><div><p className="eyebrow">平台身份治理</p><h2 id="accounts-heading">平台账号</h2></div>
        {permissions.canCreate && <button type="button" className="primary-button" onClick={() => {
          setCreating(true)
          clearAction()
        }}>创建平台账号</button>}
      </div>
      <form className="tenant-filters account-filters" onSubmit={(event) => {
        event.preventDefault()
        setFilters({ q: query.trim(), status, roleId, page: 1, pageSize })
      }}>
        <label>搜索<input value={query} placeholder="账号或姓名" onChange={(event) => setQuery(event.target.value)} /></label>
        <label>状态<select value={status} onChange={(event) => setStatus(event.target.value as PlatformAccountStatus | '')}>
          <option value="">全部状态</option><option value="active">正常</option><option value="disabled">停用</option>
        </select></label>
        <label>角色<select value={roleId} onChange={(event) => setRoleId(event.target.value)}>
          <option value="">全部角色</option>{roles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
        </select></label>
        <div className="filter-actions"><button className="primary-button" disabled={pending}>查询</button>
          <button type="button" className="quiet-button" onClick={() => {
            setQuery(''); setStatus(''); setRoleId('')
            setFilters({ q: '', status: '', roleId: '', page: 1, pageSize })
          }}>重置</button></div>
      </form>

      {pending && <p role="status">正在加载平台账号</p>}
      {error && <div className="state-message error-state" role="alert"><p>{error}</p>
        <button type="button" className="quiet-button" onClick={() => setRevision((value) => value + 1)}>重试加载</button></div>}
      {!pending && !error && result.items.length === 0 && <p className="empty-inline">暂无符合条件的平台账号。</p>}
      {!pending && !error && result.items.length > 0 && <div className="tenant-table-wrap"><table className="tenant-table">
        <thead><tr><th>账号</th><th>状态</th><th>角色</th><th>authEpoch</th><th>操作</th></tr></thead>
        <tbody>{result.items.map((account) => <tr key={account.id}>
          <td><strong>{account.displayName}</strong><div className="cell-subtitle">@{account.username}</div></td>
          <td>{account.status === 'active' ? '正常' : '停用'}{account.lastAdmin && <div className="risk-note">最后管理员</div>}</td>
          <td>{account.roles.filter((binding) => binding.status === 'active').map((binding) => binding.role.name).join('、') || '未绑定'}</td>
          <td>{account.authEpoch}</td>
          <td><button type="button" className="quiet-button" onClick={() => openDetail(account)}>查看详情</button></td>
        </tr>)}</tbody>
      </table></div>}
      {result.total > 0 && <div className="pagination"><span>共 {result.total} 个账号</span><div>
        <button type="button" className="quiet-button" disabled={result.page <= 1}
          onClick={() => setFilters((current) => ({ ...current, page: current.page - 1 }))}>上一页</button>
        <span>第 {result.page} / {pages} 页</span>
        <button type="button" className="quiet-button" disabled={result.page >= pages}
          onClick={() => setFilters((current) => ({ ...current, page: current.page + 1 }))}>下一页</button>
      </div></div>}

      {selected && <section className="detail-section account-detail" aria-labelledby="account-detail-heading">
        <div className="section-heading"><div><h3 id="account-detail-heading">{selected.displayName}</h3><p>@{selected.username} · authEpoch {selected.authEpoch}</p></div>
          <button type="button" className="quiet-button" onClick={() => setSelected(undefined)}>关闭详情</button></div>
        {selected.lastAdmin && <p className="risk-banner" role="status">该账号是最后一位有效平台管理员，停用或撤销角色会受到服务端保护。</p>}
        {permissions.canUpdate && <form className="auth-form member-action" onSubmit={saveProfile}>
          <h4>修改账号资料</h4><div className="tenant-fields"><label>显示名称<input required value={profile.displayName} disabled={busy}
            onChange={(event) => setProfile({ ...profile, displayName: event.target.value })} /></label>
            <label>联系方式<input required value={profile.contact} disabled={busy}
              onChange={(event) => setProfile({ ...profile, contact: event.target.value })} /></label></div>
          <button className="primary-button" disabled={busy}>保存资料</button></form>}
        {permissions.canBindRoles && <form className="auth-form member-action" onSubmit={bindRoles}>
          <h4>平台角色绑定</h4>
          <p className="form-hint">编辑时完整保留租户、授权范围与绑定状态；全局平台角色必须保持 tenantId 为空。</p>
          <div className="binding-list">{bindings.map((binding, index) => <div className="binding-row" key={`${binding.roleId}-${index}`}>
            <label>角色<select required value={binding.roleId} disabled={busy}
              onChange={(event) => updateBinding(index, { roleId: event.target.value })}>
              <option value="">请选择角色</option>{bindingRoles.map((role) => <option key={role.id} value={role.id}>{role.name}（{role.code}）</option>)}
            </select></label>
            <label>租户 ID<input value={binding.tenantId ?? ''} disabled={busy} placeholder="全局角色留空"
              onChange={(event) => updateBinding(index, { tenantId: event.target.value.trim() || null })} /></label>
            <label>范围类型<select value={binding.scopeType} disabled={busy}
              onChange={(event) => updateBinding(index, { scopeType: event.target.value as AccountRoleBindingInput['scopeType'] })}>
              <option value="tenant">租户</option><option value="organization">机构</option>
              <option value="store">门店</option><option value="department">部门</option>
            </select></label>
            <label>机构 ID<input value={binding.organizationId ?? ''} disabled={busy}
              onChange={(event) => updateBinding(index, { organizationId: event.target.value.trim() || null })} /></label>
            <label>门店 ID<input value={binding.storeId ?? ''} disabled={busy}
              onChange={(event) => updateBinding(index, { storeId: event.target.value.trim() || null })} /></label>
            <label>部门 ID<input value={binding.departmentId ?? ''} disabled={busy}
              onChange={(event) => updateBinding(index, { departmentId: event.target.value.trim() || null })} /></label>
            <span className="binding-status">绑定状态：{binding.status === 'active' ? '有效' : '已撤销'}</span>
            <button type="button" className="quiet-button" disabled={busy}
              onClick={() => setBindings((current) => current.filter((_, position) => position !== index))}>移除</button>
          </div>)}</div>
          <button type="button" className="quiet-button" disabled={busy} onClick={addBinding}>新增角色绑定</button>
          <label>绑定原因<input required value={reason} disabled={busy} onChange={(event) => setReason(event.target.value)} /></label>
          <button className="primary-button" disabled={busy}>保存角色绑定</button></form>}
        {permissions.canChangeStatus && <form className="auth-form member-action" onSubmit={changeStatus}>
          <h4>{selected.status === 'active' ? '停用账号' : '启用账号'}</h4>
          <label>状态变更原因<input required value={reason} disabled={busy} onChange={(event) => setReason(event.target.value)} /></label>
          <button className="primary-button" disabled={busy}>{selected.status === 'active' ? '停用账号' : '启用账号'}</button></form>}
        {conflict && <button type="button" className="quiet-button" onClick={() => {
          setRevision((value) => value + 1)
          if (selected) openDetail(selected)
        }}>刷新账号详情</button>}
        {actionError && <p className="auth-error" role="alert">{actionError}</p>}
        {notice && <p className="success-message" role="status">{notice}</p>}
      </section>}

      {selectedSessionApi && <SessionsPage key={'account-sessions-' + selected?.id} api={selectedSessionApi}
        title="账号登录会话" embedded canManage={canManageSessions} onExpired={onExpired} />}

      {creating && <section className="detail-section entity-editor" aria-labelledby="create-account-heading">
        <h3 id="create-account-heading">创建平台账号</h3>
        <form className="auth-form" onSubmit={createAccount}>
          <div className="tenant-fields"><label>账号<input required value={form.username} disabled={busy}
            onChange={(event) => setForm({ ...form, username: event.target.value })} /></label>
            <label>显示名称<input required value={form.displayName} disabled={busy}
              onChange={(event) => setForm({ ...form, displayName: event.target.value })} /></label>
            <label>联系方式<input required value={form.contact} disabled={busy}
              onChange={(event) => setForm({ ...form, contact: event.target.value })} /></label>
            <label>初始密码<input required type="password" autoComplete="new-password" value={form.initialPassword} disabled={busy}
              onChange={(event) => setForm({ ...form, initialPassword: event.target.value })} /></label>
            <label>确认初始密码<input required type="password" autoComplete="new-password" value={form.passwordConfirmation} disabled={busy}
              onChange={(event) => setForm({ ...form, passwordConfirmation: event.target.value })} /></label></div>
          <p className="form-hint">{passwordPolicyMessage}。</p>
          <div className="role-checkboxes">{roles.map((role) => <label key={role.id}>
            <input type="checkbox" checked={form.roleIds.includes(role.id)} disabled={busy}
              onChange={() => setForm({ ...form, roleIds: toggleRole(form.roleIds, role.id) })} />{role.name}
          </label>)}</div>
          {actionError && <p className="auth-error" role="alert">{actionError}</p>}
          <div className="form-actions"><button className="primary-button" disabled={busy}>{busy ? '正在创建' : '创建账号'}</button>
            <button type="button" className="quiet-button" disabled={busy} onClick={() => setCreating(false)}>取消</button></div>
        </form>
      </section>}
    </section>
  )
}
