import { useEffect, useRef, useState, type FormEvent } from 'react'
import { accessError } from './access'
import { ApiError } from './auth'
import { exportApi, exportStatusLabels, type ExportContext, type ExportTask } from './audit'
import { IdempotencyKeys } from './idempotency'
import { tenantError } from './tenants'

export function CsvExportPanel({
  context,
  canGenerate = false,
  canDownload = canGenerate,
  canRevoke = canGenerate,
  onExpired,
}: {
  context: ExportContext
  canGenerate?: boolean
  canDownload?: boolean
  canRevoke?: boolean
  onExpired: () => void
}) {
  const [tasks, setTasks] = useState<ExportTask[]>([])
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [revoking, setRevoking] = useState<ExportTask>()
  const [reason, setReason] = useState('')
  const idempotency = useRef(new IdempotencyKeys())

  useEffect(() => {
    if (!canGenerate && !canDownload && !canRevoke) return
    const controller = new AbortController()
    setLoading(true)
    setError('')
    exportApi.list(context, controller.signal).then((data) => {
      setTasks((current) => mergeTasks(data.items.filter((task) => task.kind === context.kind), current))
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(context.audience === 'tenant' ? tenantError(failure) : accessError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [canDownload, canGenerate, canRevoke, context.audience, context.kind, context.tenantId])

  useEffect(() => {
    const pending = tasks.filter((task) => task.status === 'pending' || task.status === 'running')
    if (pending.length === 0) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      Promise.all(pending.map((task) => exportApi.detail(context, task.id, controller.signal)
        .then((updated) => ({ id: task.id, updated }))
        .catch(() => null))).then((updates) => {
        if (controller.signal.aborted) return
        const values = updates.filter((item): item is { id: string; updated: ExportTask } => item !== null)
        if (values.length === 0) return
        setTasks((current) => current.map((task) => values.find((item) => item.id === task.id)?.updated ?? task))
      })
    }, 2000)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [context, onExpired, tasks])

  async function generate() {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const body = { kind: context.kind, tenantId: context.tenantId ?? null }
      const key = idempotency.current.keyFor({
        operation: context.audience + '.export.generate', resourceId: context.tenantId ?? context.kind,
      }, body)
      const task = await exportApi.create(context, key)
      idempotency.current.clear()
      setTasks((current) => [task, ...current.filter((item) => item.id !== task.id)])
      setNotice('导出任务已创建，系统将自动刷新生成状态。')
    } catch (failure) {
      setError(context.audience === 'tenant' ? tenantError(failure) : accessError(failure))
    } finally {
      setBusy(false)
    }
  }

  async function download(task: ExportTask) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const blob = await exportApi.download(context, task.id)
      const href = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = href
      anchor.download = `${context.kind === 'members' ? '成员目录' : '操作记录'}.csv`
      anchor.click()
      URL.revokeObjectURL(href)
      setTasks((current) => current.map((item) => item.id === task.id ? {
        ...item, status: 'downloaded', downloadCount: item.downloadCount + 1, downloadAvailable: false,
      } : item))
      setNotice('CSV 文件已开始下载。')
    } catch (failure) {
      setError(context.audience === 'tenant' ? tenantError(failure) : accessError(failure))
    } finally {
      setBusy(false)
    }
  }

  async function revoke(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const submittedReason = reason.trim()
    if (!revoking || !submittedReason) return
    if (Array.from(submittedReason).length > 200) {
      setError('撤销原因不能超过 200 字。')
      return
    }
    setBusy(true)
    setError('')
    try {
      const updated = await exportApi.revoke(context, revoking.id, submittedReason)
      setTasks((current) => current.map((task) => task.id === updated.id ? updated : task))
      setRevoking(undefined)
      setReason('')
      setNotice('导出任务已撤销。')
    } catch (failure) {
      setError(context.audience === 'tenant' ? tenantError(failure) : accessError(failure))
    } finally {
      setBusy(false)
    }
  }

  return <section className="detail-section csv-export-panel" aria-labelledby="csv-export-heading">
    <div className="section-heading"><div><h3 id="csv-export-heading">CSV 导出</h3>
      <p>任务仅在本会话创建；生成和下载均重新校验权限与身份，私有存储路径不会展示。</p></div>
      {canGenerate && <button className="primary-button" disabled={busy} onClick={generate}>{busy ? '正在提交' : '生成 CSV'}</button>}
    </div>
    {loading && <p role="status">正在加载导出任务</p>}
    {!loading && !error && tasks.length === 0 && <p className="empty-inline">本会话尚未创建导出任务。</p>}
    {tasks.length > 0 && <div className="tenant-table-wrap"><table className="tenant-table">
      <thead><tr><th>类型</th><th>状态</th><th>创建时间</th><th>到期时间</th><th>操作</th></tr></thead>
      <tbody>{tasks.map((task) => <tr key={task.id}>
        <td>{task.kind === 'members' ? '成员目录' : '操作记录'}</td><td>{exportStatusLabels[task.status]}</td>
        <td>{formatDate(task.createdAt)}</td><td>{formatDate(task.expiresAt)}</td>
        <td className="table-actions">{task.status === 'ready' && task.downloadAvailable && canDownload &&
          <button className="quiet-button" disabled={busy} onClick={() => download(task)}>下载</button>}
          {canRevoke && task.status !== 'expired' && task.status !== 'revoked' && task.status !== 'downloaded' &&
            <button className="quiet-button" disabled={busy} onClick={() => { setRevoking(task); setReason(''); setError('') }}>撤销</button>}</td>
      </tr>)}</tbody>
    </table></div>}
    {revoking && <form className="auth-form member-action" onSubmit={revoke}>
      <h4>撤销导出任务</h4><label>撤销原因<input required maxLength={200} value={reason} disabled={busy} onChange={(event) => setReason(event.target.value)} /></label>
      <div className="form-actions"><button className="primary-button" disabled={busy}>确认撤销</button>
        <button type="button" className="quiet-button" onClick={() => setRevoking(undefined)}>取消</button></div>
    </form>}
    {error && <p className="auth-error" role="alert">{error}</p>}
    {notice && <p className="success-message" role="status">{notice}</p>}
  </section>
}

function mergeTasks(incoming: ExportTask[], current: ExportTask[]): ExportTask[] {
  const byId = new Map<string, ExportTask>()
  for (const task of incoming) byId.set(task.id, task)
  for (const task of current) byId.set(task.id, task)
  return [...byId.values()].sort((left, right) => right.createdAt.localeCompare(left.createdAt))
}

const formatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function formatDate(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : formatter.format(date)
}
