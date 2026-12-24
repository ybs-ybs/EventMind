import { useCallback, useState } from 'react';
import { CheckInCode } from '../../shared/CheckInCode';
import { requireData, type Schema } from './api';
import { Failure, formatDate, localIncidentTime } from './ui';
import {
  type ActivityScope, FormDialog, formText, LoadState, Panel, record, Reload, text, useResource, writeActivity,
} from './field-common';

const beijingField = (iso: string) => new Date(Date.parse(iso) + 8 * 60 * 60 * 1000).toISOString().slice(0, 19);

export function FieldSettings({ scope, refreshHistory }: { scope: ActivityScope; refreshHistory: () => void }) {
  const { client, item } = scope;
  const activityId = item.activity.activityId;
  const path = { activityId };
  const [editing, setEditing] = useState<Schema['Operations']>();
  const [notice, setNotice] = useState('');
  const readSettings = useCallback(async (signal: AbortSignal) => requireData(await client.GET(
    '/activities/{activityId}/operations', { params: { path: { activityId } }, signal },
  )), [activityId, client]);
  const readAttendance = useCallback(async (signal: AbortSignal) => requireData(await client.GET(
    '/activities/{activityId}/check-ins', { params: { path: { activityId } }, signal },
  )), [activityId, client]);
  const settings = useResource(readSettings);
  const attendance = useResource(readAttendance);

  async function save(form: FormData) {
    const opens = formText(form, 'opensAt');
    const closes = formText(form, 'closesAt');
    const body = {
      staffId: formText(form, 'staffId') || null,
      opensAt: editing && opens === beijingField(editing.opensAt) ? editing.opensAt : localIncidentTime(opens),
      closesAt: editing && closes === beijingField(editing.closesAt) ? editing.closesAt : localIncidentTime(closes),
      rotate: form.has('rotate'),
    } satisfies Schema['configureOperationsInput'];
    if (Date.parse(body.opensAt) >= Date.parse(body.closesAt)) throw new Error('签到结束时间必须晚于开始时间。');
    if (body.staffId && !editing?.staffIds.includes(body.staffId)) throw new Error('请选择此活动可用的工作人员。');
    await writeActivity(scope, 'configureOperations', body, async (header) => requireData(await client.POST(
      '/activities/{activityId}/operations', { params: { path, header }, body },
    )));
    setNotice(body.rotate ? '现场配置已保存，签到链接已更新。' : '现场配置已保存。');
    settings.refresh();
    attendance.refresh();
    refreshHistory();
  }

  return <div className="stack">
    <Panel title="现场配置" intro="按活动管理引导员和签到窗口" action={<div className="actions field-actions">
      <Reload busy={settings.loading} refresh={settings.refresh} label="刷新现场配置" />
      <button type="button" className="primary" disabled={!settings.data || settings.loading || settings.error != null}
        onClick={() => setEditing(settings.data)}>编辑配置</button>
    </div>}>
      {notice && <p className="result" role="status">{notice}</p>}
      {(!settings.data || settings.error != null) && <LoadState loading={settings.loading} error={settings.error} empty="暂无现场配置。" />}
      {settings.data && <dl className="field-facts">
        <div><dt>引导员</dt><dd>{settings.data.staffId ?? '尚未指定'}</dd></div>
        <div><dt>签到窗口（北京时间）</dt><dd>{formatDate(settings.data.opensAt)} 至 {formatDate(settings.data.closesAt)}</dd></div>
        <div><dt>参与者门户的签到路径</dt><dd>{settings.data.checkInPath ? <code>{settings.data.checkInPath}</code> : '保存配置后生成'}</dd></div>
      </dl>}
      {!settings.loading && settings.error == null && settings.data?.checkInPath &&
        /^\/console(?:\/|$)/.test(location.pathname) &&
        <CheckInCode path={settings.data.checkInPath} activityId={activityId} />}
    </Panel>
    <Panel title="签到统计" action={<Reload busy={attendance.loading} refresh={attendance.refresh} label="刷新签到统计" />}>
      {(!attendance.data || attendance.error != null) && <LoadState loading={attendance.loading} error={attendance.error} empty="暂无签到统计。" />}
      {attendance.data && <>
        <p><strong>{attendance.data.count}</strong> 人已签到 · 预计 {item.activity.expectedAttendees} 人</p>
        {attendance.data.items.length > 0 && <div className="table-scroll" tabIndex={0} role="region" aria-label="签到回执列表">
          <table className="field-table"><thead><tr><th>参与者</th><th>回执</th><th>签到时间</th></tr></thead>
            <tbody>{attendance.data.items.map((receipt) => <tr key={receipt.checkInId}>
              <td>{receipt.participantId}</td><td><code>{receipt.checkInId}</code></td><td>{formatDate(receipt.checkedInAt)}</td>
            </tr>)}</tbody></table>
        </div>}
      </>}
    </Panel>
    {editing && <FormDialog title="编辑现场配置" close={() => setEditing(undefined)} submitLabel="保存配置" save={save}>
      <label>引导员<select name="staffId" defaultValue={editing.staffIds.includes(editing.staffId ?? '') ? editing.staffId ?? '' : ''}>
        <option value="">沿用当前设置</option>{editing.staffIds.map((staff) => <option key={staff}>{staff}</option>)}
      </select></label>
      <label>开放签到（北京时间）<input type="datetime-local" name="opensAt" step="1" required defaultValue={beijingField(editing.opensAt)} /></label>
      <label>截止签到（北京时间）<input type="datetime-local" name="closesAt" step="1" required defaultValue={beijingField(editing.closesAt)} /></label>
      <label className="field-checkbox"><input type="checkbox" name="rotate" /> 换发签到码，旧链接将失效</label>
    </FormDialog>}
  </div>;
}

