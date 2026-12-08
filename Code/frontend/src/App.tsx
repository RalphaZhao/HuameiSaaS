import { useCallback, useEffect, useRef, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { ActivationPage } from './ActivationPage'
import { AuditPage } from './AuditPage'
import { HealthPanel } from './HealthPanel'
import { LoginPage, type LoginEntry } from './LoginPage'
import { EffectivePermissionsPage } from './EffectivePermissionsPage'
import { roleApi } from './governance'
import { MemberManagement } from './MemberManagement'
import { OrganizationMaintenance } from './OrganizationMaintenance'
import { OverviewPage } from './OverviewPage'
import { PasswordRecoveryPage } from './PasswordRecoveryPage'
import { PasswordResetPage } from './PasswordResetPage'
import { PlatformAccountsPage } from './PlatformAccountsPage'
import { PlatformEffectivePermissionsPage } from './PlatformEffectivePermissionsPage'
import { RolesPage } from './RolesPage'
import { SecurityPolicyPage } from './SecurityPolicyPage'
import { SessionsPage, type SessionApi } from './SessionsPage'
import { TenantsPage } from './TenantsPage'
import { WorkspaceShell } from './WorkspaceShell'
import { accessError, tenantAuth } from './access'
import { ApiError, auth, authError, subscribeAuthEpochStale, type Account } from './auth'
import { groups as platformGroups, homePage as platformHome, pages as platformPages } from './pages'
import { canCreateOrganization, hasAction, memberActions, tenantGroups, tenantHomePage, workspaceApi, type TenantWorkspace } from './workspace'

type WorkspaceSession =
  | { kind: 'platform'; account: Account }
  | { kind: 'tenant'; account: Account }

interface LoginState {
  from?: unknown
  search?: unknown
}

const tenantSessionApi: SessionApi = {
  sessions: tenantAuth.sessions,
  revoke: tenantAuth.revoke,
  revokeAll: tenantAuth.revokeAll,
}

const platformQuickLinks = platformPages.filter((page) => page.name === 'tenants' || page.name === 'sessions')

type SessionDomain = 'platform' | 'tenant'

function sessionDomain(pathname: string): SessionDomain {
  return pathname === '/tenant' || pathname.startsWith('/tenant/') || pathname === '/login/tenant'
    ? 'tenant'
    : 'platform'
}

function loginEntry(pathname: string): LoginEntry | undefined {
  if (pathname === '/login' || pathname === '/login/platform') return 'platform'
  if (pathname === '/login/tenant') return 'tenant'
  return undefined
}

function loginDestination(entry: LoginEntry, state: unknown): string {
  const value = state as LoginState | null
  const from = typeof value?.from === 'string' ? value.from : ''
  const search = typeof value?.search === 'string' ? value.search : ''
  if (entry === 'platform' && platformPages.some((page) => page.path === from)) return from + search
  if (entry === 'tenant' && from.startsWith('/tenant/')) return from + search
  return entry === 'platform' ? platformHome.path : tenantHomePage.path
}

export function App() {
  const location = useLocation()
  const { pathname, search } = location
  const navigate = useNavigate()
  const [session, setSession] = useState<WorkspaceSession>()
  const [checking, setChecking] = useState(true)
  const [attempt, setAttempt] = useState(0)
  const [checkError, setCheckError] = useState('')
  const [checkedDomain, setCheckedDomain] = useState<SessionDomain>()
  const [notice, setNotice] = useState('')
  const sessionRef = useRef<WorkspaceSession | undefined>(undefined)
  const staleNoticeRef = useRef<'platform' | 'tenant' | undefined>(undefined)
  const domain = sessionDomain(pathname)
  const activationRoute = pathname === '/activate'
  const recoveryAudience = pathname === '/forgot-password/tenant' || pathname === '/reset-password/tenant'
    ? 'tenant' as const
    : pathname === '/forgot-password/platform' || pathname === '/reset-password/platform'
      ? 'platform' as const
      : undefined
  const publicRoute = activationRoute || recoveryAudience !== undefined

  useEffect(() => {
    if (publicRoute) {
      setChecking(false)
      return
    }
    const controller = new AbortController()
    setChecking(true)
    setSession(undefined)
    setCheckError('')
    const request = domain === 'tenant'
      ? tenantAuth.me(controller.signal)
      : auth.me(controller.signal)
    request.then(({ account }) => {
      setSession({ kind: domain, account })
    }).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) setSession(undefined)
      else setCheckError(domain === 'tenant' ? accessError(failure) : authError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) {
        setChecking(false)
        setCheckedDomain(domain)
      }
    })
    return () => controller.abort()
  }, [attempt, domain, publicRoute])

  useEffect(() => {
    sessionRef.current = session
  }, [session])

  useEffect(() => subscribeAuthEpochStale((kind) => {
    if (sessionRef.current?.kind !== kind) return
    staleNoticeRef.current = kind
    setSession(undefined)
    setNotice(kind === 'tenant' ? '租户登录状态已更新，请重新登录。' : '平台登录状态已更新，请重新登录。')
  }), [])

  const onExpired = useCallback((kind: 'platform' | 'tenant' = 'platform') => {
    setSession(undefined)
    if (staleNoticeRef.current === kind) {
      staleNoticeRef.current = undefined
      return
    }
    setNotice(kind === 'tenant' ? '租户会话已结束，请重新登录。' : '平台会话已结束，请重新登录。')
  }, [])

  function loggedIn(entry: LoginEntry, account: Account) {
    const destination = loginDestination(entry, location.state)
    setSession({ kind: entry, account })
    setNotice('')
    navigate(destination, { replace: true })
  }

  function loggedOut(kind: 'platform' | 'tenant') {
    setSession(undefined)
    setNotice('')
    navigate(kind === 'tenant' ? '/login/tenant' : '/login/platform', { replace: true })
  }

  if (activationRoute) return <ActivationPage />
  if (recoveryAudience && pathname.startsWith('/forgot-password/')) return <PasswordRecoveryPage audience={recoveryAudience} />
  if (recoveryAudience && pathname.startsWith('/reset-password/')) return <PasswordResetPage audience={recoveryAudience} />

  if (checking || checkedDomain !== domain || checkError) {
    return (
      <main className="auth-screen">
        <section className="panel auth-panel">
          <p role={checkError ? 'alert' : 'status'}>{checkError || '正在检查登录状态'}</p>
          {checkError && <button className="quiet-button" onClick={() => {
            setAttempt((value) => value + 1)
          }}>重试</button>}
        </section>
      </main>
    )
  }

  const entry = loginEntry(pathname)
  const activeSession = session?.kind === domain ? session : undefined
  if (!activeSession) {
    if (entry) {
      return <LoginPage entry={entry} notice={notice} onLogin={(account) => loggedIn(entry, account)} />
    }
    const targetEntry: LoginEntry = pathname.startsWith('/tenant') ? 'tenant' : 'platform'
    return <Navigate to={`/login/${targetEntry}`} replace state={{ from: pathname, search }} />
  }

  if (entry) return <Navigate to={activeSession.kind === 'platform' ? platformHome.path : tenantHomePage.path} replace />

  if (activeSession.kind === 'platform') {
    if (pathname === '/overview') return <Navigate to={platformHome.path} replace />
    return (
      <PlatformWorkspace account={activeSession.account} onExpired={() => onExpired('platform')}
        onLoggedOut={() => loggedOut('platform')} />
    )
  }

  if (!pathname.startsWith('/tenant/')) return <Navigate to={tenantHomePage.path} replace />
  return (
    <TenantWorkspace account={activeSession.account} onExpired={() => onExpired('tenant')}
      onLoggedOut={() => loggedOut('tenant')} />
  )
}

