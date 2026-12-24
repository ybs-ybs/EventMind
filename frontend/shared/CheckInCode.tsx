import { useEffect, useState } from 'react'
import QRCode from 'qrcode'

function checkInUrl(path: string, activityId: string) {
  const expected = '/portal/activities/' + encodeURIComponent(activityId) + '/check-in'
  if (!path.startsWith(expected + '?')) return null
  const url = new URL(path, window.location.origin)
  return url.origin === window.location.origin && url.pathname === expected &&
    url.searchParams.get('token') ? url.href : null
}

export function CheckInCode({ path, activityId }: { path: string; activityId: string }) {
  const url = checkInUrl(path, activityId)
  const [code, setCode] = useState<{ url: string; image: string | null }>()

  useEffect(() => {
    if (!url) return
    let active = true
    QRCode.toDataURL(url, { width: 240, margin: 4 }).then(
      image => { if (active) setCode({ url, image }) },
      () => { if (active) setCode({ url, image: null }) },
    )
    return () => { active = false }
  }, [url])

  if (!url) return <p role="alert">签到链接格式不正确，请刷新现场配置。</p>
  return <div>
    {code?.url === url && (code.image
      ? <img width={240} height={240} alt="当前活动签到二维码" src={code.image} />
      : <p role="status">二维码生成失败，可打开下方签到链接。</p>)}
    <p><a href={url}>打开参与者签到链接</a></p>
  </div>
}
