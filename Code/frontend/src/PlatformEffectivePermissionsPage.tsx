import { useState, type FormEvent } from 'react'
import { ApiError } from './auth'
import { EffectivePermissionsPage } from './EffectivePermissionsPage'
import { tenantError } from './tenants'
import { loadPlatformScopeOptions, workspaceApi, type SelectableScope } from './workspace'

export function PlatformEffectivePermissionsPage({ onExpired }: { onExpired: () => void }) {
  const [tenantId, setTenantId] = useState('')
  const [loadedTenantId, setLoadedTenantId] = useState('')
  const [scopes, setScopes] = useState<SelectableScope[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function load(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const submitted = tenantId.trim()
    if (!submitted) {
      setError('请输入租户 ID。')
      return
    }
    setBusy(true)
    setError('')
    setLoadedTenantId('')
    try {
      await workspaceApi.platformTenant(submitted)
      setScopes(await loadPlatformScopeOptions(submitted))
      setLoadedTenantId(submitted)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(tenantError(failure))
    } finally {
      setBusy(false)
    }
  }

  return <section className="panel governance-page" aria-labelledby="platform-effective-heading">
    <p className="eyebrow">平台租户上下文</p><h2 id="platform-effective-heading">有效权限检查</h2>
    <form className="auth-form effective-check" onSubmit={load}>
      <label>租户 ID<input required value={tenantId} disabled={busy} onChange={(event) => setTenantId(event.target.value)} /></label>
      {error && <p className="auth-error" role="alert">{error}</p>}
      <button className="primary-button" disabled={busy}>{busy ? '正在加载租户' : '加载租户权限检查'}</button>
    </form>
    {loadedTenantId && <EffectivePermissionsPage scope={{ kind: 'platform', tenantId: loadedTenantId }}
      scopeOptions={scopes} onExpired={onExpired} />}
  </section>
}