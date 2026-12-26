import { useState } from 'react';
import { requireData, type Schema } from './api';
import { type ActivityScope, FormDialog, formText, record, records, text, writeActivity } from './field-common';
import { Failure, formatDate } from './ui';

const stageNames: Record<string, string> = {
  EVENT_ANALYSIS: '事件分析', IMPACT_ANALYSIS: '影响分析',
  RESOURCE_SCHEDULING: '资源调度', DYNAMIC_PLANNING: '动态规划',
};
const degradationReasons: Record<string, string> = {
  TIMEOUT: '运行超时', INVALID_OUTPUT: '输出格式无效', PROVIDER_ERROR: '模型服务异常',
  AGENT_UNAVAILABLE: '分析服务不可用', RULES_MISMATCH: '结果与规则不一致',
  PROPOSAL_MISMATCH: '模型建议与校验结果不一致',
};

export function PlanningWarnings({ jobId, history, error, refresh }: {
  jobId: string;
  history?: Schema['OperationHistory'];
  error: unknown;
  refresh: () => void;
}) {
  if (error != null) return <div className="stack">
    <p>无法核对本次规划的降级状态。</p>
    <Failure error={error} />
    <button type="button" className="field-action" onClick={refresh}>重查运行记录</button>
  </div>;

  const degraded = records(history?.stages).filter((row) => row.jobId === jobId && row.status === 'DEGRADED');
  if (!degraded.length) return null;
  return <div className="planning-warning" role="status">
    <strong>本次规划已降级，系统使用备用结果。请核对规则依据和现场情况。</strong>
    <ul>{degraded.map((row, index) => {
      const stage = text(row.stage) ?? '规划阶段';
      const model = record(row.modelRun);
      const code = text(row.errorCode) ?? text(model.errorCode) ?? text(model.status);
      const reason = code && degradationReasons[code];
      return <li key={text(row.runId) ?? index}>
        {stageNames[stage] ?? stage}{reason && ` · ${reason}`}
      </li>;
    })}</ul>
  </div>;
}

export function comparisonFor(historyJob: Record<string, unknown> | undefined) {
  return records(historyJob?.comparison);
}

const approvalStatus: Record<string, string> = {
  PENDING_REVIEW: '待审批', APPROVED: '已批准', REJECTED: '已驳回',
};

export function conflictWindows(snapshot: Record<string, unknown>, venueId: string) {
  const plan = record(snapshot.plan);
  const start = Date.parse(text(plan.startAt) ?? '');
  const end = Date.parse(text(plan.endAt) ?? '');
  return records(snapshot.reservations).flatMap((reservation) => {
    if (reservation.venueId !== venueId) return [];
    const overlapStart = Math.max(start, Date.parse(text(reservation.startAt) ?? ''));
    const overlapEnd = Math.min(end, Date.parse(text(reservation.endAt) ?? ''));
    if (!(overlapStart < overlapEnd)) return [];
    return [{ activityId: text(reservation.activityId), start: new Date(overlapStart).toISOString(),
      end: new Date(overlapEnd).toISOString() }];
  });
}

export function PlanningComparison({ options, selected, choose, ids }: {
  options: ReturnType<typeof comparisonFor>;
  selected?: string;
  choose: (id: string) => void;
  ids: string[];
}) {
  if (!options.length) return null;
  const ranked = [...options].sort((left, right) => (typeof left.rank === 'number' ? left.rank : Infinity) -
    (typeof right.rank === 'number' ? right.rank : Infinity));
  return <div className="stack">
    <h3>场地筛选与候选比较</h3>
    <div className="table-scroll" tabIndex={0} role="region" aria-label="候选场地比较">
      <table className="field-table"><thead><tr><th>场地</th><th>排序</th><th>剩余席位</th><th>审批状态</th><th>依据</th></tr></thead>
        <tbody>{ranked.map((option, index) => {
          const id = text(option.candidateId);
          const selectable = id && ids.includes(id);
          return <tr key={text(option.venueId) ?? index}>
            <td>{selectable ? <button type="button" aria-pressed={id === selected} onClick={() => choose(id)}>
              {text(option.name) ?? text(option.venueId)}
            </button> : text(option.name) ?? text(option.venueId)}</td>
            <td>{typeof option.rank === 'number' ? `第 ${option.rank} 选` : option.feasible === false ? '已排除' : '—'}</td>
            <td>{typeof option.spareCapacity === 'number' ? option.spareCapacity : '—'}</td>
            <td>{approvalStatus[text(option.status) ?? ''] ?? '—'}</td>
            <td>{text(option.reason) ?? '—'}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
  </div>;
}

export function NoSolution({ scope, job, entries, refresh }: {
  scope: ActivityScope;
  job: Schema['Job'];
  entries: Schema['OperationEntry'][];
  refresh: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState<Schema['OperationEntry']>();
  const latest = saved ?? entries.filter((entry) => entry.kind === 'RESOLUTION' && entry.targetId === job.jobId).at(-1);
  const details = record(latest?.details);
  const current = job.basePlanVersionId === scope.item.publishedPlan.planVersionId;

  async function save(form: FormData) {
    const comment = formText(form, 'comment');
    if (!comment) throw new Error('请填写人工处置意见。');
    const body = {
      jobId: job.jobId, decision: formText(form, 'decision') === 'CANCEL' ? 'CANCEL' : 'DELAY', comment,
    } satisfies Schema['recordResolutionInput'];
    const path = { activityId: scope.item.activity.activityId };
    const entry = await writeActivity(scope, 'recordResolution', body, async (header) => requireData(await scope.client.POST(
      '/activities/{activityId}/resolutions', { params: { path, header }, body },
    )));
    setSaved(entry);
    refresh();
  }

  return <article className="candidate">
    <h3>无解人工处置</h3>
    <p>可登记延期或取消意见。当前生效计划继续使用，实际延期或取消由负责人另行处理。</p>
    {latest ? <div role="status">
      <p className="result">已登记{details.decision === 'CANCEL' ? '取消' : '延期'}意见 · {formatDate(latest.createdAt)} · {latest.actorId}</p>
      {text(details.comment) && <p>{text(details.comment)}</p>}
    </div> : current ? <button type="button" className="primary field-action" onClick={() => setEditing(true)}>记录人工处置</button>
      : <p className="meta">该任务基于旧计划，请重新规划。</p>}
    {editing && <FormDialog title="记录无解处置" close={() => setEditing(false)} submitLabel="保存意见" save={save}>
      <label>人工决定<select name="decision"><option value="DELAY">延期</option><option value="CANCEL">取消</option></select></label>
      <label>处理意见<textarea name="comment" rows={4} required maxLength={500} /></label>
    </FormDialog>}
  </article>;
}
