import { useEffect, useState } from 'react'
import { tenantApi, tenantError } from './tenants'

export function TenantsPage({ onExpired }: { onExpired: () => void }) {
  const [capability, setCapability] = useState(false)
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    tenantApi.capabilities(controller.signal).then((result) => {
      setCapability(result.canOnboardTenants)
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) {
        if (failure instanceof Error && 'status' in failure && failure.status === 401) onExpired()
        else setError(tenantError(failure))
      }
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [onExpired])

  return (
    <section className="panel tenants-panel" aria-labelledby="tenants-heading">
      <h2 id="tenants-heading">入驻租户</h2>
      {pending && <p role="status">正在加载租户能力</p>}
      {!pending && error && <p className="auth-error" role="alert">{error}</p>}
      {!pending && !error && <p>当前账号{capability ? '可以' : '不可'}开通租户。</p>}
    </section>
  )
}