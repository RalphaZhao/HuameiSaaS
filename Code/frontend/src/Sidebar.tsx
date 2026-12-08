import { useEffect, useState } from 'react'
import { NavLink } from 'react-router-dom'
import { groups as platformGroups, type IconName, type MenuGroup, type Page } from './pages'

const icons: Record<IconName, string> = {
  shop: 'M3 9h18l-2-5H5L3 9Zm2 0v11h14V9M9 20v-6h6v6',
  grid: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  pulse: 'M2 12h5l3-7 4 14 3-7h5',
  building: 'M4 21V5l8-3v19M12 8h8v13M7 7h2M7 11h2M7 15h2M15 12h2M15 16h2M2 21h20',
  users: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75',
  shield: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10M9 12l2 2 4-4',
}

export function Sidebar({ page, groups = platformGroups, brand = '华美 SaaS' }: {
  page: Page
  groups?: MenuGroup[]
  brand?: string
}) {
  const [collapsed, setCollapsed] = useState(false)
  const activeGroup = groups.find((group) => group.pages.some((item) => item.path === page.path))?.name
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
        <span>{brand}</span>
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

function Icon({ name }: { name: IconName }) {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.7" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true">
      <path d={icons[name]} />
    </svg>
  )
}