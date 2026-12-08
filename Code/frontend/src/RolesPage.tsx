import { useEffect, useState, type FormEvent } from 'react'
import { ApiError } from './auth'
import {
  roleApi,
  type PermissionAction,
  type Role,
  type RoleFilters,
  type RoleList,
  type RoleMember,
  type RolePreview,
  type RoleVersion,
  type RoleStatus,
  type RoleSurface,
  type RoleWriteInput,
} from './governance'
import { handleTenantError, isVersionConflict, tenantError } from './tenants'

const pageSize = 20
const initialList: RoleList = {
  items: [], total: 0, page: 1, pageSize,
  permissions: { canCreate: false, canEdit: false, canDisable: false, canPreview: false },
}
const surfaceLabels: Record<RoleSurface, string> = {
  platform: '平台角色',
  tenant_template: '租户模板',
  tenant_custom: '租户专属角色',
}

interface RoleForm {
  code: string
  name: string
  description: string
  actionCodes: string[]
  version: number
}

const emptyForm: RoleForm = { code: '', name: '', description: '', actionCodes: [], version: 0 }

export function RolesPage({ onExpired, context = 'platform', tenantId: fixedTenantId = '' }: {
  onExpired: () => void
  context?: 'platform' | 'tenant'
  tenantId?: string
}) {
  const [surface, setSurface] = useState<RoleSurface>(context === 'tenant' ? 'tenant_custom' : 'platform')
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<RoleStatus | ''>('')
  const [tenantId, setTenantId] = useState(fixedTenantId)
  const [filters, setFilters] = useState<RoleFilters>(() => ({
    q: '', surface: context === 'tenant' ? 'tenant_custom' : 'platform', status: '', tenantId: fixedTenantId, page: 1, pageSize,
  }))
  const [result, setResult] = useState<RoleList>(initialList)
  const [actions, setActions] = useState<PermissionAction[]>([])
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState<Role>()
  const [editing, setEditing] = useState<Role>()
  const [creating, setCreating] = useState(false)
  const [form, setForm] = useState<RoleForm>(emptyForm)
  const [preview, setPreview] = useState<RolePreview>()
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [reason, setReason] = useState('')
  const [members, setMembers] = useState<RoleMember[]>([])
  const [versions, setVersions] = useState<RoleVersion[]>([])

  useEffect(() => {
    if (surface !== 'platform' && !tenantId) {
      setResult(initialList)
      setPending(false)
      setError('租户模板和租户专属角色必须先指定租户。')
      return
    }
    const controller = new AbortController()
    setPending(true)
    setError('')
    roleApi.list({ kind: context, tenantId: tenantId || undefined }, filters, controller.signal).then(setResult).catch((failure: unknown) => {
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
  }, [filters, onExpired, revision, surface, tenantId])

  useEffect(() => {
    const controller = new AbortController()
    roleApi.actionsFor({ kind: context, tenantId: tenantId || undefined }, surface === 'platform' ? 'platform' : 'tenant', controller.signal).then((data) => setActions(data.items)).catch(() => setActions([]))
    return () => controller.abort()
  }, [surface])

  const pages = Math.max(1, Math.ceil(result.total / result.pageSize))
  const permissions = result.permissions
  const currentSurface = editing?.surface ?? surface

  function clearAction() {
    setActionError('')
    setNotice('')
  }

  function changeSurface(next: RoleSurface) {
    setSurface(next)
    setSelected(undefined)
    setEditing(undefined)
    setCreating(false)
    setPreview(undefined)
    setFilters((current) => ({ ...current, surface: next, tenantId: next === 'platform' ? '' : tenantId, page: 1 }))
  }

  async function openDetail(role: Role) {
    clearAction()
    try {
      const [detail, memberData, versionData] = await Promise.all([
        roleApi.detail({ kind: context, tenantId: tenantId || undefined }, role.id),
        roleApi.members({ kind: context, tenantId: tenantId || undefined }, role.id),
        roleApi.versions({ kind: context, tenantId: tenantId || undefined }, role.id),
      ])
      setSelected(detail)
      setMembers(memberData.items)
      setVersions(versionData.items)
    } catch (failure) {
      handleTenantError(failure, onExpired, setActionError)
    }
  }

  function openEdit(role: Role) {
    setEditing(role)
    setCreating(false)
    setForm({
      code: role.code, name: role.name, description: role.description,
      actionCodes: [...role.actionCodes], version: role.version,
    })
    setPreview(undefined)
    clearAction()
  }

  function openCreate() {
    setEditing(undefined)
    setCreating(true)
    setForm(emptyForm)
    setPreview(undefined)
    clearAction()
  }

  function changeForm(next: Partial<RoleForm>) {
    setForm((current) => ({ ...current, ...next }))
    setPreview(undefined)
    setActionError('')
    setNotice('')
  }

  async function requestPreview() {
    if (busy) return
    setBusy(true)
    clearAction()
    try {
      const payload: Omit<RoleWriteInput, 'previewToken'> = {
        code: form.code.trim(), name: form.name.trim(), description: form.description.trim(),
        surface: editing?.surface ?? surface, tenantId: tenantId || null,
        actionCodes: form.actionCodes, version: form.version,
      }
      const data = await roleApi.preview({ kind: context, tenantId: tenantId || undefined }, { ...payload, roleId: editing?.id ?? null })
      setPreview(data)
      setNotice('差异预览已生成，请确认后保存。')
    } catch (failure) {
      setPreview(undefined)
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!preview) {
      setActionError('保存前必须先打开并确认角色差异预览。')
      return
    }
    if (preview.roleVersion !== form.version) {
      setPreview(undefined)
      setActionError('角色版本已变化，请重新预览。')
      return
    }
    setBusy(true)
    clearAction()
    try {
      const payload: RoleWriteInput = {
        code: form.code.trim(), name: form.name.trim(), description: form.description.trim(),
        surface: editing?.surface ?? surface, tenantId: tenantId || null,
        actionCodes: form.actionCodes, version: form.version, previewToken: preview.previewToken,
      }
      const saved = editing
        ? await roleApi.update({ kind: context, tenantId: tenantId || undefined }, editing.id, payload)
        : await roleApi.create({ kind: context, tenantId: tenantId || undefined }, payload)
      setSelected(saved)
      setEditing(undefined)
      setCreating(false)
      setPreview(undefined)
      setRevision((value) => value + 1)
      setNotice('角色已保存。')
    } catch (failure) {
      if (failure instanceof ApiError && (failure.status === 428
        || failure.code === 'PREVIEW_EXPIRED' || failure.code === 'PREVIEW_TOKEN_EXPIRED'
        || failure.code === 'PREVIEW_TOKEN_INVALID' || isVersionConflict(failure))) {
        setPreview(undefined)
      }
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  async function changeStatus(target: Role) {
    const submittedReason = reason.trim()
    if (!submittedReason) {
      setActionError('请输入角色状态变更原因。')
      return
    }
    setBusy(true)
    clearAction()
    try {
      const next: RoleStatus = target.status === 'active' ? 'disabled' : 'active'
      const body = { version: target.version, status: next, reason: submittedReason }
      const updated = await roleApi.changeStatus({ kind: context, tenantId: tenantId || undefined }, target.id, body.version, body.status, body.reason)
      setSelected(updated)
      setReason('')
      setRevision((value) => value + 1)
      setNotice(next === 'disabled' ? '角色已停用。' : '角色已启用。')
    } catch (failure) {
      handleTenantError(failure, onExpired, setActionError)
    } finally {
      setBusy(false)
    }
  }

  const availableSurfaces: RoleSurface[] = context === 'tenant'
    ? ['tenant_template', 'tenant_custom']
    : ['platform', 'tenant_template', 'tenant_custom']
  const actionsByRisk = {
    high: actions.filter((action) => action.risk === 'high'),
    medium: actions.filter((action) => action.risk === 'medium'),
    low: actions.filter((action) => action.risk === 'low'),
  }

  return <section className="panel governance-page" aria-labelledby="roles-heading">
    <div className="panel-heading"><div><p className="eyebrow">角色版本治理</p><h2 id="roles-heading">角色与权限</h2></div>
      {permissions.canCreate && <button type="button" className="primary-button" onClick={openCreate}>新建角色</button>}
    </div>
    <div className="detail-tabs role-surfaces" role="tablist" aria-label="角色分面">
      {availableSurfaces.map((item) => <button key={item} type="button" role="tab"
        aria-selected={surface === item} className={surface === item ? 'active' : ''} onClick={() => changeSurface(item)}>
        {surfaceLabels[item]}
      </button>)}
    </div>
    <form className="tenant-filters account-filters" onSubmit={(event) => {
      event.preventDefault()
      setFilters({ q: query.trim(), surface, status, tenantId, page: 1, pageSize })
    }}>
      <label>搜索<input value={query} placeholder="角色名称或编码" onChange={(event) => setQuery(event.target.value)} /></label>
      <label>状态<select value={status} onChange={(event) => setStatus(event.target.value as RoleStatus | '')}>
        <option value="">全部状态</option><option value="active">正常</option><option value="disabled">停用</option>
      </select></label>
      {surface !== 'platform' && <label>租户 ID<input required value={tenantId} onChange={(event) => setTenantId(event.target.value)} /></label>}
      <div className="filter-actions"><button className="primary-button" disabled={pending}>查询</button></div>
    </form>

    {pending && <p role="status">正在加载角色列表</p>}
    {error && <div className="state-message error-state" role="alert"><p>{error}</p>
      <button className="quiet-button" onClick={() => setRevision((value) => value + 1)}>重试加载</button></div>}
    {!pending && !error && result.items.length === 0 && <p className="empty-inline">当前分面暂无角色。</p>}
    {!pending && !error && result.items.length > 0 && <div className="tenant-table-wrap"><table className="tenant-table">
      <thead><tr><th>角色</th><th>分面</th><th>版本</th><th>受影响成员</th><th>状态</th><th>操作</th></tr></thead>
      <tbody>{result.items.map((role) => <tr key={role.id}>
        <td><strong>{role.name}</strong><div className="cell-subtitle">{role.code}</div></td>
        <td>{surfaceLabels[role.surface]}</td><td>{role.version}</td><td>{role.affectedMemberCount}</td>
        <td>{role.status === 'active' ? '正常' : '停用'}{role.builtIn && <div className="cell-subtitle">内置角色</div>}</td>
        <td><button className="quiet-button" onClick={() => openDetail(role)}>查看详情</button>{permissions.canEdit && !isProtectedRole(role) && <button className="quiet-button" onClick={() => openEdit(role)}>编辑</button>}</td>
      </tr>)}</tbody>
    </table></div>}
    {result.total > 0 && <div className="pagination"><span>共 {result.total} 个角色</span><div>
      <button className="quiet-button" disabled={result.page <= 1} onClick={() => setFilters((current) => ({ ...current, page: current.page - 1 }))}>上一页</button>
      <span>第 {result.page} / {pages} 页</span>
      <button className="quiet-button" disabled={result.page >= pages} onClick={() => setFilters((current) => ({ ...current, page: current.page + 1 }))}>下一页</button>
    </div></div>}

    {selected && <section className="detail-section role-detail" aria-labelledby="role-detail-heading">
      <div className="section-heading"><div><h3 id="role-detail-heading">{selected.name}</h3><p>{selected.code} · {surfaceLabels[selected.surface]} · 版本 {selected.version}</p></div>
        <button className="quiet-button" onClick={() => setSelected(undefined)}>关闭详情</button></div>
      {isProtectedRole(selected) && <p className="risk-banner" role="status">内置管理员角色受保护，不能编辑或停用。</p>}
      <p>{selected.description || '暂无角色说明。'}</p>
      <p>受影响成员：{selected.affectedMemberCount} 位</p>
      <ul className="permission-tags">{selected.actionCodes.map((code) => {
        const action = actions.find((item) => item.code === code)
        return <li key={code} className={action?.risk === 'high' ? 'high-risk' : ''}>{action?.name ?? '未知动作'} · {riskText(action?.risk)}</li>
      })}</ul>
      <h4>当前成员</h4>
      {members.length === 0 ? <p className="empty-inline">暂无受影响成员。</p> : <div className="tenant-table-wrap"><table className="tenant-table">
        <thead><tr><th>成员</th><th>类型</th><th>状态</th><th>authEpoch</th><th>角色版本</th></tr></thead>
        <tbody>{members.map((member) => <tr key={member.id}>
          <td>{member.displayName}<div className="cell-subtitle">{member.username}</div></td>
          <td>{member.subjectType === 'platform_account' ? '平台账号' : '租户成员'}</td>
          <td>{member.status}</td><td>{member.authEpoch}</td><td>{member.roleVersion}</td>
        </tr>)}</tbody>
      </table></div>}
      <h4>版本历史</h4>
      {versions.length === 0 ? <p className="empty-inline">暂无版本历史。</p> : <div className="tenant-table-wrap"><table className="tenant-table">
        <thead><tr><th>版本</th><th>名称</th><th>动作数</th><th>状态</th><th>创建时间</th></tr></thead>
        <tbody>{versions.map((version) => <tr key={`${version.roleId}-${version.version}`}>
          <td>{version.version}</td><td>{version.name}</td><td>{version.actionCodes.length}</td>
          <td>{version.status === 'active' ? '正常' : '停用'}</td><td>{formatDateTime(version.createdAt)}</td>
        </tr>)}</tbody>
      </table></div>}
      {permissions.canDisable && !isProtectedRole(selected) && <div className="member-action">
        <h4>{selected.status === 'active' ? '停用角色' : '启用角色'}</h4>
        <label>状态变更原因<input value={reason} onChange={(event) => setReason(event.target.value)} /></label>
        <button className="quiet-button" disabled={busy} onClick={() => changeStatus(selected)}>{selected.status === 'active' ? '停用角色' : '启用角色'}</button>
      </div>}
    </section>}

    {(editing || creating) && <section className="detail-section entity-editor" aria-labelledby="role-editor-heading">
      <h3 id="role-editor-heading">{editing ? '编辑角色' : '新建角色'} · {surfaceLabels[currentSurface]}</h3>
      <form className="auth-form" onSubmit={save}>
        <div className="tenant-fields"><label>角色编码<input required value={form.code} disabled={busy}
          onChange={(event) => changeForm({ code: event.target.value })} /></label>
          <label>角色名称<input required value={form.name} disabled={busy}
            onChange={(event) => changeForm({ name: event.target.value })} /></label>
          <label>角色说明<input value={form.description} disabled={busy}
            onChange={(event) => changeForm({ description: event.target.value })} /></label>
          {currentSurface !== 'platform' && <label>租户 ID<input required value={tenantId} disabled={busy}
            onChange={(event) => { setTenantId(event.target.value); setPreview(undefined) }} /></label>}</div>
        <div className="action-groups">{(['high', 'medium', 'low'] as const).map((risk) => <fieldset key={risk}>
          <legend>{riskText(risk)}动作</legend>
          {actionsByRisk[risk].map((action) => <label key={action.code}><input type="checkbox" checked={form.actionCodes.includes(action.code)} disabled={busy}
            onChange={() => changeForm({ actionCodes: form.actionCodes.includes(action.code)
              ? form.actionCodes.filter((code) => code !== action.code) : [...form.actionCodes, action.code] })} />
            {action.name}<span>{action.description}</span></label>)}
        </fieldset>)}</div>
        {preview && <div className="role-preview" role="status"><h4>差异预览</h4>
          <p>版本 {preview.roleVersion} → {preview.nextVersion}，受影响成员 {preview.affectedMemberCount} 位。</p>
          <PreviewActions title="新增动作" items={preview.addedActions} />
          <PreviewActions title="移除动作" items={preview.removedActions} />
          <PreviewActions title="新增高风险动作" items={preview.addedHighRiskActions} danger />
        </div>}
        {actionError && <p className="auth-error" role="alert">{actionError}</p>}
        {notice && <p className="success-message" role="status">{notice}</p>}
        <div className="form-actions"><button type="button" className="quiet-button" disabled={busy || !permissions.canPreview} onClick={requestPreview}>打开差异预览</button>
          <button className="primary-button" disabled={busy || !preview}>保存角色</button>
          <button type="button" className="quiet-button" disabled={busy} onClick={() => { setEditing(undefined); setCreating(false); setPreview(undefined) }}>取消</button>
        </div>
      </form>
    </section>}
  </section>
}

function PreviewActions({ title, items, danger = false }: { title: string; items: PermissionAction[]; danger?: boolean }) {
  return <div className={danger && items.length > 0 ? 'preview-risk' : ''}><strong>{title}</strong>
    {items.length === 0 ? <span>无</span> : <ul>{items.map((item) => <li key={item.code}>{item.name}（{item.code}）</li>)}</ul>}
  </div>
}

function riskText(risk: PermissionAction['risk'] | undefined): string {
  if (risk === 'high') return '高风险'
  if (risk === 'medium') return '中风险'
  if (risk === 'low') return '低风险'
  return '风险待确认'
}
function isProtectedRole(role: Role): boolean {
  return role.builtIn || role.code === 'platform_admin' || role.code === 'tenant_admin'
}
const dateTimeFormatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateTimeFormatter.format(date)
}