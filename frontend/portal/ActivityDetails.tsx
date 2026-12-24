import { useEffect, useState } from 'react'
import { ApiError, type Schema } from '@/shared/api'
import { text, validReceipt } from '@/shared/api/guards'
import { api } from '@/shared/auth'
import { time, Trace } from './ui'

type ActivityDetailsProps = { activityId: string; refreshVersion: number }

function ActivityRecords({ activityId, refreshVersion }: ActivityDetailsProps) {
  const [receipt, setReceipt] = useState<Schema['CheckIn'] | null>()
  const [announcements, setAnnouncements] = useState<Schema['OperationEntry'][]>([])
  const [problem, setProblem] = useState<Error>()
  const [loading, setLoading] = useState(true)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    const path = { activityId }
    setLoading(true)
    setProblem(undefined)
    async function load() {
      const [checkIn, notices] = await Promise.allSettled([
        api.get('/activities/{activityId}/check-ins/me', { path }),
        api.get('/activities/{activityId}/announcements', { path }),
      ])
      if (!active) return
      const record = checkIn.status === 'fulfilled' ? checkIn.value?.receipt : undefined
      const receiptValid = record === null || !!record && validReceipt(record, activityId, 200)
      const rows = notices.status === 'fulfilled' ? notices.value?.items : undefined
      setReceipt(receiptValid ? record : undefined)
      setAnnouncements(Array.isArray(rows) ? rows.filter(row => row?.kind === 'ANNOUNCEMENT' &&
        text(row.entryId) && text(row.createdAt) && text(row.details?.message)) : [])
      if (checkIn.status === 'rejected') setProblem(checkIn.reason)
      else if (notices.status === 'rejected') setProblem(notices.reason)
      else if (!receiptValid || !Array.isArray(rows)) setProblem(new Error('活动详情响应不完整'))
      setLoading(false)
    }
    void load()
    return () => { active = false }
  }, [activityId, attempt, refreshVersion])

  if (loading) return <p role="status">正在读取活动详情…</p>
  return <>
    <h4>我的签到</h4>
    {receipt === null && <p>尚未签到</p>}
    {receipt && <p>已签到 · 回执 {receipt.checkInId} · {time(receipt.checkedInAt)}</p>}
    <h4>活动公告</h4>
    {announcements.map(item => <p key={item.entryId}>{item.details.message}</p>)}
    {!problem && announcements.length === 0 && <p>暂无已发布公告</p>}
    {problem && <div role="alert">部分活动详情加载失败。
      {problem instanceof ApiError && <Trace id={problem.requestId} />}
      <button type="button" onClick={() => setAttempt(value => value + 1)}>重试活动详情</button>
    </div>}
  </>
}

export function ActivityDetails({ activityId, refreshVersion }: ActivityDetailsProps) {
  const [open, setOpen] = useState(false)
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>查看签到回执与公告</summary>
    {open && <ActivityRecords activityId={activityId} refreshVersion={refreshVersion} />}
  </details>
}
