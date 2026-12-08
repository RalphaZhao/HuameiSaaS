import { useState, type FormEvent } from 'react'
import { auth, authError, type Account } from './auth'

export function LoginPage({ notice, onLogin }: { notice: string; onLogin: (account: Account) => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const submittedUsername = username.trim()
    if (!/^[a-z0-9][a-z0-9._-]{2,63}$/i.test(submittedUsername)) {
      setError('请输入 3 至 64 位平台账号。')
      return
    }
    setBusy(true)
    setError('')
    try {
      const { account } = await auth.login(submittedUsername, password)
      onLogin(account)
    } catch (failure) {
      setError(authError(failure))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth-screen">
      <section className="panel auth-panel">
        <h1>平台登录</h1>
        {notice && <p role="status">{notice}</p>}
        <form className="auth-form" onSubmit={submit}>
          <label>账号<input autoComplete="username" required value={username} disabled={busy}
            onChange={(event) => setUsername(event.target.value)} /></label>
          <label>密码<input type="password" autoComplete="current-password" required value={password} disabled={busy}
            onChange={(event) => setPassword(event.target.value)} /></label>
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button type="submit" className="primary-button" disabled={busy}>{busy ? '正在登录' : '登录'}</button>
        </form>
      </section>
    </main>
  )
}
