import { useEffect, useState, type FormEvent } from 'react'
import { ApiError, auth, authError, type Session, type SessionList } from './auth'

export interface SessionApi {
  sessions: (signal?: AbortSignal) => Promise<SessionList>
  revoke: (id: string, reason: string) => Promise<void>
  revokeAll?: (reason: string) => Promise<void>
}

const platformSessionApi: SessionApi = {
  sessions: auth.sessions,
  revoke: auth.revoke,
  revokeAll: auth.revokeAll,
}

const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
const statusLabels: Record<'active' | 'expired' | 'revoked', string> = {
  active: '有效',
  expired: '已过期',
  revoked: '已撤销',
}

function formatDate(value: string): string {
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? value : dateFormat.format(parsed)
}

function resolveStatus(session: Session): 'active' | 'expired' | 'revoked' {
  if (session.status) return session.status
  return Date.parse(session.expiresAt) <= Date.now() ? 'expired' : 'active'
}

export function SessionsPage({
  onExpired,
  api = platformSessionApi,
  title = '本人登录设备',
  embedded = false,
  canManage = true,
}: {
  onExpired: () => void
  api?: SessionApi
  title?: string
  embedded?: boolean
  canManage?: boolean
}) {
  const [sessions, setSessions] = useState<Session[]>([])
  const [permissions, setPermissions] = useState<SessionList['permissions']>()
  const [readDenied, setReadDenied] = useState(false)
  const [pending, setPending] = useState(canManage)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState<Session | 'all'>()
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!canManage) {
      setPending(false)
      setSessions([])
      return
    }
    const controller = new AbortController()
    setPending(true)
    setError('')
    setReadDenied(false)
    api.sessions(controller.signal).then((data) => {
      setSessions(data.items)
      setPermissions(data.permissions)
      setReadDenied(data.permissions?.canRead === false)
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(authError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [api, canManage, onExpired, revision])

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
    setNotice('')
    try {
      if (selected === 'all') {
        if (!api.revokeAll) throw new Error('当前对象不支持撤销全部会话。')
        const currentRevoked = sessions.some((session) => session.current)
        await api.revokeAll(submittedReason)
        setSelected(undefined)
        setReason('')
        if (currentRevoked) {
          onExpired()
          return
        }
        setNotice('全部登录会话已撤销。')
        setRevision((value) => value + 1)
        return
      }
      const currentRevoked = selected.current
      await api.revoke(selected.id, submittedReason)
      if (currentRevoked) {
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

  const canRevoke = canManage && permissions?.canRevoke !== false
  const canRevokeAll = canManage && Boolean(api.revokeAll) && permissions?.canRevokeAll !== false
  return (
    <section className={embedded ? 'detail-section sessions-panel' : 'panel sessions-panel'} aria-labelledby="sessions-heading">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <div><h2 id="sessions-heading">{title}</h2><p className="form-hint">状态和期限以服务端当前校验结果为准。</p></div>
        {canManage && <div className="form-actions">
          <button className="quiet-button" disabled={pending || busy} onClick={() => {
            setPending(true)
            setError('')
            setNotice('')
            setRevision((value) => value + 1)
          }}>刷新列表</button>
          {canRevokeAll && sessions.length > 0 && <button className="quiet-button" disabled={busy || pending} onClick={() => {
            setSelected('all')
            setReason('')
            setError('')
            setNotice('')
          }}>撤销全部</button>}
        </div>}
      </div>
      {!canManage && <p className="permission-note" role="alert">当前账号无权限管理该对象的登录会话。</p>}
      {pending && <p role="status">正在加载会话</p>}
      {notice && <p className="success-message" role="status">{notice}</p>}
      {!pending && !error && readDenied && <p className="permission-note" role="alert">当前账号无权限查看该对象的登录会话。</p>}
      {!pending && !error && canManage && !readDenied && sessions.length === 0 && <p>暂无登录会话。</p>}
      {sessions.length > 0 && (
        <div className="sessions-table">
          <table>
            <thead><tr><th>设备</th><th>状态</th><th>登录时间</th><th>最近活动</th><th>最晚到期</th><th>操作</th></tr></thead>
            <tbody>{sessions.map((session) => {
              const sessionStatus = resolveStatus(session)
              return <tr key={session.id}>
                <td>{session.current && <strong>当前会话</strong>}<div>{session.userAgent || '未知设备'}</div></td>
                <td><span className={`session-status status-${sessionStatus}`}>{statusLabels[sessionStatus]}</span></td>
                <td>{formatDate(session.createdAt)}</td><td>{formatDate(session.lastSeenAt)}</td><td>{formatDate(session.expiresAt)}</td>
                <td><button type="button" className="quiet-button" disabled={busy || pending || !canRevoke || sessionStatus !== 'active'}
                  onClick={() => {
                    setSelected(session)
                    setReason('')
                    setError('')
                    setNotice('')
                  }}>撤销会话</button></td>
              </tr>
            })}</tbody>
          </table>
        </div>
      )}
      {selected && <form className="auth-form revoke-form" onSubmit={revoke}>
        {selected === 'all' ? <p>撤销该对象的全部有效会话后，相关设备需要重新登录。</p> : selected.current && <p>撤销当前会话后需要重新登录。</p>}
        <label>撤销原因<textarea required maxLength={200} value={reason} disabled={busy}
          onChange={(event) => setReason(event.target.value)} /></label>
        <div className="flex flex-wrap gap-3">
          <button className="primary-button" disabled={busy} type="submit">{busy ? '正在撤销' : '确认撤销'}</button>
          <button className="quiet-button" disabled={busy} type="button" onClick={() => {
            setSelected(undefined)
            setError('')
          }}>取消撤销</button>
        </div>
      </form>}
      {error && <p className="auth-error" role="alert">{error}</p>}
    </section>
  )
}