export function FieldNotices({ scope, refreshHistory }: { scope: ActivityScope; refreshHistory: () => void }) {
  const { client, item } = scope;
  const activityId = item.activity.activityId;
  const path = { activityId };
  const [announcement, setAnnouncement] = useState<Schema['OperationEntry'] | 'new'>();
  const [filter, setFilter] = useState<Schema['Delivery']['status'] | ''>('');
  const [retry, setRetry] = useState<Schema['Delivery']>();
  const [notice, setNotice] = useState('');

  const readAnnouncements = useCallback(async (signal: AbortSignal) => requireData(await client.GET(
    '/activities/{activityId}/announcements', { params: { path: { activityId } }, signal },
  )), [activityId, client]);
  const readDeliveries = useCallback(async (signal: AbortSignal) => requireData(await client.GET(
    '/activities/{activityId}/deliveries', { params: { path: { activityId }, query: filter ? { status: filter } : undefined }, signal },
  )), [activityId, client, filter]);
  const announcements = useResource(readAnnouncements);
  const deliveries = useResource(readDeliveries);

  async function saveAnnouncement(form: FormData) {
    const body = { message: formText(form, 'message'), publish: formText(form, 'mode') === 'publish' } satisfies Schema['postAnnouncementInput'];
    if (!body.message) throw new Error('请填写公告内容。');
    await writeActivity(scope, 'postAnnouncement', body, async (header) => requireData(await client.POST(
      '/activities/{activityId}/announcements', { params: { path, header }, body },
    )));
    setNotice(body.publish ? '公告已发布。' : '公告草稿已保存。');
    announcements.refresh();
    refreshHistory();
  }

  async function retryDelivery() {
    if (!retry) return;
    const body = { notificationId: retry.notificationId } satisfies Schema['retryDeliveryInput'];
    const result = await writeActivity(scope, 'retryDelivery', body, async (header) => requireData(await client.POST(
      '/activities/{activityId}/deliveries/retry', { params: { path, header }, body },
    )));
    setNotice(result.status === 'DELIVERED' ? '重试后已投递。' : '本次重试仍未投递，请查看状态。');
    deliveries.refresh();
    refreshHistory();
  }

  return <div className="stack">
    {notice && <p className="result" role="status">{notice}</p>}
    <Panel title="活动公告" action={<div className="actions field-actions">
      <Reload busy={announcements.loading} refresh={announcements.refresh} label="刷新公告" />
      <button type="button" className="primary" onClick={() => setAnnouncement('new')}>新建公告</button>
    </div>}>
      {(!announcements.data?.items.length || announcements.error != null) &&
        <LoadState loading={announcements.loading} error={announcements.error} empty="暂无公告。" />}
      {announcements.data?.items.map((entry) => <article className="candidate" key={entry.entryId}>
        <div className="candidate-heading"><span className={`pill ${entry.kind === 'DRAFT' ? 'pill-muted' : 'pill-active'}`}>{entry.kind === 'DRAFT' ? '草稿' : '已发布'}</span>
          <span className="meta">{formatDate(entry.createdAt)} · {entry.actorId}</span></div>
        <p>{text(record(entry.details).message)}</p>
        {entry.kind === 'DRAFT' && <button className="field-action" type="button" onClick={() => setAnnouncement(entry)}>用草稿内容发布</button>}
      </article>)}
    </Panel>
    <Panel title="通知投递" action={<Reload busy={deliveries.loading} refresh={deliveries.refresh} label="刷新投递状态" />}>
      <label className="field compact-field">投递状态<select value={filter} onChange={(event) => {
        const next = event.target.value;
        setFilter(next === 'FAILED' || next === 'DELIVERED' ? next : '');
      }}><option value="">全部状态</option><option value="FAILED">失败</option><option value="DELIVERED">已投递</option></select></label>
      {(!deliveries.data?.items.some((item) => !filter || item.status === filter) || deliveries.error != null) &&
        <LoadState loading={deliveries.loading} error={deliveries.error} empty="暂无符合条件的投递记录。" />}
      {deliveries.data?.items.filter((entry) => !filter || entry.status === filter).map((entry) => <article className="candidate" key={entry.notificationId}>
        <div className="candidate-heading"><h3>{entry.recipientId}</h3><span className={`pill ${entry.status === 'FAILED' ? 'risk-high' : 'pill-active'}`}>{entry.status === 'FAILED' ? '投递失败' : '已投递'}</span></div>
        <p>{entry.message}</p>
        <p className="meta">{formatDate(entry.createdAt)} · 版本 {entry.planVersionId} · 尝试 {entry.attempts} 次</p>
        {entry.status === 'FAILED' && <button className="field-action" type="button" disabled={deliveries.loading || deliveries.error != null} onClick={() => setRetry(entry)}>重试投递</button>}
      </article>)}
    </Panel>
    {announcement && <FormDialog title={announcement === 'new' ? '新建活动公告' : '发布草稿内容'} close={() => setAnnouncement(undefined)}
      submitLabel="确认保存" save={saveAnnouncement}>
      <label>公告内容<textarea name="message" rows={4} required maxLength={500}
        defaultValue={announcement === 'new' ? '' : text(record(announcement.details).message) ?? ''} /></label>
      <label>保存方式<select name="mode" defaultValue={announcement === 'new' ? 'draft' : 'publish'}>
        <option value="draft">保存为草稿</option><option value="publish">发布公告</option>
      </select></label>
    </FormDialog>}
    {retry && <FormDialog title="确认重试投递" close={() => setRetry(undefined)} submitLabel="确认重试" save={retryDelivery}>
      <p>{retry.recipientId} · {retry.message}</p>
    </FormDialog>}
  </div>;
}
