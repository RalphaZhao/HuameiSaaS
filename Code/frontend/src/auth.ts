import { b3ErrorMessage } from './errors'

export type AuthDomain = 'platform' | 'tenant'
export const backendUnavailableMessage = '无法连接后端服务。请确认后端已在 http://127.0.0.1:8000 启动，然后点击重试。'

type AuthEpochStaleListener = (domain: AuthDomain) => void
export interface ReauthPrompt {
  domain: AuthDomain
  message: string
  details?: unknown
  request?: ReauthRequestContext
}

export interface ReauthRequestContext {
  actionCode: string
  resourceType: string
  resourceId: string
  resourceVersion?: number
  surface: AuthDomain
  method: string
  path: string
}

type ReauthHandler = (prompt: ReauthPrompt) => Promise<string>
let reauthHandler: ReauthHandler | undefined

export function subscribeReauth(handler: ReauthHandler): () => void {
  reauthHandler = handler
  return () => {
    if (reauthHandler === handler) reauthHandler = undefined
  }
}
let authEpochStaleListener: AuthEpochStaleListener | undefined

export function subscribeAuthEpochStale(listener: AuthEpochStaleListener): () => void {
  authEpochStaleListener = listener
  return () => {
    if (authEpochStaleListener === listener) authEpochStaleListener = undefined
  }
}

export async function requestReauthProof(prompt: ReauthPrompt): Promise<string> {
  if (!reauthHandler) throw new ApiError(428, 'REAUTH_REQUIRED', '身份复核流程不可用，请重新加载页面后重试。')
  return reauthHandler(prompt)
}
export interface Account {
  id: string
  username: string
  displayName: string
}

export interface Session {
  id: string
  createdAt: string
  lastSeenAt: string
  expiresAt: string
  current: boolean
  userAgent?: string | null
  status?: 'active' | 'expired' | 'revoked'
  revokedAt?: string | null
}

export interface SessionList {
  items: Session[]
  permissions?: {
    canRead?: boolean
    canRevoke?: boolean
    canRevokeAll?: boolean
  }
}

interface ApiErrorOptions {
  requestId?: string
  details?: unknown
  retryAfter?: number
}

export class ApiError extends Error {
  readonly requestId: string | undefined
  readonly details: unknown
  readonly retryAfter: number | undefined

  constructor(readonly status: number, readonly code: string | undefined, message: string, options: ApiErrorOptions = {}) {
    super(message)
    this.name = 'ApiError'
    this.requestId = options.requestId
    this.details = options.details
    this.retryAfter = options.retryAfter
  }
}

function responseField(data: unknown, key: 'code' | 'message' | 'requestId'): string | undefined {
  if (!data || typeof data !== 'object' || !(key in data)) return undefined
  const value = (data as Record<string, unknown>)[key]
  return typeof value === 'string' ? value : undefined
}

function responseDetails(data: unknown): unknown {
  if (!data || typeof data !== 'object' || !('details' in data)) return undefined
  return (data as Record<string, unknown>).details
}

export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch('/api' + path, {
    ...options,
    credentials: 'same-origin',
    cache: 'no-store',
  })
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null)
    const error = apiError(response, data)
    const reauth = reauthContextFromDetails(error.details)
    if (reauth && shouldReauth(response.status, error.code, path)) {
      const proof = await requestReauthProof({
        domain: path.startsWith('/tenant') ? 'tenant' : 'platform',
        message: error.message,
        details: error.details,
        request: reauth,
      })
      const headers = new Headers(options.headers)
      headers.set('X-Reauth-Proof', proof)
      const retry = await fetch('/api' + path, {
        ...options,
        headers,
        credentials: 'same-origin',
        cache: 'no-store',
      })
      if (!retry.ok) {
        const retryData: unknown = await retry.json().catch(() => null)
        const retryError = apiError(retry, retryData)
        notifyAuthEpochStale(path, retry.status, retryError.code)
        throw retryError
      }
      return responseBody<T>(retry)
    }
    notifyAuthEpochStale(path, error.status, error.code)
    throw error
  }
  return responseBody<T>(response)
}

export async function apiBlobRequest(path: string, options: RequestInit = {}): Promise<Blob> {
  let response = await fetch('/api' + path, {
    ...options,
    credentials: 'same-origin',
    cache: 'no-store',
  })
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null)
    let error = apiError(response, data)
    const reauth = reauthContextFromDetails(error.details)
    if (reauth && shouldReauth(response.status, error.code, path)) {
      const proof = await requestReauthProof({
        domain: path.startsWith('/tenant') ? 'tenant' : 'platform',
        message: error.message,
        details: error.details,
        request: reauth,
      })
      const headers = new Headers(options.headers)
      headers.set('X-Reauth-Proof', proof)
      response = await fetch('/api' + path, {
        ...options,
        headers,
        credentials: 'same-origin',
        cache: 'no-store',
      })
      if (!response.ok) {
        const retryData: unknown = await response.json().catch(() => null)
        error = apiError(response, retryData)
      }
    }
    if (response.ok) return response.blob()
    notifyAuthEpochStale(path, response.status, error.code)
    throw error
  }
  return response.blob()
}

