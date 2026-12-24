import { validActivity, validNotification } from '@/shared/api/guards'
import { useMock } from '@/shared/config'
import { lazy, Suspense, useEffect, useState } from 'react'
import { ApiError, type Schema } from '@/shared/api'
import { api, LoginForm, logout, restoreSession, RoleNav, useUser } from '@/shared/auth'
import { CheckIn } from './CheckIn'
import { ActivityDetails } from './ActivityDetails'
import styles from './style.css?inline'
import { Demo } from './Demo'
import { Icon, time, Trace } from './ui'

const Console = lazy(() => import('@/shared/ConsoleEntry'))

type Activity = Schema['ActivityWithPlan']
type Notice = Schema['Notification']

function Schedule({ item, changed, participant, refreshVersion }: {
  item: Activity; changed: boolean; participant: boolean; refreshVersion: number
}) {
  const { activity, publishedPlan: plan } = item
  const start = time(activity.startAt)
  const end = time(activity.endAt)
  return <article className="ticket">
    <div className="poster">
      <span>已发布 · V{plan.version}</span>
      <h2>{activity.name}</h2>
      <p><Icon name="clock" />{start.slice(0, 16)} – {start.slice(0, 10) === end.slice(0, 10)
        ? time(activity.endAt, true) : end.slice(0, 16)}</p>
    </div>
    <div className="details">
      <div className="place"><Icon name="pin" /><div>
        <small>{changed ? '最新场地' : '活动场地'}</small><h3>{plan.venue.name}</h3>
      </div></div>
      {changed ? <div role="status" className="change"><Icon name="change" />
        <div><strong>场地已变更，请前往{plan.venue.name}</strong><p>{plan.announcement}</p></div>
      </div> : <p>{plan.announcement}</p>}
      {participant && <ActivityDetails activityId={activity.activityId} refreshVersion={refreshVersion} />}
      <footer>发布时间 · {time(plan.publishedAt)}（北京时间）</footer>
    </div>
  </article>
}

function Notification({ notice, item }: { notice: Notice; item?: Activity }) {
  const current = item?.publishedPlan.planVersionId === notice.planVersionId ? item.publishedPlan : null
  return <article className="notice">
    <span className="symbol"><Icon name="bell" /></span>
    <div><small>{item?.activity.name ?? notice.activityId} · {current ? 'V' + current.version : notice.planVersionId}</small>
      <h2>{notice.message}</h2>
      {current && <p>生效场地 · {current.venue.name}</p>}
      <time dateTime={notice.createdAt}>{time(notice.createdAt)}（北京时间）</time>
    </div>
  </article>
}

function routeActivity() {
  const match = /^\/portal\/activities\/([^/]+)\/check-in\/?$/.exec(location.pathname)
  if (!match) return null
  try { return decodeURIComponent(match[1]) } catch { return '' }
}

