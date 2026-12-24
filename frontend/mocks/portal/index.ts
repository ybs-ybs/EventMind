import { http, HttpResponse } from 'msw'
import spec from '../../../contracts/openapi.json'
import type { Schema } from '@/shared/api'
import { currentUser, demo, issue, readReceipt, record, revoke } from './state'

const paths = spec.paths
const login = paths['/auth/login'].post.responses[200].content['application/json'].examples.default.value
const plans = paths['/activities'].get.responses[200].content['application/json'].examples
const notifications = paths['/me/notifications'].get.responses[200].content['application/json'].examples.default.value
const check = paths['/activities/{activityId}/check-ins'].post.responses
const first = check[201].content['application/json'].examples.default.value
const duplicate = check[200].content['application/json'].examples.duplicate.value
const invalid = check[400].content['application/json'].examples.INVALID_REQUEST.value
const unauthorized = check[401].content['application/json'].examples.UNAUTHENTICATED.value
const forbidden = check[403].content['application/json'].examples.FORBIDDEN.value
const qrErrors = check[422].content['application/json'].examples
const base = '*/api/v1'

function reply(body: object | null, status = 200) {
  const requestId = 'mock-' + crypto.randomUUID()
  const headers = { 'X-Request-Id': requestId, 'X-EventMind-Source': 'mock' }
  if (body === null) return new HttpResponse(null, { status, headers })
  return HttpResponse.json(status >= 400 ? { ...body, requestId } : body, { status, headers })
}

export function missing() {
  return reply(check[404].content['application/json'].examples.NOT_FOUND.value, 404)
}

function validText(value: unknown, max: number) {
  return typeof value === 'string' && value.length > 0 && value.length <= max
}

export const portalHandlers = [
  http.get(base + '/health', () =>
    reply(paths['/health'].get.responses[200].content['application/json'].examples.ready.value)),
  http.post(base + '/auth/login', async ({ request }) => {
    const input = await request.json().catch(() => null)
    if (!input || typeof input !== 'object' || Object.keys(input).length !== 2 ||
        !('username' in input) || !('password' in input) ||
        !validText(input.username, 64) || !validText(input.password, 128)) return reply(invalid, 400)
    const name = String(input.username)
    const roles: Partial<Record<string, Schema['SessionUser']['role']>> = {
      'demo-commander': 'COMMANDER', 'demo-venue-manager': 'VENUE_MANAGER', 'demo-staff': 'STAFF',
    }
    const role = roles[name] ?? 'PARTICIPANT'
    const user: Schema['SessionUser'] = {
      ...login.user, role, userId: role === 'PARTICIPANT' ? 'participant-' + name : name,
      displayName: role === 'PARTICIPANT' ? '演示参与者' : name,
      activityIds: name === 'demo-forbidden' ? [] : login.user.activityIds,
    }
    return reply({ ...login, ...issue(user) })
  }),
  http.post(base + '/auth/logout', ({ request }) => {
    if (!currentUser(request)) return reply(unauthorized, 401)
    revoke(request)
    return reply(null, 204)
  }),
  http.get(base + '/me', ({ request }) => {
    const user = currentUser(request)
    return user ? reply(user) : reply(unauthorized, 401)
  }),
  http.get(base + '/activities', ({ request }) => {
    const user = currentUser(request)
    if (!user) return reply(unauthorized, 401)
    if (!user.activityIds.includes(first.activityId)) return reply(forbidden, 403)
    return reply(demo.version === 2 ? plans.afterApproval.value : plans.beforeApproval.value)
  }),
  http.get(base + '/me/notifications', ({ request }) => {
    const user = currentUser(request)
    if (!user) return reply(unauthorized, 401)
    if (!user.activityIds.includes(first.activityId)) return reply(forbidden, 403)
    return reply(demo.version === 2 ? notifications : { items: [] })
  }),
  http.get(base + '/activities/:activityId/check-ins/me', ({ request, params }) => {
    const user = currentUser(request)
    const activityId = String(params.activityId)
    if (!user) return reply(unauthorized, 401)
    if (user.role !== 'PARTICIPANT' || !user.activityIds.includes(activityId)) return reply(forbidden, 403)
    const saved = readReceipt(user.userId, activityId)
    return reply({ receipt: saved ? { ...saved, alreadyCheckedIn: true } : null })
  }),
  http.get(base + '/activities/:activityId/announcements', ({ request, params }) => {
    const user = currentUser(request)
    if (!user) return reply(unauthorized, 401)
    if (!['COMMANDER', 'PARTICIPANT'].includes(user.role) ||
        !user.activityIds.includes(String(params.activityId))) return reply(forbidden, 403)
    return reply({ items: [] })
  }),
  http.post(base + '/activities/:activityId/check-ins', async ({ request, params }) => {
    const user = currentUser(request)
    if (!user) return reply(unauthorized, 401)
    if (user.role !== 'PARTICIPANT' || !user.activityIds.includes(String(params.activityId)))
      return reply(forbidden, 403)
    const input = await request.json().catch(() => null)
    if (!input || typeof input !== 'object' || Object.keys(input).length !== 1 ||
        !('qrToken' in input) || !validText(input.qrToken, 512)) return reply(invalid, 400)
    if (input.qrToken === 'closed-qr') return reply(qrErrors.CHECK_IN_CLOSED.value, 422)
    if (input.qrToken !== 'demo-qr-' + first.activityId) return reply(qrErrors.INVALID_QR.value, 422)

    const receipt: Schema['CheckIn'] = { ...first, status: 'CHECKED_IN',
      checkInId: user.userId === 'participant-demo-participant' ? first.checkInId : 'chk-' + crypto.randomUUID() }
    const saved = record(user.userId, receipt)
    return saved ? reply({ ...duplicate, ...saved, alreadyCheckedIn: true }) : reply(receipt, 201)
  }),
]
