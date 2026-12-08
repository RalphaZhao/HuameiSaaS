import { useEffect, useState, type FormEvent } from 'react'
import { ApiError } from './auth'
import { grantApi, roleApi, type EffectivePermissionCheck, type GovernanceScope, type PermissionAction } from './governance'
import { memberApi, type TeamMember } from './members'
import { handleTenantError, tenantError } from './tenants'
import type { SelectableScope } from './workspace'

export function EffectivePermissionsPage({ scope, scopeOptions, onExpired }: {
  scope: GovernanceScope
  scopeOptions: SelectableScope[]
  onExpired: () => void
}) {
  const [members, setMembers] = useState<TeamMember[]>([])
  const [actions, setActions] = useState<PermissionAction[]>([])
  const [memberId, setMemberId] = useState('')
  const [actionCode, setActionCode] = useState('')
  const [scopeId, setScopeId] = useState('')
  const [at, setAt] = useState('')
  const [result, setResult] = useState<EffectivePermissionCheck>()
  const [pending, setPending] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    setPending(true)
    setError('')
    Promise.all([
      memberApi.list(scope, { q: '', status: '', page: 1, pageSize: 100 }, controller.signal),
      roleApi.actionsFor(scope, scope.kind === 'tenant' ? 'tenant' : 'platform', controller.signal),
    ]).then(([memberData, actionData]) => {
      setMembers(memberData.items)
      setActions(actionData.items)
      setMemberId((current) => current || memberData.items[0]?.id || '')
      setActionCode((current) => current || actionData.items[0]?.code || '')
      setScopeId((current) => current || scopeOptions[0]?.id || '')
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && (failure.status === 403 || failure.status === 404)) {
        setMembers([]); setActions([]); setError(tenantError(failure))
      } else handleTenantError(failure, onExpired, setError)
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [onExpired, scope, scopeOptions])

  async function check(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const selectedScope = scopeOptions.find((item) => item.id === scopeId)
    if (!memberId || !actionCode || !selectedScope) {
      setError('请选择成员、范围和动作。')
      return
    }
    setBusy(true)
    setError('')
    setResult(undefined)
    try {
      setResult(await grantApi.effectivePermission(scope, {
        memberId, actionCode, scopeType: selectedScope.scopeType,
        organizationId: selectedScope.organizationId, storeId: selectedScope.storeId,
        departmentId: selectedScope.departmentId, at: at ? new Date(at).toISOString() : undefined,
      }))
    } catch (failure) {
      handleTenantError(failure, onExpired, setError)
    } finally {
      setBusy(false)
    }
  }

  return <section className="panel governance-page" aria-labelledby="effective-heading">
    <p className="eyebrow">有效权限推导</p><h2 id="effective-heading">有效权限检查</h2>
    {pending && <p role="status">正在加载成员、动作与可选范围</p>}
    {!pending && <form className="auth-form effective-check" onSubmit={check}>
      <div className="tenant-fields">
        <label>成员<select required value={memberId} disabled={busy} onChange={(event) => setMemberId(event.target.value)}>
          <option value="">请选择成员</option>{members.map((member) => <option key={member.id} value={member.id}>{member.displayName}（@{member.username}）</option>)}
        </select></label>
        <label>动作<select required value={actionCode} disabled={busy} onChange={(event) => setActionCode(event.target.value)}>
          <option value="">请选择动作</option>{actions.map((action) => <option key={action.code} value={action.code}>{action.name}（{action.code}）</option>)}
        </select></label>
        <label>范围<select required value={scopeId} disabled={busy} onChange={(event) => setScopeId(event.target.value)}>
          <option value="">请选择机构、门店或部门</option>{scopeOptions.map((item) => <option key={item.id} value={item.id}>{scopeText(item)}</option>)}
        </select></label>
        <label>检查时间<input type="datetime-local" value={at} disabled={busy} onChange={(event) => setAt(event.target.value)} /></label>
      </div>
      {error && <p className="auth-error" role="alert">{error}</p>}
      <button className="primary-button" disabled={busy}>{busy ? '正在检查' : '检查有效权限'}</button>
    </form>}
    {result && <section className={`detail-section permission-result ${result.allowed ? 'allowed' : 'denied'}`} aria-labelledby="permission-result-heading">
      <h3 id="permission-result-heading">{result.allowed ? '允许' : '拒绝'}</h3>
      <p>认证纪元 authEpoch：{result.authEpoch}</p>
      <h4>允许原因</h4>{result.reasons.length === 0 ? <p>无允许原因。</p> : <ul>{result.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
      <h4>拒绝原因</h4>{result.deniedReasons.length === 0 ? <p>无拒绝原因。</p> : <ul>{result.deniedReasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
      <h4>角色版本</h4>{result.roleVersions.length === 0 ? <p>无参与判定的有效角色。</p> : <ul>{result.roleVersions.map((role) => <li key={role.roleId}>{role.roleName} · v{role.version}</li>)}</ul>}
      <h4>范围链</h4><p>{result.scopeChain.valid ? '范围链有效' : '范围链无效'}：{result.scopeChain.message}</p>
    </section>}
  </section>
}

function scopeText(scope: SelectableScope): string {
  return [scope.organizationName, scope.storeName, scope.departmentName].filter(Boolean).join(' / ')
}