function PlatformWorkspace({ account, onExpired, onLoggedOut }: {
  account: Account
  onExpired: () => void
  onLoggedOut: () => void
}) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [platformActions, setPlatformActions] = useState<string[]>([])
  const [actionsPending, setActionsPending] = useState(true)
  const [actionsResolved, setActionsResolved] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    roleApi.actionsFor({ kind: 'platform' }, 'platform', controller.signal).then((data) => {
      setPlatformActions(data.items.map((action) => action.code))
      setActionsResolved(true)
    }).catch(() => setPlatformActions([])).finally(() => {
      if (!controller.signal.aborted) setActionsPending(false)
    })
    return () => controller.abort()
  }, [])
  const current = platformPages.find((page) => page.path === pathname)
  if (!current) return <Navigate to={platformHome.path} replace />
  if (!actionsPending && actionsResolved && !platformPageAllowed(current.name, platformActions)) {
    return <main className="content permission-screen"><section className="panel" role="alert">
      <h1>无权限访问</h1><p>当前账号没有该页面所需的服务端读取权限。</p>
      <button className="quiet-button" onClick={() => navigate(platformHome.path)}>返回平台总览</button>
    </section></main>
  }

  async function logout() {
    await auth.logout()
    onLoggedOut()
  }

  const visibleGroups = platformGroups.map((group) => ({
    ...group,
    pages: group.pages.filter((page) => platformPageAllowed(page.name, platformActions)),
  })).filter((group) => group.pages.length > 0)
  const quickLinks = platformPages.filter((page) => page.name !== 'platform-overview'
    && platformPageAllowed(page.name, platformActions))

  return (
    <WorkspaceShell account={account} groups={visibleGroups} current={current} storageKey="huamei.platform.tabs"
      brand="华美 SaaS 平台" onExpired={onExpired} onLogout={logout}>
      {current.name === 'health' && <HealthPanel />}
      {current.name === 'sessions' && <SessionsPage onExpired={onExpired} />}
      {current.name === 'tenants' && <TenantsPage onExpired={onExpired} />}
      {current.name === 'platform-accounts' && <PlatformAccountsPage onExpired={onExpired}
        canManageSessions={platformActions.includes('platform.session.manage')} />}
      {current.name === 'platform-roles' && <RolesPage onExpired={onExpired} />}
      {current.name === 'platform-effective-permissions' && <PlatformEffectivePermissionsPage onExpired={onExpired} />}
      {current.name === 'platform-security' && <SecurityPolicyPage audience="platform" onExpired={onExpired}
        fallbackCanRead={platformActions.includes('platform.security.policy.read')}
        fallbackCanEdit={platformActions.includes('platform.security.policy.manage')} />}
      {current.name === 'platform-audit' && <AuditPage audience="platform" onExpired={onExpired}
        fallbackCanRead={platformActions.includes('platform.audit.read')}
        fallbackCanExport={platformActions.includes('platform.audit.export')} />}
      {current.name === 'platform-overview' && (
        <OverviewPage audience="platform" account={account} quickLinks={quickLinks} onExpired={onExpired} />
      )}
    </WorkspaceShell>
  )
}


