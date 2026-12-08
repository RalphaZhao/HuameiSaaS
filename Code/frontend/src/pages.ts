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
] as const

export type Page = (typeof groups)[number]['pages'][number]
export const pages = groups.flatMap<Page>(({ pages }) => pages)
export const homePage = groups[0].pages[0]
