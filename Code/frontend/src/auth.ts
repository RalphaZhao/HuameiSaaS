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

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string | undefined, message: string) {
    super(message)
  }
}

async function request<T>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch('/api/auth' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
  })
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null)
    const code = data && typeof data === 'object' && 'code' in data && typeof data.code === 'string'
      ? data.code : undefined
    throw new ApiError(response.status, code, '请求失败，请稍后重试。')
  }
  return response.status === 204 ? undefined as T : response.json()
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
  switch (error.code) {
    case 'INVALID_CREDENTIALS': return '账号或密码错误。'
    case 'LOGIN_RATE_LIMITED': return '尝试次数过多，请稍后再试。'
    case 'FORBIDDEN_ORIGIN': return '请求来源未获授权。'
    case 'SESSION_NOT_FOUND': return '该会话已不可用，请刷新列表。'
    case 'VALIDATION_ERROR': return '请检查输入后重试。'
    default: return error.message
  }
}
