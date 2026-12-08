import { useEffect, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, authError, type Account } from './auth'
import { Sidebar } from './Sidebar'
import type { MenuGroup, Page } from './pages'

function samePage(left: Page, right: Page): boolean {
  return left.path === right.path && left.name === right.name
}

function readTabs(storageKey: string, groups: MenuGroup[]): Page[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? '[]')
    if (Array.isArray(saved)) {
      return Array.from(new Set(saved)).flatMap((path) => {
        if (typeof path !== 'string') return []
        return groups.flatMap((group) => group.pages).filter((page) => page.path === path)
      })
    }
  } catch {
    // Navigation remains available when storage is blocked.
  }
  return []
}

export function WorkspaceShell({ account, groups, current, storageKey, brand, children, onExpired, onLogout }: {
  account: Account
  groups: MenuGroup[]
  current: Page
  storageKey: string
  brand: string
  children: ReactNode
  onExpired: () => void
  onLogout: () => Promise<void>
}) {
  const navigate = useNavigate()
  const [tabs, setTabs] = useState<Page[]>(() => readTabs(storageKey, groups))
  const [menuOpen, setMenuOpen] = useState(false)
  const [logoutPending, setLogoutPending] = useState(false)
  const [logoutError, setLogoutError] = useState('')
  const group = groups.find((item) => item.pages.some((page) => samePage(page, current)))
  const openTabs = tabs.some((tab) => samePage(tab, current)) ? tabs : [...tabs, current]

  useEffect(() => {
    setTabs((previous) => previous.some((tab) => samePage(tab, current)) ? previous : [...previous, current])
  }, [current])

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(tabs.map((tab) => tab.path)))
    } catch {
      // Navigation remains available when storage is blocked.
    }
  }, [storageKey, tabs])

  function closeTab(page: Page, index: number) {
    if (openTabs.length === 1) return
    if (samePage(page, current)) navigate((openTabs[index + 1] ?? openTabs[index - 1]).path)
    setTabs(openTabs.filter((tab) => !samePage(tab, page)))
  }

  async function logout() {
    if (logoutPending) return
    setLogoutPending(true)
    setLogoutError('')
    try {
      await onLogout()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setLogoutError(authError(failure))
    } finally {
      setLogoutPending(false)
    }
  }

  return (
    <div className="shell flex min-h-screen">
      <Sidebar page={current} groups={groups} brand={brand} />
      <div className="main-area flex min-w-0 flex-1 flex-col">
        <header className="header flex items-center justify-between gap-3">
          <nav aria-label="面包屑">
            {group?.name ?? '工作区'} / <strong>{current.title}</strong>
          </nav>
          <div className="user-menu">
            <button className="quiet-button" aria-expanded={menuOpen} onClick={() => setMenuOpen(!menuOpen)}>
              {account.displayName} ▾
            </button>
            {menuOpen && (
              <div>
                <p className="cell-subtitle">@{account.username}</p>
                <button className="quiet-button" disabled={logoutPending} onClick={logout}>
                  {logoutPending ? '正在退出' : '退出登录'}
                </button>
                {logoutError && <p className="auth-error" role="alert">{logoutError}</p>}
              </div>
            )}
          </div>
        </header>
        <nav className="tab-bar flex flex-wrap items-center gap-2" aria-label="已打开页面">
          {openTabs.map((tab, index) => (
            <div className={`tab ${samePage(tab, current) ? 'current' : ''}`} key={tab.path}>
              <Link to={tab.path} aria-current={samePage(tab, current) ? 'page' : undefined}>{tab.title}</Link>
              <button disabled={openTabs.length === 1} aria-label={`关闭${tab.title}`}
                onClick={() => closeTab(tab, index)}>×</button>
            </div>
          ))}
          <button className="quiet-button" disabled={openTabs.length === 1}
            onClick={() => setTabs([current])}>关闭其他标签</button>
        </nav>
        <main className="content">
          <h1>{current.title}</h1>
          {children}
        </main>
      </div>
    </div>
  )
}