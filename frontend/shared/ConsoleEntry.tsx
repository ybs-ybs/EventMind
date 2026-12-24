import { useMemo } from 'react'
import { ConsoleDashboard } from '../console/src/dashboard'
import { consoleClient, WriteKeys } from '../console/src/api'
import styles from '../console/src/styles.css?inline'
import type { Schema } from './api'
import { RoleNav, session } from './auth'
import { apiBaseUrl } from './config'

export default function ConsoleEntry({ user, onLogout }: {
  user: Schema['SessionUser']; onLogout: () => void
}) {
  const client = useMemo(() => {
    const base = new URL(apiBaseUrl.replace(/\/+$/, ''), location.origin).href
    return consoleClient(window.fetch.bind(window), () => session.getToken() ?? undefined,
      session.expire, base.endsWith('/api/v1') ? base : base + '/api/v1')
  }, [])
  const keys = useMemo(() => new WriteKeys(), [])
  return <>
    <style>{styles}</style>
    <header className="topbar"><div className="topbar-inner">
      <strong>EventMind</strong>
      <RoleNav role={user.role} />
      <button onClick={onLogout}>退出登录</button>
    </div></header>
    <main className="page"><ConsoleDashboard client={client} user={user} keys={keys} /></main>
  </>
}
