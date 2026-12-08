import { useEffect, useState, type FormEvent } from 'react'
import { accessError } from './access'
import { ApiError } from './auth'
import {
  policyFieldLabels,
  reviewModeLabels,
  securityPolicyApi,
  validateSecurityPolicy,
  type AdminReviewMode,
  type GovernanceAudience,
  type SecurityPolicy,
  type SecurityPolicyInput,
  type SecurityPolicyPermissions,
} from './security'
import { tenantError } from './tenants'

type PolicyForm = Omit<SecurityPolicyInput, 'version'>

export function SecurityPolicyPage({ audience, onExpired, fallbackCanRead = true, fallbackCanEdit = false }: {
  audience: GovernanceAudience
  onExpired: () => void
  fallbackCanRead?: boolean
  fallbackCanEdit?: boolean
}) {
  const [form, setForm] = useState<PolicyForm>()
  const [version, setVersion] = useState(0)
  const [permissions, setPermissions] = useState<SecurityPolicyPermissions>({ canRead: false, canEdit: false })
  const [pending, setPending] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [conflict, setConflict] = useState(false)
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setPending(true)
    setError('')
    securityPolicyApi.get(audience, controller.signal).then((data) => {
      setForm(toForm(data.policy))
      setVersion(data.policy.version)
      setPermissions(data.permissionEnvelope
        ? data.permissions
        : { canRead: fallbackCanRead, canEdit: fallbackCanEdit })
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(audience === 'tenant' ? tenantError(failure) : accessError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [audience, fallbackCanEdit, fallbackCanRead, onExpired, revision])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!form || busy) return
    const validation = validateSecurityPolicy({ ...form, version })
    if (validation) {
      setError(validation)
      return
    }
    setBusy(true)
    setError('')
    setNotice('')
    setConflict(false)
    try {
      const data = await securityPolicyApi.update(audience, { ...form, version })
      setForm(toForm(data.policy))
      setVersion(data.policy.version)
      if (data.permissionEnvelope) setPermissions(data.permissions)
      setNotice('安全策略已保存。高风险变更如触发复核，已完成身份验证。')
    } catch (failure) {
      setConflict(failure instanceof ApiError && (
        failure.code === 'VERSION_CONFLICT'
        || failure.code === 'SECURITY_POLICY_CONFLICT'
        || failure.code === 'POLICY_VERSION_CONFLICT'
        || failure.code === 'SECURITY_POLICY_VERSION_CONFLICT'
        || failure.status === 409
      ))
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(audience === 'tenant' ? tenantError(failure) : accessError(failure))
    } finally {
      setBusy(false)
    }
  }

  if (pending) return <section className="panel security-page"><p role="status">正在加载安全策略</p></section>
  if (!form) return <section className="panel security-page"><p className="auth-error" role="alert">{error || '无权查看安全策略。'}</p>
    <button className="quiet-button" onClick={() => setRevision((value) => value + 1)}>重试</button></section>

  return <section className="panel security-page" aria-labelledby="security-policy-heading">
    <div className="panel-heading"><div><p className="eyebrow">登录与安全</p><h2 id="security-policy-heading">安全策略</h2></div>
      <span>版本 {version}</span></div>
    {!permissions.canRead && <p className="permission-note" role="alert">当前账号无权限查看安全策略。</p>}
    {permissions.canRead && <form className="auth-form" onSubmit={save}>
      <p className="form-hint">保存高风险配置时，系统会根据管理员复核模式自动发起身份复核；本页不会保存密码或复核证明。</p>
      <div className="tenant-fields">
        <NumberField value={form.idleTimeoutMinutes} label={policyFieldLabels.idleTimeoutMinutes} min={5} max={1440} disabled={!permissions.canEdit || busy}
          onChange={(value) => setForm({ ...form, idleTimeoutMinutes: value })} />
        <NumberField value={form.absoluteTimeoutMinutes} label={policyFieldLabels.absoluteTimeoutMinutes} min={5} max={10080} disabled={!permissions.canEdit || busy}
          onChange={(value) => setForm({ ...form, absoluteTimeoutMinutes: value })} />
        <NumberField value={form.abnormalThreshold} label={policyFieldLabels.abnormalThreshold} min={3} max={20} disabled={!permissions.canEdit || busy}
          onChange={(value) => setForm({ ...form, abnormalThreshold: value })} />
        <NumberField value={form.abnormalWindowMinutes} label={policyFieldLabels.abnormalWindowMinutes} min={1} max={1440} disabled={!permissions.canEdit || busy}
          onChange={(value) => setForm({ ...form, abnormalWindowMinutes: value })} />
        <NumberField value={form.lockoutMinutes} label={policyFieldLabels.lockoutMinutes} min={1} max={1440} disabled={!permissions.canEdit || busy}
          onChange={(value) => setForm({ ...form, lockoutMinutes: value })} />
        <label>管理员复核模式<select value={form.adminReviewMode} disabled={!permissions.canEdit || busy}
          onChange={(event) => setForm({ ...form, adminReviewMode: event.target.value as AdminReviewMode })}>
          {Object.entries(reviewModeLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <NumberField value={form.reauthTtlSeconds} label={policyFieldLabels.reauthTtlSeconds} min={60} max={900} disabled={!permissions.canEdit || busy}
          onChange={(value) => setForm({ ...form, reauthTtlSeconds: value })} />
        <NumberField value={form.recoveryTtlSeconds} label={policyFieldLabels.recoveryTtlSeconds} min={60} max={3600} disabled={!permissions.canEdit || busy}
          onChange={(value) => setForm({ ...form, recoveryTtlSeconds: value })} />
        <NumberField value={form.reauthMaxAttempts} label={policyFieldLabels.reauthMaxAttempts} min={1} max={10} disabled={!permissions.canEdit || busy}
          onChange={(value) => setForm({ ...form, reauthMaxAttempts: value })} />
        <label className="checkbox-field"><input type="checkbox" checked={form.recoveryEnabled} disabled={!permissions.canEdit || busy}
          onChange={(event) => setForm({ ...form, recoveryEnabled: event.target.checked })} />{policyFieldLabels.recoveryEnabled}</label>
      </div>
      {error && <p className="auth-error" role="alert">{error}</p>}
      {notice && <p className="success-message" role="status">{notice}</p>}
      {conflict && <button type="button" className="quiet-button" onClick={() => setRevision((value) => value + 1)}>刷新最新策略</button>}
      {permissions.canEdit && <button className="primary-button" disabled={busy}>{busy ? '正在保存' : '保存安全策略'}</button>}
      {!permissions.canEdit && <p className="permission-note">当前账号只能查看安全策略。</p>}
    </form>}
  </section>
}

function NumberField({ value, label, min, max, disabled, onChange }: {
  value: number
  label: string
  min: number
  max: number
  disabled: boolean
  onChange: (value: number) => void
}) {
  return <label>{label}<input type="number" min={min} max={max} required value={value} disabled={disabled}
    onChange={(event) => onChange(Number(event.target.value))} /></label>
}

function toForm(policy: SecurityPolicy): PolicyForm {
  return {
    idleTimeoutMinutes: policy.idleTimeoutMinutes,
    absoluteTimeoutMinutes: policy.absoluteTimeoutMinutes,
    abnormalThreshold: policy.abnormalThreshold,
    abnormalWindowMinutes: policy.abnormalWindowMinutes,
    lockoutMinutes: policy.lockoutMinutes,
    adminReviewMode: policy.adminReviewMode,
    reauthMethod: policy.reauthMethod,
    reauthTtlSeconds: policy.reauthTtlSeconds,
    recoveryTtlSeconds: policy.recoveryTtlSeconds,
    reauthMaxAttempts: policy.reauthMaxAttempts,
    recoveryEnabled: policy.recoveryEnabled,
  }
}
