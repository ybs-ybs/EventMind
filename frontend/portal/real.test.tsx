import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { createClient } from '@/shared/api'
import { apiBaseUrl } from '@/shared/config'
import { App } from './App'

// 仅由 tests/e2e/test_fe2_portal.py 注入一次性候选和本机隔离服务地址。
const candidateId = process.env.FE2_TEST_CANDIDATE
afterEach(cleanup)
// jsdom 没有 Canvas。本场景验证真实 HTTP 与签到链接，二维码切换另有组件测试。
vi.mock('qrcode', () => ({ default: { toDataURL: async () => 'data:image/png;base64,dGVzdA==' } }))

it.skipIf(!candidateId)('真实审批发布后门户显示新地点和通知，重扫保留原回执', async () => {
  expect(apiBaseUrl).toMatch(/^http:\/\/127\.0\.0\.1:\d+\/api\/v1$/)
  const user = userEvent.setup()
  function visit(path: string) {
    cleanup()
    history.replaceState(null, '', path)
    render(<App />)
  }
  visit('/portal')
  await user.type(await screen.findByLabelText('账号'), 'demo-participant')
  await user.keyboard('{Tab}test-only{Enter}')
  await screen.findByText('主会场')
  expect(screen.queryByText(/MOCK 数据/)).toBeNull()

  let token: string | null = null
  const commander = createClient({ token: () => token, onUnauthorized: () => { token = null } })
  token = (await commander.post('/auth/login', {
    body: { username: 'demo-commander', password: 'test-only' },
  })).accessToken
  const approval = await commander.post('/activities/{activityId}/approvals', {
    path: { activityId: 'act-demo-01' },
    body: { candidateId: candidateId!, expectedPlanVersionId: 'plan-v1', decision: 'APPROVE' },
    idempotencyKey: 'COMMANDER:submitApproval:act-demo-01:01ARZ3NDEKTSV4RRFFQ69G5FAV',
  })
  expect(approval.publicationId).toBeTruthy()
  await user.click(screen.getByRole('button', { name: '刷新最新安排' }))
  await screen.findByText('场地已变更，请前往备用场地 B')
  visit('/portal/notifications')
  await screen.findByText('活动已换场，请前往备用场地 B')
  screen.getByText(/校园晚会（演示） · V2/)

  async function scan(title: string) {
    visit('/portal/activities/act-demo-01/check-in?token=demo-qr-act-demo-01')
    await user.click(await screen.findByRole('button', { name: '确认签到' }))
    await screen.findByRole('heading', { name: title })
    screen.getByText(/requestId · req-/)
    return screen.getAllByRole('definition').map(cell => cell.textContent)
  }
  const first = await scan('签到成功')
  expect(first).toEqual(['备用场地 B', expect.any(String), '2026-01-10 19:30:00'])
  expect(await scan('您已完成签到（重复扫码）')).toEqual(first)
  const settings = await commander.post('/activities/{activityId}/operations', {
    path: { activityId: 'act-demo-01' },
    body: { staffId: null, opensAt: '2026-01-10T11:00:00Z', closesAt: '2026-01-10T12:00:00Z', rotate: true },
    idempotencyKey: 'COMMANDER:configureOperations:act-demo-01:01ARZ3NDEKTSV4RRFFQ69G5FAX',
  })
  expect(settings.checkInPath).toBeTruthy()
  visit('/portal/activities/act-demo-01/check-in?token=demo-qr-act-demo-01')
  await user.click(await screen.findByRole('button', { name: '确认签到' }))
  await screen.findByRole('heading', { name: /二维码无效/ })
  visit(settings.checkInPath!)
  await user.click(await screen.findByRole('button', { name: '确认签到' }))
  await screen.findByRole('heading', { name: '您已完成签到（重复扫码）' })
  expect(screen.getAllByRole('definition').map(cell => cell.textContent)).toEqual(first)
  const lecture = await commander.post('/activities/{activityId}/operations', {
    path: { activityId: 'act-lecture' },
    body: { staffId: null, opensAt: '2026-01-10T11:00:00Z', closesAt: '2026-01-10T12:00:00Z', rotate: true },
    idempotencyKey: 'COMMANDER:configureOperations:act-lecture:01ARZ3NDEKTSV4RRFFQ69G5FAY',
  })
  expect(lecture.checkInPath).toBeTruthy()
  expect(settings.qrToken).toBeTruthy()
  visit('/portal/activities/act-lecture/check-in?token=' + encodeURIComponent(settings.qrToken!))
  await user.click(await screen.findByRole('button', { name: '确认签到' }))
  await screen.findByRole('heading', { name: /二维码无效/ })
  const beforeLecture = await commander.get('/activities/{activityId}/check-ins', {
    path: { activityId: 'act-lecture' },
  })
  expect(beforeLecture.count).toBe(0)

  visit(lecture.checkInPath!)
  await user.click(await screen.findByRole('button', { name: '确认签到' }))
  await screen.findByRole('heading', { name: '签到成功' })
  expect(screen.getAllByRole('definition')[1].textContent).not.toBe(first[1])
  visit('/portal')
  const evening = await screen.findByRole('heading', { name: '校园晚会（演示）' })
  const eveningCard = within(evening.closest('article')!)
  await user.click(eveningCard.getByText('查看签到回执与公告'))
  await eveningCard.findByText(text => text.includes('回执 ' + first[1]))
  await commander.post('/activities/{activityId}/announcements', {
    path: { activityId: 'act-demo-01' }, body: { message: '前往备用场地 B 签到', publish: true },
    idempotencyKey: 'COMMANDER:postAnnouncement:act-demo-01:01ARZ3NDEKTSV4RRFFQ69G5FAW',
  })
  await user.click(screen.getByRole('button', { name: '刷新最新安排' }))
  await screen.findByText('前往备用场地 B 签到')
  await screen.findByText(text => text.includes('回执 ' + first[1]))

  await user.click(screen.getByRole('button', { name: '退出登录' }))
  visit('/console')
  await user.type(await screen.findByLabelText('账号'), 'demo-commander')
  await user.keyboard('{Tab}test-only{Enter}')
  await screen.findByRole('heading', { name: '现场指挥台' })
  expect(location.pathname).toBe('/console')
  visit('/console')
  await screen.findByRole('heading', { name: '现场指挥台' })
  const activity = await screen.findByLabelText('切换活动')
  await user.selectOptions(activity, 'act-demo-01')
  await user.click(await screen.findByRole('button', { name: '现场配置与签到' }))
  expect((await screen.findByText(/人已签到/)).textContent).toMatch(/^1 人已签到/)
  screen.getByText(first[1]!)
  const link = await screen.findByRole('link', { name: '打开参与者签到链接' })
  expect(new URL(link.getAttribute('href')!).pathname + new URL(link.getAttribute('href')!).search)
    .toBe(settings.checkInPath)

  for (const [account, path, heading] of [
    ['demo-venue-manager', '/console/incidents', '异常事件'],
    ['demo-staff', '/console/tasks', '我的任务'],
  ]) {
    await user.click(screen.getByRole('button', { name: '退出登录' }))
    await screen.findByLabelText('账号')
    visit(path)
    await user.type(await screen.findByLabelText('账号'), account)
    await user.keyboard('{Tab}test-only{Enter}')
    await screen.findByRole('heading', { name: heading })
    expect(location.pathname).toBe(path)
    visit(path)
    await screen.findByRole('heading', { name: heading })
  }
})
