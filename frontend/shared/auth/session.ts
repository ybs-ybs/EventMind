import { createClient, type Schema } from '@/shared/api'
import { text, validUser } from '@/shared/api/guards'
import { useMock } from '@/shared/config'

const prefix = useMock ? 'eventmind.mock.' : 'eventmind.'
const tokenKey = prefix + 'accessToken'
const returnKey = prefix + 'returnTo'

export function roleHome(role: Schema['SessionUser']['role']) {
  if (role === 'VENUE_MANAGER') return '/console/incidents'
  if (role === 'STAFF') return '/console/tasks'
  return role === 'COMMANDER' ? '/console' : '/portal'
}

export function createSession(transport?: typeof fetch) {
  const storage = window.sessionStorage
  const token = () => storage.getItem(tokenKey)
  let user: Schema['SessionUser'] | null = null
  const listeners = new Set<() => void>()
  function publish(value: typeof user) {
    user = value
    listeners.forEach(listener => listener())
  }
  function clear() {
    storage.removeItem(tokenKey)
    publish(null)
  }
  function expire() {
    const { pathname, search, hash } = window.location
    if (pathname !== '/login') {
      storage.setItem(returnKey, pathname + search + hash)
      history.replaceState(null, '', '/login')
    }
    clear()
  }
  const api = createClient({ token, onUnauthorized: expire, transport })
  return {
    api,
    getToken: token,
    expire,
    getUser: () => user,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    async login(body: Schema['LoginInput']) {
      const session = await api.post('/auth/login', { body })
      if (!text(session?.accessToken) || session.tokenType !== 'Bearer' || !validUser(session.user))
        throw new Error('登录响应不完整，请重新登录')
      storage.setItem(tokenKey, session.accessToken)
      const target = storage.getItem(returnKey)
      storage.removeItem(returnKey)
      if (target && /^\/(?![/\\])/.test(target)) history.replaceState(null, '', target)
      else if (location.pathname === '/login' || location.pathname === '/')
        history.replaceState(null, '', roleHome(session.user.role))
      publish(session.user)
      return session.user
    },
    async logout() {
      try {
        await api.post('/auth/logout', {})
      } finally {
        storage.removeItem(returnKey)
        history.replaceState(null, '', '/login')
        clear()
      }
    },
    async restoreSession() {
      const saved = token()
      if (!saved) {
        if (/^\/(portal|console)(?:\/|$)/.test(location.pathname)) expire()
        else clear()
        return null
      }
      const current = await api.get('/me')
      if (saved === token()) {
        if (!validUser(current)) {
          expire()
          throw new Error('身份信息不完整')
        }
        publish(current)
      }
      return user
    },
  }
}

export const session = createSession()
export const { api, login, logout, restoreSession } = session
