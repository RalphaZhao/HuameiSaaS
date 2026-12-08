import { useCallback, useEffect, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { HealthPanel } from './HealthPanel'
import { LoginPage } from './LoginPage'
import { SessionsPage } from './SessionsPage'
import { Sidebar } from './Sidebar'
import { TenantsPage } from './TenantsPage'
import { ApiError, auth, authError, type Account } from './auth'
import { groups, homePage, pages, type Page } from './pages'

const storageKey = 'huamei.admin.tabs'

function readTabs(): Page[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? '[]')
    if (Array.isArray(saved)) {
      return Array.from(new Set(saved)).flatMap((path) => pages.filter((page) => page.path === path))
    }
  } catch {
    // The layout still works if storage is unavailable.
  }
  return []
}

export function App() {
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  const [account, setAccount] = useState<Account>()
  const [checking, setChecking] = useState(true)
  const [attempt, setAttempt] = useState(0)
  const [checkError, setCheckError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    auth.me(controller.signal).then(({ account }) => setAccount(account)).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (!(failure instanceof ApiError && failure.status === 401)) setCheckError(authError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setChecking(false)
    })
    return () => controller.abort()
  }, [attempt])

  const onExpired = useCallback(() => {
    setAccount(undefined)
    setNotice('会话已结束，请重新登录。')
  }, [])

  if (checking || checkError) return (
    <main className="auth-screen">
      <section className="panel auth-panel">
        <p role={checkError ? 'alert' : 'status'}>{checkError || '正在检查登录状态'}</p>
        {checkError && <button className="quiet-button" onClick={() => {
          setChecking(true)
          setCheckError('')
          setAttempt((value) => value + 1)
        }}>重试</button>}
      </section>
    </main>
  )
  if (!account && pathname !== '/login') return <Navigate to="/login" replace state={{ from: pathname, search }} />
  if (!account) return <LoginPage notice={notice} onLogin={(nextAccount) => {
    setNotice('')
    setAccount(nextAccount)
  }} />
  if (pathname === '/login') return <PostLoginRedirect />
  return <AdminShell account={account} onExpired={onExpired} onLogout={() => {
    setAccount(undefined)
    setNotice('')
    navigate('/login', { replace: true })
  }} />
}

function PostLoginRedirect() {
  const { state } = useLocation()
  const target = pages.find(({ path }) => path === state?.from)
  return <Navigate to={{ pathname: (target ?? homePage).path, search: target && typeof state?.search === 'string' ? state.search : '' }} replace />
}

function AdminShell({ account, onExpired, onLogout }: {
  account: Account; onExpired: () => void; onLogout: () => void
}) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const current = pages.find(({ path }) => path === pathname)
  const [tabs, setTabs] = useState(readTabs)
  const [logoutPending, setLogoutPending] = useState(false)
  const [logoutError, setLogoutError] = useState('')

  useEffect(() => {
    if (current) setTabs((previous) => previous.includes(current) ? previous : [...previous, current])
  }, [current])

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(tabs.map(({ path }) => path)))
    } catch {
      // Navigation remains available when storage is blocked.
    }
  }, [tabs])

  if (!current) return <Navigate to={homePage.path} replace />

  const openTabs = tabs.includes(current) ? tabs : [...tabs, current]
  const group = groups.find(({ pages }) => pages.some(({ path }) => path === current.path))

  function closeTab(page: Page, index: number) {
    if (openTabs.length === 1) return
    if (page === current) navigate((openTabs[index + 1] ?? openTabs[index - 1]).path)
    setTabs(openTabs.filter((tab) => tab !== page))
  }

  async function logout() {
    setLogoutPending(true)
    setLogoutError('')
    try {
      await auth.logout()
      onLogout()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setLogoutError(authError(failure))
    } finally {
      setLogoutPending(false)
    }
  }

  return (
    <div className="shell flex min-h-screen">
      <Sidebar page={current} />
      <div className="main-area flex min-w-0 flex-1 flex-col">
        <header className="header flex items-center justify-between gap-3">
          <nav aria-label="面包屑">{group?.name} <span aria-hidden="true"> / </span> <strong>{current.title}</strong></nav>
          <details className="user-menu">
            <summary>{account.displayName}</summary>
            <div>
              <p>{account.username}</p>
              <button className="quiet-button" disabled={logoutPending} onClick={logout}>退出登录</button>
              {logoutError && <p className="auth-error" role="alert">{logoutError}</p>}
            </div>
          </details>
        </header>
        <nav className="tab-bar flex flex-wrap items-center gap-2" aria-label="已打开页面">
          {openTabs.map((tab, index) => (
            <div className={`tab ${tab === current ? 'current' : ''}`} key={tab.name}>
              <Link to={tab.path} aria-current={tab === current ? 'page' : undefined}>{tab.title}</Link>
              <button disabled={openTabs.length === 1} aria-label={`关闭${tab.title}`}
                onClick={() => closeTab(tab, index)}>×</button>
            </div>
          ))}
          <button className="quiet-button" disabled={openTabs.length === 1}
            onClick={() => setTabs([current])}>关闭其他标签</button>
        </nav>
        <main className="content">
          <h1>{current.title}</h1>
          {current.name === 'health' && <HealthPanel />}
          {current.name === 'sessions' && <SessionsPage onExpired={onExpired} />}
          {current.name === 'tenants' && <TenantsPage onExpired={onExpired} />}
          {current.name === 'overview' && (
            <section className="panel" aria-labelledby="overview-title">
              <h2 id="overview-title">管理后台</h2>
              <Link className="primary-button inline-block" to="/health">查看服务健康</Link>
            </section>
          )}
        </main>
      </div>
    </div>
  )
}
