import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { accessError } from './access'
import { recoveryApi, type GovernanceAudience } from './security'

export function PasswordRecoveryPage({ audience }: { audience: GovernanceAudience }) {
  const [tenantCode, setTenantCode] = useState('')
  const [username, setUsername] = useState('')
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [disabled, setDisabled] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    if (audience === 'tenant' && !tenantCode.trim()) {
      setDisabled(false)
      return () => controller.abort()
    }
    const timer = window.setTimeout(() => {
      recoveryApi.capabilities(audience, tenantCode.trim(), controller.signal).then((capability) => {
        setDisabled(!capability.enabled)
      }).catch(() => {
        // 能力接口不可用时仍提交统一请求，避免因探测接口差异泄露账号状态。
      })
    }, audience === 'tenant' ? 250 : 0)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [audience, tenantCode])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    setPending(true)
    setError('')
    setMessage('')
    try {
      const capability = await recoveryApi.capabilities(audience, tenantCode.trim())
      if (!capability.enabled) {
        setDisabled(true)
        return
      }
      await recoveryApi.request(audience, tenantCode.trim(), username.trim())
      setMessage('如果账号信息匹配，系统将按当前安全策略发送密码找回说明。')
    } catch (failure: unknown) {
      const mapped = accessError(failure)
      if (mapped.includes('未开启')) setDisabled(true)
      else if (mapped.includes('暂时不可用') || mapped.includes('过于频繁')) setError(mapped)
      else setMessage('如果账号信息匹配，系统将按当前安全策略发送密码找回说明。')
    } finally {
      setPending(false)
    }
  }

  return <main className="auth-screen"><section className="panel auth-panel" aria-labelledby="recovery-title">
    <p className="eyebrow">{audience === 'tenant' ? '租户账号找回' : '平台账号找回'}</p>
    <h1 id="recovery-title">找回密码</h1>
    <p className="form-hint">为保护账号安全，无论账号是否存在均显示相同提示。</p>
    <form className="auth-form" onSubmit={submit}>
      {audience === 'tenant' && <label>租户编码<input required value={tenantCode} disabled={pending}
        onChange={(event) => setTenantCode(event.target.value)} /></label>}
      <label>账号<input required autoComplete="username" value={username} disabled={pending}
        onChange={(event) => setUsername(event.target.value)} /></label>
      {disabled && <p className="permission-note" role="status">当前入口未开启密码找回，请联系平台管理员。</p>}
      {error && <p className="auth-error" role="alert">{error}</p>}
      {message && <p className="success-message" role="status">{message}</p>}
      <button className="primary-button" disabled={pending || disabled}>{pending ? '正在提交' : '提交找回请求'}</button>
    </form>
    <nav className="auth-switch"><Link to={`/login/${audience}`}>返回登录</Link></nav>
  </section></main>
}
