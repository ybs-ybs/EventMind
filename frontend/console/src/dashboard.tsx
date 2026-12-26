import { Activity, Radio, RefreshCw } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import type { Scenario } from '../../mocks/console/scenarios';
import { requireData, type ConsoleClient, type Schema, type WriteKeys } from './api';
import { Incidents, sortIncidents } from './incidents';
import { Planning } from './planning';
import { Tasks } from './tasks';
import { Empty, Failure, Summary } from './ui';
import { useHistory } from './field-common';
import { FieldTasks } from './field-tasks';
import { FieldNotices, FieldSettings } from './field-settings';
import { FieldHistory } from './field-history';
import { ActivityDrafts } from './activity-drafts';

export function ConsoleDashboard({ client, user, keys, scenario }: {
  client: ConsoleClient; user: Schema['SessionUser']; keys: WriteKeys; scenario?: Scenario;
}) {
  const [items, setItems] = useState<Schema['ActivityWithPlan'][]>([]);
  const [chosen, setChosen] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>();
  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(undefined);
    try {
      const result = requireData(await client.GET('/activities', { signal }));
      if (!signal?.aborted) setItems(result.items);
    } catch (problem) { if (!signal?.aborted) setError(problem); }
    finally { if (!signal?.aborted) setLoading(false); }
  }, [client]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const item = items.find(({ activity }) => activity.activityId === chosen) ?? items[0];
  return <>
    <div className="page-title"><div><div className="title-context"><Radio size={15} /> 现场运营</div><h1>现场指挥台</h1></div>
      <div className="actions page-actions">{scenario && <span className="pill pill-demo"><span className="dot" /> 模拟数据</span>}
        {item && <label className="field activity-select"><span className="sr-only">切换活动</span>
          <select value={item.activity.activityId} onChange={(event) => setChosen(event.target.value)}>
            {items.map(({ activity }) => <option key={activity.activityId} value={activity.activityId}>{activity.name}</option>)}
          </select></label>}
        <button type="button" className="icon-button" aria-label="刷新活动" disabled={loading} onClick={() => void load()}><RefreshCw size={17} /></button>
      </div>
    </div>
    {error != null && <Failure error={error} />}
    {item ? <><Summary item={item} />{user.role === 'STAFF'
      ? <Tasks key={item.activity.activityId} item={item} client={client} user={user} keys={keys} />
      : <Workspace key={item.activity.activityId} item={item} client={client} user={user} keys={keys} refreshActivities={load} scenario={scenario} />}</> :
      error == null && <section className="panel"><Empty>{loading ? '正在读取授权活动…' : '当前账号没有可访问的活动。'}</Empty></section>}
  </>;
}

function Workspace({ item, client, user, keys, refreshActivities, scenario }: {
  item: Schema['ActivityWithPlan']; client: ConsoleClient; user: Schema['SessionUser']; keys: WriteKeys;
  refreshActivities: () => Promise<void>; scenario?: Scenario;
}) {
  const canView = user.role === 'COMMANDER' || user.role === 'VENUE_MANAGER';
  const [items, setItems] = useState<Schema['Incident'][]>([]);
  const [order, setOrder] = useState<'risk' | 'time'>('risk');
  const [selected, setSelected] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>();
  const [reload, setReload] = useState(0);
  const refresh = useCallback(() => setReload((count) => count + 1), []);
  const activityId = item.activity.activityId;
  const commander = user.role === 'COMMANDER';
  const history = useHistory(client, activityId, commander);
  const [page, setPage] = useState('planning');
  const scope = { item, client, user, keys };
  const pages: [string, string][] = [
    ['planning', '换场规划'], ['tasks', '任务与替补'], ['settings', '现场配置与签到'],
    ['notices', '公告与投递'], ['history', '历史追溯'],
  ];
  if (scenario) pages.push(['drafts', '活动策划演练']);

  useEffect(() => {
    if (!canView) return;
    const controller = new AbortController();
    setLoading(true);
    setError(undefined);
    client.GET('/activities/{activityId}/incidents', { params: { path: { activityId } }, signal: controller.signal })
      .then(requireData).then((result) => { if (!controller.signal.aborted) setItems(result.items); })
      .catch((problem: unknown) => { if (!controller.signal.aborted) setError(problem); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [activityId, canView, client, reload]);

  const ordered = sortIncidents(items, order);
  const incident = ordered.find((entry) => entry.incidentId === selected) ?? ordered[0];
  function changeOrder(next: typeof order) {
    if (incident) setSelected(incident.incidentId);
    setOrder(next);
  }

  if (!canView) return <section className="panel"><Empty><Activity size={19} /> 当前角色无权使用异常与规划工作台。</Empty></section>;

  return <>
    {commander && <nav className="field-nav" aria-label="指挥台功能">
      {pages.map(([id, label]) => <button key={id} type="button" aria-pressed={page === id} onClick={() => setPage(id)}>{label}</button>)}
    </nav>}
    <div hidden={page !== 'planning'}>
      <div className="workspace">
        <Incidents items={ordered} order={order} changeOrder={changeOrder}
          selectedId={incident?.incidentId ?? ''} choose={setSelected} refresh={refresh}
          error={error} loading={loading} client={client} item={item} user={user} keys={keys} />
        <Planning client={client} item={item} user={user} keys={keys} incident={incident} mock={Boolean(scenario)}
          defaultReject={scenario === 'reject'} refreshActivities={refreshActivities} refreshIncidents={refresh}
          history={history.data} historyError={history.error} refreshHistory={history.refresh} />
      </div>
    </div>
    {page === 'tasks' && <>
      {history.error != null && <Failure error={history.error} />}
      <FieldTasks scope={scope} history={history.data} refreshHistory={history.refresh} refreshActivity={refreshActivities} />
    </>}
    {page === 'settings' && <FieldSettings scope={scope} refreshHistory={history.refresh} />}
    {page === 'notices' && <FieldNotices scope={scope} refreshHistory={history.refresh} />}
    {page === 'history' && <FieldHistory history={history.data} loading={history.loading} error={history.error} refresh={history.refresh} />}
    {page === 'drafts' && scenario && <ActivityDrafts occupied={item} />}
  </>;
}
