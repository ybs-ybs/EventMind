import type { Schema } from '@/shared/api'

// 每个标签页独立。刷新、角色导航和重新登录均保留发布状态与签到记录。
const prefix = 'eventmind.demo.'
const sessions = prefix + 'session.'
const published = prefix + 'published'
const receiptKey = (userId: string, activityId: string) =>
  prefix + 'receipt.' + JSON.stringify([userId, activityId])

export const demo = {
  get version() { return sessionStorage.getItem(published) === '2' ? 2 : 1 },
  publishV2() { sessionStorage.setItem(published, '2') },
  expireSession() {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith(sessions)) sessionStorage.removeItem(key)
    }
  },
  reset() {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith(prefix) && !key.startsWith(sessions)) sessionStorage.removeItem(key)
    }
  },
}

export function issue(user: Schema['SessionUser']) {
  const accessToken = 'mock-' + crypto.randomUUID()
  const expiresAt = new Date(Date.now() + 3600000).toISOString()
  sessionStorage.setItem(sessions + accessToken, JSON.stringify({ user, expiresAt }))
  return { user, accessToken, expiresAt }
}

function sessionKey(request: Request) {
  const auth = request.headers.get('Authorization')
  return auth?.startsWith('Bearer ') ? sessions + auth.slice(7) : sessions
}

export function revoke(request: Request) {
  sessionStorage.removeItem(sessionKey(request))
}

export function currentUser(request: Request): Schema['SessionUser'] | null {
  const raw = sessionStorage.getItem(sessionKey(request))
  if (!raw) return null
  const { user, expiresAt } = JSON.parse(raw)
  if (Date.parse(expiresAt) > Date.now()) return user
  revoke(request)
  return null
}

export function readReceipt(userId: string, activityId: string): Schema['CheckIn'] | null {
  const saved = sessionStorage.getItem(receiptKey(userId, activityId))
  return saved ? JSON.parse(saved) : null
}

export function record(userId: string, receipt: Schema['CheckIn']) {
  const saved = readReceipt(userId, receipt.activityId)
  if (saved) return saved
  sessionStorage.setItem(receiptKey(userId, receipt.activityId), JSON.stringify(receipt))
  return null
}
