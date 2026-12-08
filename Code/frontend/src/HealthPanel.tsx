import { useEffect, useRef, useState } from 'react'

type HealthResponse = { status: 'ok' }
type Status = 'idle' | 'loading' | 'healthy' | 'unavailable'

const labels: Record<Status, string> = {
  idle: '待检查',
  loading: '正在检查',
  healthy: '服务正常',
  unavailable: '服务暂不可用',
}

function isHealthy(body: unknown): body is HealthResponse {
  return typeof body === 'object' && body !== null && 'status' in body && body.status === 'ok'
}

export function HealthPanel() {
  const [status, setStatus] = useState<Status>('idle')
  const request = useRef<AbortController | null>(null)
  useEffect(() => () => request.current?.abort(), [])

  async function checkHealth() {
    const controller = new AbortController()
    request.current = controller
    setStatus('loading')
    try {
      const response = await fetch('/api/health', {
        cache: 'no-store',
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]),
      })
      const body: unknown = response.ok ? await response.json() : null
      if (!controller.signal.aborted) setStatus(isHealthy(body) ? 'healthy' : 'unavailable')
    } catch {
      if (!controller.signal.aborted) setStatus('unavailable')
    }
  }

  return (
    <section className="panel" aria-labelledby="health-title">
      <h2 id="health-title">后端 API</h2>
      <code>GET /api/health</code>
      <div className="flex flex-wrap items-center gap-4 mt-5">
        <button className="primary-button" onClick={checkHealth} disabled={status === 'loading'}>
          检查服务
        </button>
        <span className={`status ${status}`} role="status">{labels[status]}</span>
      </div>
    </section>
  )
}
