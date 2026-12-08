import { useEffect, useState, type FormEvent } from 'react'
import { accessError } from './access'
import { ApiError } from './auth'
import {
  exportApi,
  exportStatusLabels,
  type ExportContext,
  type ExportTask,
  type ExportTaskList,
} from './audit'
import { tenantError } from './tenants'

const initialTasks: ExportTaskList = {
  items: [], permissions: { canGenerate: false, canDownload: false, canRevoke: false },
}

export function CsvExportPanel({ context, canGenerate = false, onExpired }: {
  context: ExportContext
  canGenerate?: boolean
  onExpired: () => void
}) {
  const [tasks, setTasks] = useState<ExportTaskList>(initialTasks)
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [revoking, setRevoking] = useState<ExportTask>()
  const [reason, setReason] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    exportApi.list(context, controller.signal).then(setTasks).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(context.audience === 'tenant' ? tenantError(failure) : accessError(failure))
    })
    return () => controller.abort()
  }, [context, revision])

  useEffect(() => {
    if (!tasks.items.some((task) => task.status === 'pending' || task.status === 'running')) return
    const timer = window.setTimeout(() => setRevision((value) => value + 1), 2000)
    return () => window.clearTimeout(timer)
  }, [tasks])

  async function generate() {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await exportApi.create(context)
      setNotice('导出任务已创建，系统将自动刷新生成状态。')
      setRevision((value) => value + 1)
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
      setNotice('CSV 文件已开始下载。')
      setRevision((value) => value + 1)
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
      await exportApi.revoke(context, revoking.id, submittedReason)
      setRevoking(undefined)
      setReason('')
      setNotice('导出任务已撤销。')
      setRevision((value) => value + 1)
    } catch (failure) {
      setError(context.audience === 'tenant' ? tenantError(failure) : accessError(failure))
    } finally {
      setBusy(false)
    }
  }

  const generateAllowed = canGenerate || tasks.permissions.canGenerate
  return <section className="detail-section csv-export-panel" aria-labelledby="csv-export-heading">
    <div className="section-heading"><div><h3 id="csv-export-heading">CSV 导出</h3><p>生成和下载均重新校验权限，敏感路径不会展示。</p></div>
      {generateAllowed && <button className="primary-button" disabled={busy} onClick={generate}>{busy ? '正在提交' : '生成 CSV'}</button>}</div>
    {tasks.items.length === 0 ? <p className="empty-inline">暂无导出任务。</p> : <div className="tenant-table-wrap"><table className="tenant-table">
      <thead><tr><th>类型</th><th>状态</th><th>创建时间</th><th>到期时间</th><th>操作</th></tr></thead>
      <tbody>{tasks.items.map((task) => <tr key={task.id}>
        <td>{task.kind === 'members' ? '成员目录' : '操作记录'}</td><td>{exportStatusLabels[task.status]}</td>
        <td>{formatDate(task.createdAt)}</td><td>{formatDate(task.expiresAt)}</td>
        <td className="table-actions">{task.status === 'ready' && task.downloadAvailable && tasks.permissions.canDownload &&
          <button className="quiet-button" disabled={busy} onClick={() => download(task)}>下载</button>}
          {tasks.permissions.canRevoke && task.status !== 'expired' && task.status !== 'revoked' &&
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

const formatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function formatDate(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : formatter.format(date)
}
