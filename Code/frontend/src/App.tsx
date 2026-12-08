import { useEffect, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { HealthPanel } from './HealthPanel'
import { Sidebar } from './Sidebar'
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
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const current = pages.find(({ path }) => path === pathname)
  const [tabs, setTabs] = useState(readTabs)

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

  return (
    <div className="shell flex min-h-screen">
      <Sidebar page={current} />
      <div className="main-area flex min-w-0 flex-1 flex-col">
        <header className="header flex items-center justify-between gap-3">
          <nav aria-label="面包屑">{group?.name} <span aria-hidden="true"> / </span> <strong>{current.title}</strong></nav>
          <details className="user-menu">
            <summary>访客</summary>
            <div>当前以访客身份浏览</div>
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
          {current.name === 'health' ? <HealthPanel /> : (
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
