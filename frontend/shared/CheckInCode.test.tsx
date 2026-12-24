import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import QRCode from 'qrcode'
import { CheckInCode } from './CheckInCode'

vi.mock('qrcode', () => ({
  default: { toDataURL: vi.fn(async () => 'data:image/png;base64,dGVzdA==') },
}))

it('将当前活动的同源签到链接编码，轮换后使用新凭据', async () => {
  const path = '/portal/activities/act-demo-01/check-in?token='
  const view = render(<CheckInCode activityId="act-demo-01" path={path + 'old'} />)
  await screen.findByRole('img', { name: '当前活动签到二维码' })
  expect(QRCode.toDataURL).toHaveBeenLastCalledWith(location.origin + path + 'old', expect.any(Object))

  view.rerender(<CheckInCode activityId="act-demo-01" path={path + 'new'} />)
  expect(screen.queryByRole('img')).toBeNull()
  await screen.findByRole('img')
  expect(QRCode.toDataURL).toHaveBeenLastCalledWith(location.origin + path + 'new', expect.any(Object))

  view.rerender(<CheckInCode activityId="act-demo-02" path={path + 'new'} />)
  expect(screen.queryByRole('link')).toBeNull()
  screen.getByRole('alert')
})
