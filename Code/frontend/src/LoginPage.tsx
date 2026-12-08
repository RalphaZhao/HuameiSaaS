import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { tenantAuth, accessError } from './access'
import { auth, authError, type Account } from './auth'

export type LoginEntry = 'platform' | 'tenant'

export function LoginPage({ notice, onLogin, entry = 'platform' }: {
  notice: string
  onLogin: (account: Account) => void
  entry?: LoginEntry
}) {
  const [tenantCode, setTenantCode] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const submittedUsername = username.trim()
    const submittedTenantCode = tenantCode.trim()
    if (!/^[a-z0-9][a-z0-9._-]{2,63}$/i.test(submittedUsername)) {
      setError('请输入 3 至 64 位有效账号。')
      return
    }
    if (entry === 'tenant' && !/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(submittedTenantCode)) {
      setError('请输入有效的租户编码。')
      return
    }
    setBusy(true)
    setError('')
    try {
      const { account } = entry === 'platform'
        ? await auth.login(submittedUsername, password)
        : await tenantAuth.login({ tenantCode: submittedTenantCode, username: submittedUsername, password })
      onLogin(account)
    } catch (failure) {
      setError(entry === 'platform' ? authError(failure) : accessError(failure))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth-screen">
      <section className="panel auth-panel" aria-labelledby="login-title">
        <p className="eyebrow">{entry === 'platform' ? '平台管理入口' : '租户工作入口'}</p>
        <h1 id="login-title">{entry === 'platform' ? '平台登录' : '租户登录'}</h1>
        <p className="form-hint">
          {entry === 'platform' ? '平台账号不能登录租户后台。' : '请输入租户编码、成员账号和密码。'}
        </p>
        {notice && <p role="status">{notice}</p>}
        <form className="auth-form" onSubmit={submit}>
          {entry === 'tenant' && (
            <label>租户编码
              <input autoComplete="organization" required value={tenantCode} disabled={busy}
                onChange={(event) => setTenantCode(event.target.value)} />
            </label>
          )}
          <label>账号
            <input autoComplete="username" required value={username} disabled={busy}
              onChange={(event) => setUsername(event.target.value)} />
          </label>
          <label>密码
            <input type="password" autoComplete="current-password" required value={password} disabled={busy}
              onChange={(event) => setPassword(event.target.value)} />
          </label>
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button type="submit" className="primary-button" disabled={busy}>
            {busy ? '正在登录' : '登录'}
          </button>
        </form>
        <nav className="auth-switch" aria-label="切换登录入口">
          {entry === 'platform'
            ? <Link to="/login/tenant">租户成员？前往租户登录</Link>
            : <Link to="/login/platform">平台管理员？前往平台登录</Link>}
          <span className="auth-switch-separator">·</span>
          {entry === 'platform'
            ? <Link to="/forgot-password/platform">忘记密码</Link>
            : <Link to="/forgot-password/tenant">忘记密码</Link>}
        </nav>
      </section>
    </main>
  )
}