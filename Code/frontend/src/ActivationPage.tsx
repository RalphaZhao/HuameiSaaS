import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  accessError,
  passwordCategoryCount,
  passwordCharacterClasses,
  passwordPolicyMessage,
  passwordRequirements,
  passwordValid,
  tenantAuth,
  type InvitationVerification,
} from './access'

type ActivationState = 'verifying' | 'ready' | 'activating' | 'success' | 'error'

function clearFragmentToken(): string {
  const raw = window.location.hash.replace(/^#/, '')
  if (!raw) return ''
  const params = new URLSearchParams(raw)
  const token = params.get('token') ?? (raw.includes('=') ? '' : raw)
  window.history.replaceState({}, document.title, window.location.pathname + window.location.search)
  return token
}

export function ActivationPage() {
  const [token] = useState(clearFragmentToken)
  const [state, setState] = useState<ActivationState>(token ? 'verifying' : 'error')
  const [invitation, setInvitation] = useState<InvitationVerification>()
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState(token ? '' : '激活链接缺少邀请凭证，请重新打开邀请链接。')

  useEffect(() => {
    if (!token) return
    const controller = new AbortController()
    tenantAuth.verifyInvitation(token, controller.signal).then((data) => {
      setInvitation(data)
      setState('ready')
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      setError(accessError(failure))
      setState('error')
    })
    return () => controller.abort()
  }, [token])

  async function activate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (state === 'activating') return
    if (!passwordValid(password)) {
      setError('密码不符合安全要求，请完成全部密码规则。')
      return
    }
    if (password !== confirmation) {
      setError('两次输入的密码不一致。')
      return
    }
    setError('')
    setState('activating')
    try {
      await tenantAuth.activate(token, password)
      setPassword('')
      setConfirmation('')
      setState('success')
    } catch (failure) {
      setError(accessError(failure))
      setState('ready')
    }
  }

  return (
    <main className="auth-screen activation-screen">
      <section className="panel auth-panel activation-panel" aria-labelledby="activation-title">
        <p className="eyebrow">受邀成员激活</p>
        <h1 id="activation-title">设置租户账号密码</h1>

        {state === 'verifying' && <p role="status">正在验证邀请链接</p>}
        {state === 'error' && (
          <div className="state-message error-state" role="alert">
            <p>{error}</p>
            <Link className="quiet-button inline-block" to="/login/tenant">返回租户登录</Link>
          </div>
        )}

        {invitation && state !== 'error' && state !== 'success' && (
          <div className="activation-invitation">
            <p><strong>{invitation.tenant.name}</strong> 邀请 <strong>{invitation.displayName}</strong> 激活账号。</p>
            <dl className="activation-meta">
              <div><dt>租户编码</dt><dd>{invitation.tenant.code}</dd></div>
              <div><dt>登录账号</dt><dd>{invitation.username}</dd></div>
              <div><dt>邀请有效至</dt><dd>{formatDateTime(invitation.expiresAt)}</dd></div>
            </dl>
          </div>
        )}

        {state === 'success' ? (
          <div className="state-message" role="status">
            <p>账号激活成功，现在可以使用租户入口登录。</p>
            <Link className="primary-button inline-block" to="/login/tenant">前往租户登录</Link>
          </div>
        ) : invitation && state !== 'error' && (
          <form className="auth-form" onSubmit={activate}>
            <label>新密码
              <input type="password" autoComplete="new-password" required value={password}
                disabled={state === 'activating'} onChange={(event) => setPassword(event.target.value)} />
            </label>
            <label>确认密码
              <input type="password" autoComplete="new-password" required value={confirmation}
                disabled={state === 'activating'} onChange={(event) => setConfirmation(event.target.value)} />
            </label>
            <p className="form-hint">{passwordPolicyMessage}。</p>
            <ul className="password-rules" aria-label="密码规则">
              {passwordRequirements.map((rule) => (
                <li key={rule.id} className={rule.test(password) ? 'met' : ''}>
                  <span aria-hidden="true">{rule.test(password) ? '✓' : '○'}</span>{rule.label}
                </li>
              ))}
            </ul>
            <div className="password-classes" aria-label="密码字符类别">
              <p>已满足 {passwordCategoryCount(password)} / 4 类，任选三类即可。</p>
              <ul>{passwordCharacterClasses.map((characterClass) => (
                <li key={characterClass.id} className={characterClass.test(password) ? 'met' : ''}>
                  {characterClass.test(password) ? '✓' : '○'} {characterClass.label}
                </li>
              ))}</ul>
            </div>
            {error && <p className="auth-error" role="alert">{error}</p>}
            <button type="submit" className="primary-button" disabled={state === 'activating'}>
              {state === 'activating' ? '正在激活' : '激活账号'}
            </button>
          </form>
        )}
      </section>
    </main>
  )
}

const dateTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateTime.format(date)
}