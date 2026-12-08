export type IconName = 'shop' | 'grid' | 'pulse' | 'building' | 'users' | 'shield'

export interface Page {
  path: string
  title: string
  name: string
}

export interface MenuGroup {
  name: string
  icon: IconName
  pages: Page[]
}

export const groups: MenuGroup[] = [
  {
    name: '工作台',
    icon: 'grid',
    pages: [{ path: '/platform/overview', title: '平台总览', name: 'platform-overview' }],
  },
  {
    name: '系统状态',
    icon: 'pulse',
    pages: [{ path: '/health', title: '服务健康', name: 'health' }],
  },
  {
    name: '登录与安全',
    icon: 'shield',
    pages: [{ path: '/sessions', title: '登录会话', name: 'sessions' }],
  },
  {
    name: '租户管理',
    icon: 'building',
    pages: [{ path: '/tenants', title: '入驻租户', name: 'tenants' }],
  },
]

export const pages = groups.flatMap((group) => group.pages)
export const homePage = groups[0].pages[0]