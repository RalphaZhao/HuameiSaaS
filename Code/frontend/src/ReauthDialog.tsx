import { useEffect, useRef, useState, type FormEvent } from 'react'
import { accessError } from './access'
import { ApiError, subscribeReauth, type ReauthPrompt } from './auth'
import { reauthApi, type ReauthChallenge } from './security'
import { tenantError } from './tenants'

export function ReauthDialog() {
  const [prompt, setPrompt] = useState<ReauthPrompt>()
  const [challenge, setChallenge] = useState<ReauthChallenge>()
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const resolver = useRef<{ resolve: (proof: string) => void; reject: (error: Error) => void } | undefined>(undefined)

  useEffect(() => subscribeReauth((next) => new Promise<string>((resolve, reject) => {
    resolver.current = { resolve, reject }
    setPrompt(next)
    setChallenge(undefined)
    setPassword('')
    setError('')
    createChallenge(next)
  })), [])

  async function createChallenge(next: ReauthPrompt) {
    setPending(true)
    setError('')
    try {
      setChallenge(await reauthApi.createChallenge(next.domain, next.request ?? {
        action: next.message || '高风险操作身份复核',
        resourceType: 'resource',
        resourceId: 'current',
      }))
    } catch (failure) {
      setError(next.domain === 'tenant' ? tenantError(failure) : accessError(failure))
    } finally {
      setPending(false)
    }
  }

  async function verify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!prompt || !challenge || pending) return
    setPending(true)
    setError('')
    try {
      const result = await reauthApi.verify(prompt.domain, challenge.challengeId, password)
      const active = resolver.current
      setPassword('')
      setChallenge(undefined)
      setPrompt(undefined)
      resolver.current = undefined
      active?.resolve(result.proof)
    } catch (failure) {
      setPassword('')
      setError(prompt.domain === 'tenant' ? tenantError(failure) : accessError(failure))
      if (failure instanceof ApiError && [
        'REAUTH_CHALLENGE_EXPIRED', 'REAUTH_CHALLENGE_USED', 'REAUTH_ATTEMPTS_EXCEEDED',
        'REAUTH_PROOF_EXPIRED', 'REAUTH_INVALID_PROOF', 'REAUTH_REPLAYED',
      ].includes(failure.code ?? '')) {
        setChallenge(undefined)
      }
    } finally {
      setPending(false)
    }
  }

  function cancel() {
    resolver.current?.reject(new Error('身份复核已取消'))
    resolver.current = undefined
    setPrompt(undefined)
    setChallenge(undefined)
    setPassword('')
    setError('')
  }

  if (!prompt) return null
  return (
    <div className="modal-backdrop" role="presentation">
      <section className="reauth-dialog" role="dialog" aria-modal="true" aria-labelledby="reauth-title">
        <p className="eyebrow">高风险操作身份复核</p>
        <h2 id="reauth-title">请再次验证身份</h2>
        <p>{prompt.message || '本次操作需要重新确认当前登录身份。'}</p>
        {pending && !challenge && <p role="status">正在创建身份复核挑战</p>}
        {challenge && <p className="form-hint" role="status">
          挑战有效期至 {formatDate(challenge.expiresAt)}，最多可尝试 {challenge.maxAttempts} 次。
        </p>}
        {error && <p className="auth-error" role="alert">{error}</p>}
        {!challenge && !pending && (
          <button className="quiet-button" onClick={() => createChallenge(prompt)}>重新创建挑战</button>
        )}
        {challenge && <form className="auth-form" onSubmit={verify}>
          <label>当前密码<input type="password" autoComplete="current-password" required value={password}
            disabled={pending} onChange={(event) => setPassword(event.target.value)} autoFocus /></label>
          <div className="form-actions"><button className="primary-button" disabled={pending}>{pending ? '正在验证' : '验证并继续'}</button>
            <button type="button" className="quiet-button" disabled={pending} onClick={cancel}>取消操作</button></div>
        </form>}
      </section>
    </div>
  )
}

const formatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'medium' })
function formatDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : formatter.format(date)
}