function Portal({ user, revision }: { user: Schema['SessionUser']; revision: number }) {
  const activityId = routeActivity()
  const inbox = location.pathname === '/portal/notifications'
  const [activities, setActivities] = useState<Activity[]>([])
  const [notices, setNotices] = useState<Notice[]>([])
  const [noticeActivity, setNoticeActivity] = useState('')
  const [changed, setChanged] = useState(new Set<string>())
  const [loading, setLoading] = useState(true)
  const [refresh, setRefresh] = useState(0)
  const [problem, setProblem] = useState<Error | null>(null)
  useEffect(() => {
    let active = true
    setLoading(true)
    setProblem(null)
    async function load() {
      const [plans, messages] = await Promise.allSettled([
        api.get('/activities'), activityId === null ? api.get('/me/notifications') : Promise.resolve({ items: [] }),
      ])
      if (!active) return
      let incomplete = false
      if (plans.status === 'fulfilled') {
        const rows = plans.value?.items
        const visible = Array.isArray(rows) ? rows.filter(validActivity) : []
        const missing = !Array.isArray(rows) || visible.length !== rows.length
        incomplete = missing && !visible.some(row => row.activity.activityId === activityId)
        const updates = new Set<string>()
        for (const { activity, publishedPlan } of visible) {
          const key = JSON.stringify(['venue', useMock, user.userId, activity.activityId])
          const previous = sessionStorage.getItem(key)
          const changedKey = key + '.changed'
          if (previous && previous !== publishedPlan.venue.venueId) {
            if (publishedPlan.version > 1) sessionStorage.setItem(changedKey, publishedPlan.planVersionId)
            else sessionStorage.removeItem(changedKey)
          }
          if (sessionStorage.getItem(changedKey) === publishedPlan.planVersionId) updates.add(activity.activityId)
          sessionStorage.setItem(key, publishedPlan.venue.venueId)
        }
        setChanged(updates)
        setActivities(visible)
      }
      if (messages.status === 'fulfilled') {
        const rows = messages.value?.items
        const visible = Array.isArray(rows) ? rows.filter(validNotification) : []
        incomplete ||= !Array.isArray(rows) || visible.length !== rows.length
        setNotices(visible)
      }
      if (plans.status === 'rejected') setProblem(plans.reason)
      else if (messages.status === 'rejected') setProblem(messages.reason)
      else if (incomplete) setProblem(new Error('响应不完整'))
      setLoading(false)
    }
    void load()
    return () => { active = false }
  }, [user, revision, refresh, activityId])

  const denied = problem instanceof ApiError && problem.status === 403
  const retry = () => setRefresh(value => value + 1)
  if (activityId !== null) {
    if (loading) return <p role="status">正在获取场地…</p>
    if (problem) return <section className="sheet" role="alert">
      <Icon name={denied ? 'lock' : 'warn'} />
      <h1>{denied ? '您无权查看此活动或签到' : '无法获取活动安排'}</h1>
      <Trace id={problem instanceof ApiError ? problem.requestId : undefined} />
      {!denied && <button className="primary" onClick={retry}>重新加载</button>}
      <a className="secondary" href="/portal">返回门户首页</a>
    </section>
    return <CheckIn activityId={activityId} activity={activities.find(a => a.activity.activityId === activityId)} />
  }
  const noticeIds = [...new Set(notices.map(notice => notice.activityId))]
  const selectedActivity = noticeIds.includes(noticeActivity) ? noticeActivity : ''
  const visibleNotices = selectedActivity
    ? notices.filter(notice => notice.activityId === selectedActivity)
    : notices
  return <>
    <div className="heading"><h1>{inbox ? '我的通知' : '我的活动'}</h1>
      <button onClick={retry} disabled={loading}><Icon name="refresh" />{loading ? '刷新中…' : '刷新最新安排'}</button>
    </div>
    {problem && <p role="alert">{denied ? '您无权查看此活动' : '部分安排未能更新，请重新刷新。'}
      {problem instanceof ApiError && <Trace id={problem.requestId} />}</p>}
    {!denied && inbox && noticeIds.length > 1 && <label>
      按活动筛选通知{' '}
      <select value={selectedActivity} onChange={event => setNoticeActivity(event.target.value)}>
        <option value="">全部活动</option>
        {noticeIds.map(id => <option key={id} value={id}>
          {activities.find(item => item.activity.activityId === id)?.activity.name ?? id}
        </option>)}
      </select>
    </label>}
    {!denied && <div aria-busy={loading}>
      {inbox ? visibleNotices.map(n => <Notification key={n.notificationId} notice={n}
        item={activities.find(a => a.activity.activityId === n.activityId)} />)
        : activities.map(item => <Schedule key={item.activity.activityId} item={item} participant={user.role === 'PARTICIPANT'}
          refreshVersion={refresh + revision}
          changed={changed.has(item.activity.activityId) || notices.some(n =>
            n.activityId === item.activity.activityId && n.planVersionId === item.publishedPlan.planVersionId &&
            /换场|场地已变更|地点改为|场地改为|场地变更/.test(n.message + item.publishedPlan.announcement))} />)}
      {!loading && !problem && !(inbox ? visibleNotices : activities).length &&
        <p className="empty">{inbox ? '暂无通知' : '暂无已发布的活动'}</p>}
      {!loading && !problem && refresh > 0 && <small role="status">已刷新最新安排</small>}
    </div>}
  </>
}

export function App() {
  const user = useUser()
  const showDemo = (useMock || import.meta.env.MODE === 'test') && !!window.__EVENTMIND_DEMO__
  const [restoring, setRestoring] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  async function restore() {
    setRestoring(true)
    setError('')
    try { await restoreSession() }
    catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) setError('暂时无法验证会话，请重试')
    } finally { setRestoring(false) }
  }
  useEffect(() => { void restore() }, [])
  const onConsole = /^\/console(?:\/|$)/.test(location.pathname)
  if (!restoring && user && onConsole && user.role !== 'PARTICIPANT') {
    return <Suspense fallback={<p role="status">正在加载指挥台…</p>}>
      <Console key={user.userId} user={user} onLogout={() => {
        void logout().catch(() => setError('本地已退出，服务端注销未确认'))
      }} />
    </Suspense>
  }
  return <>
    <style>{styles}</style>
    <header><div className="bar">
      <div className="brand"><span aria-hidden="true">✳</span>EventMind</div>
      {user && <><RoleNav role={user.role} />
        <button className="logout" onClick={async () => {
          try { await logout() } catch { setError('本地已退出，服务端注销未确认') }
        }}>退出登录</button></>}
    </div></header>
    <main>
      {error && <p role="alert">{error} <button onClick={restore}>重新验证</button></p>}
      {restoring ? <p role="status">正在验证会话…</p> : user
        ? onConsole ? <section className="sheet" role="alert">
          <h1>当前角色无权使用指挥台</h1><a href="/portal">返回门户</a>
        </section> : <Portal key={user.userId} user={user} revision={revision} />
        : <section className="sheet login">
          <h1>登录活动工作台</h1>
          <p>{showDemo ? 'MOCK 数据 · 使用 demo-participant 和任意虚构密码' : '请使用活动账号登录'}</p>
          <LoginForm />
        </section>}
    </main>
    {showDemo && <Demo refresh={() => setRevision(n => n + 1)} />}
  </>
}
