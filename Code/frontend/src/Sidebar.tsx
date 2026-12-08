import { useEffect, useState } from 'react'
import { NavLink } from 'react-router-dom'
import { groups, type Page } from './pages'

const icons = {
  shop: 'M3 9h18l-2-5H5L3 9Zm2 0v11h14V9M9 20v-6h6v6',
  grid: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  pulse: 'M2 12h5l3-7 4 14 3-7h5',
}

export function Sidebar({ page }: { page: Page }) {
  const [collapsed, setCollapsed] = useState(false)
  const activeGroup = groups.find(({ pages }) => pages.some(({ path }) => path === page.path))?.name
  const [group, setGroup] = useState<string | undefined>(activeGroup)

  useEffect(() => setGroup(activeGroup), [activeGroup])

  return (
    <aside className={`sidebar ${collapsed ? 'collapsed' : ''}`}>
      <button
        className="brand"
        aria-label={collapsed ? '展开侧栏' : '折叠侧栏'}
        aria-expanded={!collapsed}
        onClick={() => setCollapsed(!collapsed)}
      >
        <Icon name="shop" />
        <span>华美 SaaS</span>
      </button>
      <nav aria-label="主菜单">
        {groups.map(({ name, icon, pages }, index) => (
          <div className="menu-group" key={name}>
            <button
              className="group-button"
              aria-label={name}
              title={name}
              aria-expanded={!collapsed && group === name}
              aria-controls={`menu-${index}`}
              onClick={() => {
                setGroup(!collapsed && group === name ? undefined : name)
                setCollapsed(false)
              }}
            >
              <Icon name={icon} />
              <span>{name}</span>
            </button>
            <div id={`menu-${index}`} hidden={collapsed || group !== name}>
              {pages.map(({ path, title }) => (
                <NavLink className="menu-link" key={path} to={path}>{title}</NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>
    </aside>
  )
}

function Icon({ name }: { name: keyof typeof icons }) {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.7" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true">
      <path d={icons[name]} />
    </svg>
  )
}