function TenantWorkspace({ account, onExpired, onLoggedOut }: {
  account: Account
  onExpired: () => void
  onLoggedOut: () => void
}) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [workspace, setWorkspace] = useState<TenantWorkspace>()
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setPending(true)
    setError('')
    workspaceApi.get(controller.signal).then(setWorkspace).catch((failure: unknown) => {
      if (controller.signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onExpired()
      else setError(accessError(failure))
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [onExpired, revision])

  async function logout() {
    await tenantAuth.logout()
    onLoggedOut()
  }

  async function leaveWorkspace() {
    try {
      await tenantAuth.logout()
    } finally {
      onExpired()
    }
  }

  if (pending && !workspace) {
    return <main className="auth-screen"><section className="panel auth-panel"><p role="status">正在加载租户工作区</p></section></main>
  }
  if (error || !workspace) {
    return (
      <main className="auth-screen">
        <section className="panel auth-panel" aria-labelledby="workspace-error-heading">
          <h1 id="workspace-error-heading">租户后台不可用</h1>
          <p className="auth-error" role="alert">{error || '租户工作区信息不可用。'}</p>
          <div className="form-actions">
            <button className="primary-button" onClick={() => setRevision((value) => value + 1)}>重试</button>
            <button className="quiet-button" onClick={leaveWorkspace}>返回登录</button>
          </div>
        </section>
      </main>
    )
  }

  const groups = tenantGroups(workspace)
  const current = groups.flatMap((group) => group.pages).find((page) => page.path === pathname)
  if (!current && ['/tenant/organizations', '/tenant/stores', '/tenant/departments', '/tenant/members', '/tenant/roles', '/tenant/effective-permissions', '/tenant/security', '/tenant/audit'].includes(pathname)) {
    return <main className="content permission-screen"><section className="panel" role="alert">
      <h1>无权限访问</h1><p>当前账号没有该页面所需的服务端读取权限。</p>
      <button className="quiet-button" onClick={() => navigate(tenantHomePage.path)}>返回租户总览</button>
    </section></main>
  }
  if (!current) return <Navigate to={tenantHomePage.path} replace />
  const quickLinks = groups.flatMap((group) => group.pages).filter((page) => page.path !== tenantHomePage.path)
  const memberScopes = [...workspace.scopeOptions, ...workspace.visibleScopes.filter((scope) => scope.scopeType === 'tenant')]

  return (
    <WorkspaceShell account={{ ...account, displayName: workspace.account.displayName }} groups={groups}
      current={current} storageKey={`huamei.tenant.${workspace.tenant.id}.tabs`} brand={`${workspace.tenant.name} 租户后台`}
      onExpired={onExpired} onLogout={logout}>
      {current.name === 'tenant-overview' && (
        <OverviewPage audience="tenant" account={account} workspace={workspace} quickLinks={quickLinks} onExpired={onExpired} />
      )}
      {current.name === 'tenant-sessions' && <SessionsPage onExpired={onExpired} api={tenantSessionApi} />}
      {current.name === 'tenant-organizations' && (
        <OrganizationMaintenance kind="organizations" scope={{ kind: 'tenant' }}
          permissions={{ canRead: workspace.permissions.canReadOrganizations, canManage: workspace.permissions.canManageOrganizations }}
          visibleScopes={workspace.scopeOptions} onExpired={onExpired}
          canCreate={canCreateOrganization(workspace.permissions, workspace.visibleScopes)} />
      )}
      {current.name === 'tenant-stores' && (
        <OrganizationMaintenance kind="stores" scope={{ kind: 'tenant' }}
          permissions={{ canRead: workspace.permissions.canReadStores, canManage: workspace.permissions.canManageStores }}
          visibleScopes={workspace.scopeOptions} onExpired={onExpired} />
      )}
      {current.name === 'tenant-departments' && (
        <OrganizationMaintenance kind="departments" scope={{ kind: 'tenant' }}
          permissions={{ canRead: workspace.permissions.canReadDepartments, canManage: workspace.permissions.canManageDepartments }}
          visibleScopes={workspace.scopeOptions} onExpired={onExpired} />
      )}
      {current.name === 'tenant-roles' && (
        <RolesPage context="tenant" tenantId={workspace.tenant.id} onExpired={onExpired} />
      )}
      {current.name === 'tenant-security' && <SecurityPolicyPage audience="tenant" onExpired={onExpired}
        fallbackCanRead={hasAction(workspace.permissions, 'tenant.security.policy.read')}
        fallbackCanEdit={hasAction(workspace.permissions, 'tenant.security.policy.manage')} />}
      {current.name === 'tenant-audit' && <AuditPage audience="tenant" onExpired={onExpired}
        fallbackCanRead={hasAction(workspace.permissions, 'tenant.audit.read')}
        fallbackCanExport={hasAction(workspace.permissions, 'tenant.audit.export')} />}
      {current.name === 'tenant-effective-permissions' && (
        <EffectivePermissionsPage scope={{ kind: 'tenant' }} scopeOptions={workspace.scopeOptions} onExpired={onExpired} />
      )}
      {current.name === 'tenant-members' && (
        <MemberManagement scope={{ kind: 'tenant' }} visibleScopes={memberScopes} onExpired={onExpired}
          canExport={hasAction(workspace.permissions, 'tenant.audit.export')}
          canManageSessions={hasAction(workspace.permissions, 'tenant.session.manage')}
          permissions={{
            canRead: workspace.permissions.canReadMembers,
            canManage: workspace.permissions.canManageMembers,
            canUpdate: hasAction(workspace.permissions, memberActions.update),
            canInvite: hasAction(workspace.permissions, memberActions.create),
            canRenew: hasAction(workspace.permissions, memberActions.invitation),
            canChangeStatus: hasAction(workspace.permissions, memberActions.status),
            canReplaceGrants: hasAction(workspace.permissions, memberActions.scope),
          }} />
      )}
    </WorkspaceShell>
  )
}
function platformPageAllowed(name: string, actions: string[]): boolean {
  if (name === 'health' || name === 'sessions') return true
  if (name === 'platform-overview') return actions.includes('platform.overview.read')
  if (name === 'platform-accounts') return actions.includes('platform.account.read')
  if (name === 'platform-roles') return actions.includes('access.role.read')
  if (name === 'platform-effective-permissions') return actions.includes('access.effective.check')
  if (name === 'platform-security') return actions.includes('platform.security.policy.read') || actions.includes('security.policy.read')
  if (name === 'platform-audit') return actions.includes('platform.audit.read') || actions.includes('audit.read')
  if (name === 'tenants') {
    return actions.includes('platform.tenant.read')
      || actions.includes('platform.tenant.read_all')
      || actions.includes('platform.tenant.onboard')
  }
  return false
}