function apiError(response: Response, data: unknown): ApiError {
  const retryAfter = Number(response.headers.get('Retry-After'))
  const code = responseField(data, 'code')
  const responseMessage = responseField(data, 'message')
  const message = isBackendUnavailable(response.status, code, responseMessage)
    ? backendUnavailableMessage
    : responseMessage ?? '请求失败，请稍后重试。'
  return new ApiError(
    response.status,
    code,
    message,
    {
      requestId: responseField(data, 'requestId') ?? response.headers.get('X-Request-ID') ?? undefined,
      details: responseDetails(data),
      retryAfter: Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : undefined,
    },
  )
}

function isBackendUnavailable(status: number, code: string | undefined, message: string | undefined): boolean {
  if (![500, 502, 503, 504].includes(status) || code) return false
  const normalized = message?.trim() ?? ''
  return normalized.length === 0 || normalized.includes('请求失败')
}

function responseBody<T>(response: Response): Promise<T> | T {
  return response.status === 204 ? undefined as T : response.json() as Promise<T>
}

function shouldReauth(status: number, code: string | undefined, path: string): boolean {
  if (status !== 428 || code !== 'REAUTH_REQUIRED') return false
  return !path.includes('/reauth/')
}

function notifyAuthEpochStale(path: string, status: number, code: string | undefined): void {
  if (status === 401 && code === 'AUTH_EPOCH_STALE') {
    authEpochStaleListener?.(path.startsWith('/tenant') ? 'tenant' : 'platform')
  }
}

function reauthContextFromDetails(details: unknown): ReauthRequestContext | undefined {
  if (!details || typeof details !== 'object') return undefined
  const root = details as Record<string, unknown>
  const nested = root.reauth
  if (!nested || typeof nested !== 'object') return undefined
  const value = nested as Record<string, unknown>
  const actionCode = stringValue(value.actionCode)
  const resourceType = stringValue(value.resourceType)
  const resourceId = stringValue(value.resourceId)
  const surface = value.surface === 'tenant' ? 'tenant' : value.surface === 'platform' ? 'platform' : undefined
  if (!actionCode || !resourceType || !resourceId || !surface) return undefined
  return {
    actionCode,
    resourceType,
    resourceId,
    resourceVersion: numberValue(value.resourceVersion),
    surface,
    method: stringValue(value.method) ?? '',
    path: stringValue(value.path) ?? '',
  }
}

function stringValue(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}

function numberValue(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function request<T>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
  return apiRequest<T>('/auth' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })
}

export const auth = {
  login: (username: string, password: string) => request<{ account: Account }>('/platform/login', { username, password }),
  me: (signal?: AbortSignal) => request<{ account: Account }>('/me', undefined, signal),
  sessions: (signal?: AbortSignal) => request<SessionList>('/sessions', undefined, signal),
  revoke: (id: string, reason: string) => request<void>('/sessions/' + encodeURIComponent(id) + '/revoke', { reason }),
  revokeAll: (reason: string) => request<void>('/sessions/revoke-all', { reason }),
  logout: () => request<void>('/logout', {}),
}

export function authError(error: unknown): string {
  if (!(error instanceof ApiError)) return backendUnavailableMessage
  if (error.status === 429) {
    const wait = error.retryAfter ? `，请在 ${error.retryAfter} 秒后重试` : '，请稍后重试'
    return '登录尝试次数过多' + wait + '。'
  }
  const mapped = b3ErrorMessage(error.code)
  if (mapped && error.code !== 'INVALID_CREDENTIALS') return mapped
  switch (error.code) {
    case 'INVALID_CREDENTIALS': return '账号或密码错误，请确认账号属于平台入口。'
    case 'LOGIN_RATE_LIMITED': return error.retryAfter
      ? `登录尝试次数过多，请在 ${error.retryAfter} 秒后重试。`
      : '登录尝试次数过多，请稍后重试。'
    case 'LOGIN_ENTRY_MISMATCH':
    case 'WRONG_LOGIN_ENTRY': return '该账号不属于当前登录入口，请切换到正确入口。'
    case 'TENANT_RESTRICTED': return '当前租户处于受限状态，暂不能登录租户后台。'
    case 'TENANT_DISABLED': return '当前租户已停用，不能登录。'
    case 'TENANT_EXITED': return '当前租户已退出，不能登录。'
    case 'TENANT_EXPIRED': return '当前租户服务有效期已结束，不能登录。'
    case 'INVITATION_EXPIRED': return '邀请已过期，请联系租户管理员重新发送。'
    case 'INVITATION_USED':
    case 'INVITATION_REPLAYED': return '该邀请已使用，不能重复激活。'
    case 'INVITATION_INVALID': return '邀请链接无效，请核对后重试。'
    case 'PASSWORD_POLICY': return '密码不符合安全要求，请按规则重新设置。'
    case 'FORBIDDEN_ORIGIN': return '请求来源未获授权。'
    case 'SESSION_NOT_FOUND': return '该会话已不可用，请刷新列表。'
    case 'VALIDATION_ERROR': return '请检查输入后重试。'
    default: return error.message
  }
}
