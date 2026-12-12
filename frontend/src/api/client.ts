import { backendService } from '../stores/backendService'

export class ApiError extends Error {
  constructor(public readonly status: number, message: string, public readonly code?: string,
    public readonly globallyNotified = false,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export const SERVICE_REQUEST_TIMEOUT_EVENT = 'eeg:service-request-timeout'
export const SERVICE_REQUEST_TIMEOUT_MESSAGE = '服务请求超时'
export const SERVICE_REQUEST_BLOCKED_EVENT = 'eeg:service-request-blocked'

const DATABASE_ERROR_MESSAGES = new Map([
  ['database_busy', '数据库正忙，请稍后重试。'],
  ['database_timeout', '数据库连接等待超时，请稍后重试。'],
  ['database_unavailable', '数据库暂不可用，请联系管理员。'],
  ['database_storage_full', '存储空间不足，请联系管理员。'],
  ['database_error', '数据处理失败，请联系管理员。'],
])

export class ApiTimeoutError extends ApiError {
  constructor(message: string = SERVICE_REQUEST_TIMEOUT_MESSAGE) {
    super(0, message, undefined, true)
    this.name = 'ApiTimeoutError'
  }
}

export async function withRequestTimeout<T>(
  operation: (signal: RequestInit['signal']) => Promise<T>,
  { signal: callerSignal, timeoutMs = 10_000, timeoutMessage }:
    Pick<RequestInit, 'signal'> & { timeoutMs?: number | null; timeoutMessage?: string } = {},
): Promise<T> {
  const timeout = timeoutMs === null ? null : AbortSignal.timeout(timeoutMs)
  const signal = timeout && callerSignal ? AbortSignal.any([callerSignal, timeout]) : timeout ?? callerSignal
  try {
    return await operation(signal)
  } catch (error) {
    if (!timeout?.aborted || signal?.reason !== timeout.reason) throw error
    const failure = new ApiTimeoutError(timeoutMessage)
    window.dispatchEvent(new CustomEvent(SERVICE_REQUEST_TIMEOUT_EVENT, { detail: failure.message }))
    throw failure
  }
}

let sessionGeneration = 0

export function getSessionGeneration(): number {
  return sessionGeneration
}

export function isSessionGenerationCurrent(generation: number): boolean {
  return generation === sessionGeneration
}

export async function request<T>(
  path: string,
  { notifySessionExpiry = true, notifyServiceUnavailable = true, timeoutMs, decode, ...options }:
    RequestInit & { notifySessionExpiry?: boolean; notifyServiceUnavailable?: boolean;
      timeoutMs?: number | null; decode?: (response: Response) => Promise<T> } = {},
): Promise<T> {
  if (path !== '/health' && !backendService.ready.value) {
    const globallyNotified = notifyServiceUnavailable && backendService.state.value.status === 'failed'
    if (globallyNotified) {
      window.dispatchEvent(new Event(SERVICE_REQUEST_BLOCKED_EVENT))
    }
    throw new ApiError(0, '本地服务未连接，请重新打开工作站后再操作。', undefined, globallyNotified)
  }
  const requestSession = sessionGeneration
  const readOnly = ['GET', 'HEAD', 'OPTIONS'].includes((options.method || 'GET').toUpperCase())
  return withRequestTimeout(async signal => {
    let response: Response
    try {
      response = await fetch(`/api${path}`, {
        ...options,
        credentials: 'same-origin',
        cache: 'no-store',
        signal,
        headers: {
          'X-EEG-Client': 'desktop',
          ...(options.body ? { 'Content-Type': 'application/json' } : {}),
          ...options.headers,
        },
      })
    } catch {
      throw new ApiError(0, readOnly ? '服务请求失败，请重试。' : '服务请求失败，操作结果未确认，请检查数据后再重试。')
    }
    if (!response.ok) {
      const expired = notifySessionExpiry && response.status === 401 && requestSession === sessionGeneration && !['/auth/login', '/auth/change-password', '/auth/admin-change-password'].includes(path)
      if (expired) {
        window.dispatchEvent(new Event('eeg:session-expired'))
      }
      const payload = await response.json().catch(() => null)
      const code = typeof payload?.code === 'string' ? payload.code : undefined
      const databaseMessage = DATABASE_ERROR_MESSAGES.get(code ?? '')
      const message = response.status >= 500
        ? databaseMessage ?? '本地服务暂不可用，请检查服务状态后重试。'
        : typeof payload?.detail === 'string' ? payload.detail : '请求未能完成，请检查输入后重试。'
      throw new ApiError(response.status, message, code, expired)
    }
    if (path === '/auth/login') {
      sessionGeneration++
      window.dispatchEvent(new Event('eeg:session-authenticated'))
    }
    if (response.status === 204 || options.method === 'HEAD') return undefined as T
    return decode ? decode(response) : response.json() as Promise<T>
  }, {
    signal: options.signal,
    timeoutMs,
    timeoutMessage: readOnly || path === '/auth/login' ? undefined : `${SERVICE_REQUEST_TIMEOUT_MESSAGE}，操作结果未确认，请检查数据后再重试。`,
  })
}
