import { AlertTriangle, ChevronRight, Plus, RefreshCw } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { requireData, type ConsoleClient, type Schema, type WriteKeys } from './api';
import { currentLocalTime, Empty, Failure, formatDate, localIncidentTime, risk } from './ui';

export function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  return <dialog ref={dialog} aria-label={title} onCancel={(event) => { event.preventDefault(); close(); }}>
    <h2>{title}</h2>{children}
  </dialog>;
}

type IncidentOrder = 'risk' | 'time';
const riskPriority: Record<Schema['Incident']['riskSeverity'], number> = {
  HIGH: 3, MEDIUM: 2, LOW: 1, UNKNOWN: 0,
};

export function sortIncidents(items: Schema['Incident'][], order: IncidentOrder) {
  return [...items].sort((left, right) => {
    const priority = order === 'risk' ? riskPriority[right.riskSeverity] - riskPriority[left.riskSeverity] : 0;
    return priority || Date.parse(right.reportedAt) - Date.parse(left.reportedAt)
      || left.incidentId.localeCompare(right.incidentId);
  });
}

interface IncidentProps {
  items: Schema['Incident'][];
  order: IncidentOrder;
  changeOrder: (order: IncidentOrder) => void;
  selectedId: string;
  choose: (id: string) => void;
  refresh: () => void;
  error: unknown;
  loading: boolean;
  client: ConsoleClient;
  keys: WriteKeys;
  item: Schema['ActivityWithPlan'];
  user: Schema['SessionUser'];
}

export function Incidents(props: IncidentProps) {
  const { items, order, changeOrder, selectedId, choose, refresh, error, loading, user } = props;
  const [report, setReport] = useState(false);
  return <section id="incidents" className="panel" aria-labelledby="incidents-title">
    <div className="panel-heading"><div><span className="section-icon amber"><AlertTriangle size={19} /></span>
      <div><h2 id="incidents-title">异常事件</h2><p>{items.length} 条记录</p></div></div>
      <div className="actions"><button className="icon-button" type="button" onClick={refresh} disabled={loading} aria-label="刷新异常列表"><RefreshCw size={17} /></button>
      {user.role === 'VENUE_MANAGER' && <button type="button" className="primary" onClick={() => setReport(true)}><Plus size={17} /> 上报故障</button>}</div>
    </div>
    <div className="panel-body">
      {error != null && <Failure error={error} />}
      {loading && !items.length && <Empty>正在读取异常记录…</Empty>}
      {!loading && error == null && !items.length && <Empty>当前活动暂无异常记录</Empty>}
      {items.length > 0 && <div className="incident-order">
        <select aria-label="异常排序" value={order}
          onChange={(event) => changeOrder(event.target.value === 'time' ? 'time' : 'risk')}>
          <option value="risk">按风险等级</option>
          <option value="time">按上报时间</option>
        </select>
        <p className="meta">{order === 'risk' ? '高 → 中 → 低 → 未定级，同级最新上报优先' : '最新上报优先'}</p>
      </div>}
      {items.length > 0 && <ul className="incident-list">{items.map((entry) => {
        const taskException = entry.type === 'TASK_EXCEPTION';
        // A generic task exception does not change venue availability.
        const tags = taskException ? entry.riskTags.filter((tag) => tag !== '场地停用') : entry.riskTags;
        return <li key={entry.incidentId}>
          <button className="incident" type="button" aria-pressed={selectedId === entry.incidentId} onClick={() => choose(entry.incidentId)}>
            <span className="incident-body"><span className="incident-title">{entry.description}</span>
              <span className="meta">发生 {formatDate(entry.occurredAt)} · 上报 {formatDate(entry.reportedAt)} · {entry.venueId}</span>
              <span className="meta">{taskException ? '任务异常' : '场地故障'} · 上报人 {entry.reportedBy}{entry.taskId && ` · 任务 ${entry.taskId}`}</span>
              {tags.length > 0 && <span className="risk-tags">{tags.map((tag) => <span key={tag}>{tag}</span>)}</span>}
            </span><span className={`pill risk-${entry.riskSeverity.toLowerCase()}`}>{risk[entry.riskSeverity]}</span><ChevronRight size={17} />
          </button>
        </li>;
      })}</ul>}
    </div>
    {report && <IncidentReport {...props} close={() => setReport(false)} />}
  </section>;
}

function IncidentReport({ client, keys, item, user, choose, refresh, close }: IncidentProps & { close: () => void }) {
  const [description, setDescription] = useState('');
  const [occurred, setOccurred] = useState(currentLocalTime);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>();

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending || !description.trim()) return;
    setPending(true);
    setError(undefined);
    try {
      const activityId = item.activity.activityId;
      const body = { description: description.trim(), occurredAt: localIncidentTime(occurred) };
      const write = keys.headers(user.role, 'reportVenueIncident', activityId, body);
      const result = requireData(await client.POST('/activities/{activityId}/incidents', {
        params: { path: { activityId }, header: write.headers }, body,
      }));
      write.complete();
      choose(result.incidentId);
      refresh();
      close();
    } catch (problem) { setError(problem); }
    finally { setPending(false); }
  }

  return <Dialog title="上报主会场故障" close={() => { if (!pending) close(); }}>
    <p>上报后，后台会将当前会场「{item.publishedPlan.venue.name}」标记为不可用。</p>
    <form onSubmit={submit} className="form">
      <label>故障说明<textarea autoFocus value={description} onChange={(event) => setDescription(event.target.value)} required maxLength={500} rows={3} /></label>
      <label>发生时间 · 北京时间<input value={occurred} onChange={(event) => setOccurred(event.target.value)} type="datetime-local" required /></label>
      {error != null && <Failure error={error} />}
      <div className="actions modal-actions"><button type="button" disabled={pending} onClick={close}>取消</button>
        <button className="primary" disabled={pending || !description.trim()} type="submit">{pending ? '提交中…' : '提交故障'}</button></div>
    </form>
  </Dialog>;
}
