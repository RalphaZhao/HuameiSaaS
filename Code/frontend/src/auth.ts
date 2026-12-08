import { b3ErrorMessage } from './errors'

export type AuthDomain = 'platform' | 'tenant'

type AuthEpochStaleListener = (domain: AuthDomain) => void
let authEpochStaleListener: AuthEpochStaleListener | undefined

export function subscribeAuthEpochStale(listener: AuthEpochStaleListener): () => void {
  authEpochStaleListener = listener
  return () => {
    if (authEpochStaleListener === listener) authEpochStaleListener = undefined
  }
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
    const retryAfter = Number(response.headers.get('Retry-After'))
    const error = new ApiError(
      response.status,
      responseField(data, 'code'),
      responseField(data, 'message') ?? '请求失败，请稍后重试。',
      {
        requestId: responseField(data, 'requestId') ?? response.headers.get('X-Request-ID') ?? undefined,
        details: responseDetails(data),
        retryAfter: Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : undefined,
      },
    )
    if (error.status === 401 && error.code === 'AUTH_EPOCH_STALE') {
      authEpochStaleListener?.(path.startsWith('/tenant') ? 'tenant' : 'platform')
    }
    throw error
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>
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
  sessions: (signal?: AbortSignal) => request<{ items: Session[] }>('/sessions', undefined, signal),
  revoke: (id: string, reason: string) => request<void>('/sessions/' + encodeURIComponent(id) + '/revoke', { reason }),
  logout: () => request<void>('/logout', {}),
}

export function authError(error: unknown): string {
  if (!(error instanceof ApiError)) return '无法连接服务，请稍后重试。'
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