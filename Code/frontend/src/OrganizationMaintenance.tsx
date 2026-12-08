import { useEffect, useState, type FormEvent } from 'react'
import {
  entityApi,
  entityStatusLabels,
  uniqueOrganizations,
  uniqueStores,
  type EntityFilters,
  type EntityInput,
  type EntityRecord,
  type EntityScope,
  type EntityStatus,
  type OrganizationKind,
} from './organizations'
import { ApiError } from './auth'
import { handleTenantError, isVersionConflict, tenantError } from './tenants'
import { clearScopeNameCache, type VisibleScope } from './workspace'

interface OrganizationPermissions {
  canRead: boolean
  canManage: boolean
}

interface FormState {
  code: string
  name: string
  organizationId: string
  address: string
  confirmedBy: string
  storeId: string
  scope: 'organization' | 'store'
}

interface Editor {
  mode: 'create' | 'edit'
  item?: EntityRecord
}

const pageSize = 20
const titles: Record<OrganizationKind, string> = {
  organizations: '机构',
  stores: '门店',
  departments: '部门',
}

const emptyForm: FormState = {
  code: '',
  name: '',
  organizationId: '',
  address: '',
  confirmedBy: '',
  storeId: '',
  scope: 'organization',
}

export function OrganizationMaintenance({ kind, scope, permissions, visibleScopes, onExpired, embedded = false, canCreate = true }: {
  kind: OrganizationKind
  scope: EntityScope
  permissions: OrganizationPermissions
  visibleScopes: VisibleScope[]
  onExpired: () => void
  embedded?: boolean
  canCreate?: boolean
}) {
  const title = titles[kind]
  const createAllowed = permissions.canManage && canCreate
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<EntityStatus | ''>('')
  const [filters, setFilters] = useState<EntityFilters>({ q: '', status: '', page: 1, pageSize })
  const [result, setResult] = useState({ items: [] as EntityRecord[], total: 0, page: 1, pageSize })
  const [pending, setPending] = useState(permissions.canRead)
  const [error, setError] = useState('')
  const [conflict, setConflict] = useState(false)
  const [revision, setRevision] = useState(0)
  const [editor, setEditor] = useState<Editor>()
  const [form, setForm] = useState<FormState>(emptyForm)
  const [formBusy, setFormBusy] = useState(false)
  const [formError, setFormError] = useState('')
  const [statusTarget, setStatusTarget] = useState<EntityRecord>()
  const [reason, setReason] = useState('')
  const [statusBusy, setStatusBusy] = useState(false)
  const [statusError, setStatusError] = useState('')
  const organizations = uniqueOrganizations(visibleScopes)
  const availableStores = uniqueStores(visibleScopes, form.organizationId)

  useEffect(() => {
    if (!permissions.canRead) {
      setPending(false)
      return
    }
    const controller = new AbortController()
    setPending(true)
    setError('')
    setConflict(false)
    entityApi.list(scope, kind, filters, controller.signal).then((data) => {
      setResult(data)
      setEditor((current) => current?.mode === 'edit'
        ? { ...current, item: data.items.find((item) => item.id === current.item?.id) ?? current.item }
        : current)
      setStatusTarget((current) => current ? data.items.find((item) => item.id === current.id) ?? current : current)
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && (failure.status === 403 || failure.status === 404)) {
        setResult({ items: [], total: 0, page: 1, pageSize })
        setEditor(undefined)
        setStatusTarget(undefined)
        setError(tenantError(failure))
      } else handleTenantError(failure, onExpired, setError)
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [filters, kind, onExpired, permissions.canRead, revision, scope])

  useEffect(() => {
    if (editor?.mode === 'edit' && editor.item) setForm(editorForm(editor.item))
  }, [editor?.item?.version])

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFilters({ q: query.trim(), status, page: 1, pageSize })
  }

  function reset() {
    setQuery('')
    setStatus('')
    setFilters({ q: '', status: '', page: 1, pageSize })
  }

  function openCreate() {
    setEditor({ mode: 'create' })
    setForm({ ...emptyForm, organizationId: organizations[0]?.id ?? '' })
    setFormError('')
  }

  function editorForm(item: EntityRecord): FormState {
    return {
      code: item.code,
      name: item.name,
      organizationId: 'organizationId' in item ? item.organizationId : organizations[0]?.id ?? '',
      address: 'address' in item ? item.address : '',
      confirmedBy: 'confirmedBy' in item ? item.confirmedBy : '',
      storeId: 'storeId' in item && item.storeId ? item.storeId : '',
      scope: 'scope' in item ? item.scope : 'organization',
    }
  }

  function openEdit(item: EntityRecord) {
    setEditor({ mode: 'edit', item })
    setForm(editorForm(item))
    setFormError('')
  }

  function input(): EntityInput {
    if (kind === 'organizations') return { code: form.code.trim(), name: form.name.trim() }
    if (kind === 'stores') {
      return {
        code: form.code.trim(),
        name: form.name.trim(),
        organizationId: form.organizationId,
        address: form.address.trim(),
        confirmedBy: form.confirmedBy.trim(),
      }
    }
    return {
      code: form.code.trim(),
      name: form.name.trim(),
      organizationId: form.organizationId,
      storeId: form.scope === 'store' ? form.storeId || null : null,
      scope: form.scope,
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editor || formBusy) return
    if (kind !== 'organizations' && !form.organizationId) {
      setFormError('请选择所属机构。')
      return
    }
    if (kind === 'departments' && form.scope === 'store' && !form.storeId) {
      setFormError('门店归属部门必须选择门店。')
      return
    }
    setFormBusy(true)
    setFormError('')
    setConflict(false)
    try {
      if (editor.mode === 'create') await entityApi.create(scope, kind, input())
      else await entityApi.update(scope, kind, editor.item!.id, input(), editor.item!.version)
      clearScopeNameCache()
      setEditor(undefined)
      setRevision((value) => value + 1)
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setFormError)
    } finally {
      setFormBusy(false)
    }
  }

  async function changeStatus(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!statusTarget || statusBusy) return
    const submittedReason = reason.trim()
    if (!submittedReason || Array.from(submittedReason).length > 500) {
      setStatusError('请输入 1 至 500 字的变更原因。')
      return
    }
    const targetStatus: EntityStatus = statusTarget.status === 'active' ? 'disabled' : 'active'
    setStatusBusy(true)
    setStatusError('')
    setConflict(false)
    try {
      await entityApi.changeStatus(scope, kind, statusTarget.id, statusTarget.version, targetStatus, submittedReason)
      clearScopeNameCache()
      setStatusTarget(undefined)
      setReason('')
      setRevision((value) => value + 1)
    } catch (failure) {
      setConflict(isVersionConflict(failure))
      handleTenantError(failure, onExpired, setStatusError)
    } finally {
      setStatusBusy(false)
    }
  }

  if (!permissions.canRead) {
    return (
      <section className={`detail-section entity-maintenance ${embedded ? '' : 'panel entity-page'}`}
        aria-labelledby={`${kind}-permission-heading`}>
        <h3 id={`${kind}-permission-heading`}>{title}</h3>
        <p className="permission-note" role="status">当前账号无权限查看{title}。</p>
      </section>
    )
  }

  const pages = Math.max(1, Math.ceil(result.total / result.pageSize))
  const organizationNames = new Map(visibleScopes.flatMap((item) => item.organizationId ? [[item.organizationId, item.organizationName] as const] : []))
  const storeNames = new Map(visibleScopes.flatMap((item) => item.storeId ? [[item.storeId, item.storeName ?? item.storeId] as const] : []))

  return (
    <section className={`entity-maintenance ${embedded ? 'detail-section' : 'panel entity-page'}`} aria-labelledby={`${kind}-heading`}>
      <div className="panel-heading">
        <div><p className="eyebrow">范围化维护</p><h3 id={`${kind}-heading`}>{title}</h3></div>
        {createAllowed && (
          <button type="button" className="primary-button" disabled={organizations.length === 0 && kind !== 'organizations'}
            onClick={openCreate}>新增{title}</button>
        )}
      </div>
      <p className="form-hint">当前授权范围：{visibleScopes.length} 个。列表和写入均受机构范围约束。</p>
      {kind === 'organizations' && permissions.canManage && !canCreate && (
        <p className="permission-note" role="status">当前为门店或部门范围，只能查看机构，不能新增机构。</p>
      )}

      <form className="tenant-filters member-filters" onSubmit={search}>
        <label>搜索<input value={query} placeholder={`${title}编码或名称`} onChange={(event) => setQuery(event.target.value)} /></label>
        <label>状态<select value={status} onChange={(event) => setStatus(event.target.value as EntityStatus | '')}>
          <option value="">全部状态</option><option value="active">正常</option><option value="disabled">停用</option>
        </select></label>

        <div className="filter-actions">
          <button className="primary-button" disabled={pending}>查询</button>
          <button type="button" className="quiet-button" disabled={pending} onClick={reset}>重置</button>
        </div>
      </form>

      {pending && <p role="status">正在加载{title}列表</p>}
      {error && <div className="state-message error-state" role="alert"><p>{error}</p>
        <button type="button" className="quiet-button" onClick={() => setRevision((value) => value + 1)}>重试加载</button>
      </div>}
      {!pending && !error && result.items.length === 0 && <p className="empty-inline">暂无符合条件的{title}。</p>}
      {!pending && !error && result.items.length > 0 && (
        <div className="tenant-table-wrap"><table className="tenant-table">
          <thead><tr><th>{title}</th><th>编码</th><th>范围</th><th>状态</th><th>生效状态</th><th>版本</th>{permissions.canManage && <th>操作</th>}</tr></thead>
          <tbody>{result.items.map((item) => (
            <tr key={item.id}>
              <td><strong>{item.name}</strong>{'address' in item && <div className="cell-subtitle">{item.address}</div>}</td>
              <td>{item.code}</td>
              <td>{entityScopeText(item, organizationNames, storeNames)}</td>
              <td>{entityStatusLabels[item.status]}</td>
              <td>{entityStatusLabels[item.effectiveStatus]}</td>
              <td>{item.version}</td>
              {permissions.canManage && <td className="table-actions">
                <button type="button" className="quiet-button" onClick={() => openEdit(item)}>编辑</button>
                <button type="button" className="quiet-button" onClick={() => {
                  setStatusTarget(item)
                  setReason('')
                  setStatusError('')
                }}>{item.status === 'active' ? '停用' : '恢复'}</button>
              </td>}
            </tr>
          ))}</tbody>
        </table></div>
      )}
      {result.total > 0 && <div className="pagination"><span>共 {result.total} 条</span><div>
        <button type="button" className="quiet-button" disabled={pending || result.page <= 1}
          onClick={() => setFilters((current) => ({ ...current, page: current.page - 1 }))}>上一页</button>
        <span>第 {result.page} / {pages} 页</span>
        <button type="button" className="quiet-button" disabled={pending || result.page >= pages}
          onClick={() => setFilters((current) => ({ ...current, page: current.page + 1 }))}>下一页</button>
      </div></div>}

      {editor && (
        <section className="detail-section entity-editor" aria-labelledby="entity-editor-heading">
          <h3 id="entity-editor-heading">{editor.mode === 'create' ? '新增' : '编辑'}{title}</h3>
          <form className="auth-form" onSubmit={save}>
            <div className="tenant-fields">
              <label>编码<input required value={form.code} disabled={formBusy}
                onChange={(event) => setForm({ ...form, code: event.target.value })} /></label>
              <label>名称<input required value={form.name} disabled={formBusy}
                onChange={(event) => setForm({ ...form, name: event.target.value })} /></label>
              {kind !== 'organizations' && <label>所属机构<select required value={form.organizationId} disabled={formBusy}
                onChange={(event) => setForm({ ...form, organizationId: event.target.value, storeId: '' })}>
                <option value="">请选择机构</option>{organizations.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></label>}
              {kind === 'stores' && <>
                <label>门店地址<input required value={form.address} disabled={formBusy}
                  onChange={(event) => setForm({ ...form, address: event.target.value })} /></label>
                <label>资料确认人<input required value={form.confirmedBy} disabled={formBusy}
                  onChange={(event) => setForm({ ...form, confirmedBy: event.target.value })} /></label>
              </>}
              {kind === 'departments' && <>
                <label>部门归属<select value={form.scope} disabled={formBusy}
                  onChange={(event) => setForm({ ...form, scope: event.target.value === 'store' ? 'store' : 'organization', storeId: '' })}>
                  <option value="organization">机构共用</option><option value="store">归属门店</option>
                </select></label>
                {form.scope === 'store' && <label>所属门店<select required value={form.storeId} disabled={formBusy}
                  onChange={(event) => setForm({ ...form, storeId: event.target.value })}>
                  <option value="">请选择门店</option>{availableStores.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                </select></label>}
              </>}
            </div>
            {formError && <p className="auth-error" role="alert">{formError}</p>}
            <div className="form-actions">
              {conflict && <button type="button" className="quiet-button" disabled={formBusy}
                onClick={() => setRevision((value) => value + 1)}>刷新列表</button>}
              <button className="primary-button" disabled={formBusy}>{formBusy ? '正在保存' : '保存'}</button>
              <button type="button" className="quiet-button" disabled={formBusy} onClick={() => setEditor(undefined)}>取消</button>
            </div>
          </form>
        </section>
      )}

      {statusTarget && <section className="detail-section status-form" aria-labelledby="entity-status-heading">
        <h3 id="entity-status-heading">{statusTarget.status === 'active' ? '停用' : '恢复'}{title}</h3>
        <form className="auth-form" onSubmit={changeStatus}>
          <label>变更原因<textarea required maxLength={500} value={reason} disabled={statusBusy}
            onChange={(event) => setReason(event.target.value)} /></label>
          {statusError && <p className="auth-error" role="alert">{statusError}</p>}
          <div className="form-actions">
            {conflict && <button type="button" className="quiet-button" disabled={statusBusy}
              onClick={() => setRevision((value) => value + 1)}>刷新列表</button>}
            <button className="primary-button" disabled={statusBusy}>{statusBusy ? '正在提交' : '确认变更'}</button>
            <button type="button" className="quiet-button" disabled={statusBusy}
              onClick={() => setStatusTarget(undefined)}>取消</button>
          </div>
        </form>
      </section>}
    </section>
  )
}

function entityScopeText(item: EntityRecord, organizations: Map<string, string>, stores: Map<string, string>): string {
  if (!('organizationId' in item)) return '当前租户'
  const organization = organizations.get(item.organizationId) ?? '机构范围（名称不可用）'
  if (!('storeId' in item)) return organization
  return organization + ' / ' + (item.storeId ? stores.get(item.storeId) ?? '门店范围（名称不可用）' : '机构共用')
}