export const groups = [
  {
    name: '工作台',
    icon: 'grid',
    pages: [{ path: '/overview', title: '概览', name: 'overview' }],
  },
  {
    name: '系统状态',
    icon: 'pulse',
    pages: [{ path: '/health', title: '服务健康', name: 'health' }],
  },
  {
    name: '登录与安全',
    icon: 'grid',
    pages: [{ path: '/sessions', title: '登录会话', name: 'sessions' }],
  },
  {
    name: '租户管理',
    icon: 'grid',
    pages: [{ path: '/tenants', title: '入驻租户', name: 'tenants' }],
  },
] as const

export type Page = (typeof groups)[number]['pages'][number]
export const pages = groups.flatMap<Page>(({ pages }) => pages)
export const homePage = groups[0].pages[0]
