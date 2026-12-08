import { useEffect, useState, type FormEvent } from 'react'
import { ApiError, auth, authError, type Session } from './auth'

export interface SessionApi {
  sessions: (signal?: AbortSignal) => Promise<{ items: Session[] }>
  revoke: (id: string, reason: string) => Promise<void>
}

const platformSessionApi: SessionApi = { sessions: auth.sessions, revoke: auth.revoke }

const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function date(value: string) {
  return <time dateTime={value}>{dateFormat.format(new Date(value))}</time>
}

export function SessionsPage({ onExpired, api = platformSessionApi }: {
  onExpired: () => void
  api?: SessionApi
}) {
  const [sessions, setSessions] = useState<Session[]>([])
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState<Session>()
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    api.sessions(controller.signal).then(({ items }) => setSessions(items)).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(authError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [api, onExpired, revision])

  async function revoke(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || busy) return
    const submittedReason = reason.trim()
    if (!submittedReason || Array.from(submittedReason).length > 200) {
      setError('请输入 1 至 200 字的撤销原因。')
      return
    }
    setBusy(true)
    setError('')
    try {
      await api.revoke(selected.id, submittedReason)
      if (selected.current) {
        onExpired()
        return
      }
      setSessions((items) => items.filter(({ id }) => id !== selected.id))
      setNotice('会话已撤销。')
      setSelected(undefined)
      setReason('')
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(authError(failure))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel sessions-panel" aria-labelledby="sessions-heading">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 id="sessions-heading">本人登录设备</h2>
        <button className="quiet-button" disabled={pending || busy} onClick={() => {
          setPending(true)
          setError('')
          setRevision((value) => value + 1)
        }}>刷新列表</button>
      </div>
      {pending && <p role="status">正在加载会话</p>}
      {notice && <p role="status">{notice}</p>}
      {!pending && !error && sessions.length === 0 && <p>暂无登录会话。</p>}
      {sessions.length > 0 && (
        <div className="sessions-table">
          <table>
            <thead><tr><th>设备</th><th>登录时间</th><th>最近活动</th><th>最晚到期</th><th>操作</th></tr></thead>
            <tbody>{sessions.map((session) => (
              <tr key={session.id}>
                <td>{session.current && <strong>当前会话</strong>}<div>{session.userAgent || '未知设备'}</div></td>
                <td>{date(session.createdAt)}</td><td>{date(session.lastSeenAt)}</td><td>{date(session.expiresAt)}</td>
                <td><button type="button" className="quiet-button" disabled={busy || pending} onClick={() => {
                  setSelected(session)
                  setReason('')
                  setError('')
                  setNotice('')
                }}>撤销会话</button></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {selected && (
        <form className="auth-form revoke-form" onSubmit={revoke}>
          {selected.current && <p>撤销当前会话后需要重新登录。</p>}
          <label>撤销原因<textarea required value={reason} disabled={busy}
            onChange={(event) => setReason(event.target.value)} /></label>
          <div className="flex flex-wrap gap-3">
            <button className="primary-button" disabled={busy} type="submit">确认撤销</button>
            <button className="quiet-button" disabled={busy} type="button" onClick={() => {
              setSelected(undefined)
              setError('')
            }}>取消撤销</button>
          </div>
        </form>
      )}
      {error && <p className="auth-error" role="alert">{error}</p>}
    </section>
  )
}
