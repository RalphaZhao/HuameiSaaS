import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { accessError, passwordPolicyMessage, passwordValid } from './access'
import { recoveryApi, type GovernanceAudience } from './security'
import { tenantError } from './tenants'

function consumeResetToken(): string {
  const raw = window.location.hash.replace(/^#/, '')
  if (!raw) return ''
  const params = new URLSearchParams(raw)
  const token = params.get('token') ?? (raw.includes('=') ? '' : raw)
  window.history.replaceState({}, document.title, window.location.pathname + window.location.search)
  return token
}

export function PasswordResetPage({ audience }: { audience: GovernanceAudience }) {
  const [token] = useState(consumeResetToken)
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [pending, setPending] = useState(false)
  const [success, setSuccess] = useState(false)
  const [error, setError] = useState(token ? '' : '密码重置链接缺少凭证。')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending || !token) return
    if (!passwordValid(password)) {
      setError(passwordPolicyMessage)
      return
    }
    if (password !== confirmation) {
      setError('两次输入的密码不一致。')
      return
    }
    setPending(true)
    setError('')
    try {
      await recoveryApi.reset(audience, token, password)
      setPassword('')
      setConfirmation('')
      setSuccess(true)
    } catch (failure) {
      setError(audience === 'tenant' ? tenantError(failure) : accessError(failure))
    } finally {
      setPending(false)
    }
  }

  return <main className="auth-screen"><section className="panel auth-panel" aria-labelledby="reset-title">
    <p className="eyebrow">{audience === 'tenant' ? '租户密码重置' : '平台密码重置'}</p>
    <h1 id="reset-title">设置新密码</h1>
    {success ? <div className="state-message" role="status"><p>密码已重置，请重新登录。</p>
      <Link className="primary-button inline-block" to={`/login/${audience}`}>返回登录</Link></div> : <>
      <p className="form-hint">{passwordPolicyMessage}。</p>
      <form className="auth-form" onSubmit={submit}>
        <label>新密码<input type="password" autoComplete="new-password" required value={password} disabled={pending}
          onChange={(event) => setPassword(event.target.value)} /></label>
        <label>确认新密码<input type="password" autoComplete="new-password" required value={confirmation} disabled={pending}
          onChange={(event) => setConfirmation(event.target.value)} /></label>
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="primary-button" disabled={pending || !token}>{pending ? '正在重置' : '重置密码'}</button>
      </form></>}
  </section></main>
}