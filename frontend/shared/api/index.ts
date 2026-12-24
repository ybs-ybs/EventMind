import { apiBaseUrl } from '@/shared/config'
import type { components, paths } from './generated'
export type { components, paths, operations } from './generated'
export type Schema = components['schemas']

type Method = 'get' | 'post'
type Route<M extends Method> = {
  [P in keyof paths]: paths[P][M] extends object ? P : never
}[keyof paths]
type Args<T> = (T extends { parameters: { path: infer P } } ? { path: P } : { path?: never })
  & (T extends { requestBody: { content: { 'application/json': infer B } } }
    ? { body: B } : { body?: never })
type Json<T> = T extends { content: { 'application/json': infer J } } ? J : void
type Success<T> = T extends { responses: infer R } ? Json<R[keyof R & (200 | 201 | 202 | 204)]> : never

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: Schema['Error']['code'] | 'HTTP_ERROR',
    message: string,
    readonly requestId?: string,
    readonly details?: Schema['Error']['details'],
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export interface ClientOptions {
  token: () => string | null
  onUnauthorized: () => void
  baseUrl?: string
  transport?: typeof fetch
}

type WriteOptions = { idempotencyKey?: string, onResponse?: (response: Response) => void }

const checkInRoute = '/activities/{activityId}/check-ins'
export function createClient(options: ClientOptions) {
  const root = (options.baseUrl || apiBaseUrl).replace(/\/+$/, '')
  const base = root.endsWith('/api/v1') ? root : root + '/api/v1'

  async function send(method: Method, route: keyof paths, args: {
    path?: Record<string, string>, body?: unknown
  } & WriteOptions) {
    const url = base + route.replace(/\{(\w+)\}/g, (_, key) => {
      const value = args.path?.[key]
      if (!value || value === '.' || value === '..') throw new TypeError('无效路径参数 ' + key)
      return encodeURIComponent(value)
    })
    const headers = new Headers()
    const token = options.token()
    const authenticated = route !== '/auth/login' && route !== '/health'
    if (authenticated && token) headers.set('Authorization', 'Bearer ' + token)
    let body = args.body
    if (method === 'post' && route === checkInRoute) {
      body = { qrToken: (body as Schema['CheckInInput']).qrToken }
    } else if (method === 'post' && authenticated && route !== '/auth/logout' && args.idempotencyKey) {
      headers.set('Idempotency-Key', args.idempotencyKey)
    }
    if (body !== undefined) headers.set('Content-Type', 'application/json')
    const response = await (options.transport ?? fetch)(url, {
      method: method.toUpperCase(), headers, body: JSON.stringify(body),
    })
    // 旧请求迟到的 401 不应清除新会话。登录失败也不覆盖原签到链接。
    if (response.status === 401 && authenticated && token === options.token()) {
      options.onUnauthorized()
    }
    args.onResponse?.(response)
    if (response.status === 204) return
    if (response.ok) return response.json()
    const error: Partial<Schema['Error']> | null = await response.json().catch(() => null)
    throw new ApiError(response.status, error?.code ?? 'HTTP_ERROR',
      (typeof error?.message === 'string' && error.message) || '请求失败（HTTP ' + response.status + '）',
      response.headers.get('X-Request-Id') || (typeof error?.requestId === 'string' ? error.requestId : undefined), error?.details)
  }

  return {
    get<P extends Route<'get'>>(route: P, ...args: Record<string, never> extends Args<paths[P]['get']>
      ? [args?: Args<paths[P]['get']>] : [args: Args<paths[P]['get']>]) {
      return send('get', route, args[0] ?? {}) as Promise<Success<paths[P]['get']>>
    },
    post<P extends Route<'post'>>(route: P, args: Args<paths[P]['post']> & WriteOptions) {
      return send('post', route, args) as Promise<Success<paths[P]['post']>>
    },
  }
}
