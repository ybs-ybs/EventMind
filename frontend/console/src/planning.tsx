import { ArrowRight, Check, CircleAlert, GitPullRequest, MapPin, RefreshCw, Route } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import { ApiError, jobLocation, requireData, type ConsoleClient, type Schema, type WriteKeys } from './api';
import { Dialog } from './incidents';
import { Empty, Failure, formatDate, formatTime } from './ui';
import { record, records, text } from './field-common';
import { comparisonFor, conflictWindows, NoSolution, PlanningComparison, PlanningWarnings } from './planning-evidence';

const jobStatus: Record<Schema['Job']['status'], string> = {
  QUEUED: '排队中', RUNNING: '正在校验场地', SUCCEEDED: '候选已生成', NO_FEASIBLE_SOLUTION: '无可用场地', FAILED: '规划失败',
};
const candidateStatus = { PENDING_REVIEW: '待审批', APPROVED: '已批准', REJECTED: '已驳回' };
const exclusion = { OCCUPIED: '时段占用', UNAVAILABLE: '场地停用', CAPACITY_TOO_SMALL: '容量不足' };
const demoVenues: Record<string, string> = { 'venue-main': '主会场', 'venue-a': '备用场地 A', 'venue-b': '备用场地 B' };

interface PlanningProps {
  client: ConsoleClient;
  keys: WriteKeys;
  item: Schema['ActivityWithPlan'];
  user: Schema['SessionUser'];
  incident?: Schema['Incident'];
  mock: boolean;
  defaultReject: boolean;
  refreshIncidents: () => void;
  refreshActivities: () => Promise<void>;
  history?: Schema['OperationHistory'];
  historyError: unknown;
  refreshHistory: () => void;
}

export function Planning({ client, keys, item, user, incident, mock, defaultReject, refreshIncidents,
  refreshActivities, history, historyError, refreshHistory }: PlanningProps) {
  const activityId = item.activity.activityId;
  const storageKey = `eventmind.console.job:${user.userId}:${activityId}`;
  const [tracked, setTracked] = useState(() => mock ? '' : sessionStorage.getItem(storageKey) ?? '');
  const [job, setJob] = useState<Schema['Job']>();
  const [choice, setChoice] = useState('');
  const [candidate, setCandidate] = useState<Schema['Candidate']>();
  const [approval, setApproval] = useState<Schema['Approval']>();
  const [approvalComment, setApprovalComment] = useState('');
  const [approving, setApproving] = useState(false);
  const [posting, setPosting] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [slow, setSlow] = useState(false);
  const [polling, setPolling] = useState(false);
  const [jobError, setJobError] = useState<unknown>();
  const [candidateError, setCandidateError] = useState<unknown>();
  const [candidateAttempt, setCandidateAttempt] = useState(0);
  const [approvalError, setApprovalError] = useState<unknown>();
  const canCommand = user.role === 'COMMANDER';
  const candidateId = job?.candidateIds.includes(choice) ? choice : job?.candidateIds[0];

  useEffect(() => {
    if (!canCommand || !tracked) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    setSlow(false);
    setPolling(true);
    setJobError(undefined);
    async function query() {
      try {
        const next = requireData(await client.GET('/activities/{activityId}/planning-jobs/{jobId}', {
          params: { path: { activityId, jobId: tracked } }, signal: controller.signal,
        }));
        if (controller.signal.aborted) return;
        setJob(next);
        if (next.status !== 'QUEUED' && next.status !== 'RUNNING') {
          setPolling(false);
          refreshIncidents();
          refreshHistory();
        } else if (Date.now() - started >= 30_000) {
          setSlow(true);
          setPolling(false);
        } else {
          timer = setTimeout(query, 1000);
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 404 && !mock) sessionStorage.removeItem(storageKey);
        setPolling(false);
        setJobError(error);
      }
    }
    timer = setTimeout(query, 1000);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [activityId, attempt, canCommand, client, mock, refreshIncidents, refreshHistory, storageKey, tracked]);

  useEffect(() => {
    if (!candidateId) return;
    const controller = new AbortController();
    setCandidateError(undefined);
    client.GET('/activities/{activityId}/candidates/{candidateId}', {
      params: { path: { activityId, candidateId } }, signal: controller.signal,
    }).then(requireData).then((result) => {
      if (!controller.signal.aborted) setCandidate(result);
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setCandidateError(error);
    });
    return () => controller.abort();
  }, [activityId, candidateAttempt, candidateId, client]);

  async function start() {
    if (!incident || !canCommand || posting || polling) return;
    setPosting(true);
    setJobError(undefined);
    try {
      const body = { incidentId: incident.incidentId };
      const write = keys.headers(user.role, 'createPlanningJob', activityId, body);
      const result = await client.POST('/activities/{activityId}/planning-jobs', { params: { path: { activityId }, header: write.headers }, body });
      const accepted = requireData(result);
      const id = jobLocation(result.response, activityId, accepted.jobId);
      write.complete();
      setChoice('');
      setCandidate(undefined);
      setApproval(undefined);
      setApprovalComment('');
      setApprovalError(undefined);
      setJob({ ...accepted, activityId, candidateIds: [], excludedVenues: [] });
      setPolling(true);
      setTracked(id);
      setAttempt((count) => count + 1);
      if (!mock) sessionStorage.setItem(storageKey, id);
    } catch (error) { setJobError(error); }
    finally { setPosting(false); }
  }

  const current = candidate?.candidateId === candidateId ? candidate : undefined;
  const stale = Boolean(current && current.status === 'PENDING_REVIEW' && current.basePlanVersionId !== item.publishedPlan.planVersionId);
  const blocked = stale || approvalError instanceof ApiError && (
    [403, 422].includes(approvalError.status) || approvalError.problem?.code === 'PLAN_VERSION_CONFLICT' ||
    approvalError.problem?.code === 'CANDIDATE_ALREADY_DECIDED'
  );
  const historyJob = records(history?.jobs).find((entry) => entry.jobId === job?.jobId);
  const snapshot = record(historyJob?.snapshot);
  const options = comparisonFor(historyJob);
  const searched = options.length ? options : records(snapshot.venues).filter((venue) => venue.venueId !== record(snapshot.plan).venueId);
  const decisionRecord = current && records(history?.approvals).find((entry) => entry.candidateId === current.candidateId);
  const rejectComment = text(decisionRecord?.comment) ?? (approval?.candidateId === current?.candidateId ? approvalComment : '');
  const venueName = (id: string) => item.publishedPlan.venue.venueId === id ? item.publishedPlan.venue.name
    : text(records(snapshot.venues).find((venue) => venue.venueId === id)?.name) ?? demoVenues[id] ?? id;

  function chooseCandidate(id: string) {
    setChoice(id);
    setApproval(undefined);
    setApprovalComment('');
    setApprovalError(undefined);
  }

  async function decide(decision: Schema['ApprovalInput']['decision'], comment: string) {
    if (!current || blocked) return;
    const body = { candidateId: current.candidateId, expectedPlanVersionId: current.basePlanVersionId, decision,
      ...(comment ? { comment } : {}) };
    const write = keys.headers(user.role, 'submitApproval', activityId, body);
    setApprovalError(undefined);
    try {
      const result = requireData(await client.POST('/activities/{activityId}/approvals', { params: { path: { activityId }, header: write.headers }, body }));
      write.complete();
      setApproval(result);
      setApprovalComment(comment);
      setCandidate({ ...current, status: decision === 'APPROVE' ? 'APPROVED' : 'REJECTED' });
      setApproving(false);
      refreshHistory();
      if (decision === 'APPROVE') await refreshActivities();
    } catch (error) {
      setApprovalError(error);
      if (error instanceof ApiError && ([403, 422].includes(error.status) ||
        ['PLAN_VERSION_CONFLICT', 'CANDIDATE_ALREADY_DECIDED'].includes(error.problem?.code ?? ''))) {
        setApproving(false);
        if (error.status === 409) {
          setCandidateAttempt((count) => count + 1);
          await refreshActivities();
          refreshHistory();
        }
      }
    }
  }

  return <section id="planning" className="panel" aria-labelledby="planning-title">
    <div className="panel-heading"><div><span className="section-icon mint"><Route size={19} /></span>
      <div><h2 id="planning-title">换场规划</h2><p>核对备选场地与方案变更</p></div></div>
      {canCommand && <button className="primary" type="button" disabled={!incident || posting || polling} onClick={start}>
        <GitPullRequest size={17} /> {posting ? '提交中…' : job ? '重新规划' : '发起规划'}</button>}
    </div>
    <div className="panel-body planning-body">
      {!canCommand ? <Empty>换场规划与审批由指挥负责人处理。</Empty> : <>
        {incident && <p className="selection"><span>所选异常</span> {incident.description}</p>}
        {jobError != null && <Failure error={jobError} />}
        {candidateError != null && <div className="stack"><Failure error={candidateError} />
          <button type="button" onClick={() => setCandidateAttempt((count) => count + 1)}><RefreshCw size={15} /> 重查候选</button></div>}
        {!job && jobError == null && <Empty>{tracked ? '正在恢复规划进度…' : '选中一条异常并发起规划。'}</Empty>}
        {job && <div className="job-state" role="status"><span className={`pill ${job.status === 'SUCCEEDED' ? 'pill-active' : 'pill-muted'}`}>{jobStatus[job.status]}</span>
          <span className="meta">任务 <code>{job.jobId}</code> · 事件 <code>{job.incidentId}</code></span></div>}
        {job && (job.status === 'SUCCEEDED' || job.status === 'NO_FEASIBLE_SOLUTION') &&
          <PlanningWarnings jobId={job.jobId} history={history} error={historyError} refresh={refreshHistory} />}
        {slow && <p className="meta">规划仍在后台运行，可以稍后继续查看。</p>}
        {(slow || (tracked && jobError != null)) && <button type="button" onClick={() => setAttempt((count) => count + 1)}><RefreshCw size={15} /> 继续查询任务</button>}
        {job?.status === 'FAILED' && <Empty>{job.failureCode === 'STALE_BASELINE' ? '计划或资源基线已变化，请重新规划。' : '后台规划失败，请重新规划。'}</Empty>}
        {job?.status === 'NO_FEASIBLE_SOLUTION' && <NoSolution key={job.jobId} job={job}
          scope={{ client, keys, item, user }} entries={history?.entries ?? []} refresh={refreshHistory} />}
        {searched.length > 0 && <p className="meta">搜索范围 · {searched.flatMap((venue) => text(venue.name) ?? text(venue.venueId) ?? []).join('、')}</p>}
        {!!job?.excludedVenues.length && <div className="exclusions"><h3>排除场地</h3><ul>{job.excludedVenues.map((entry) => <li key={entry.venueId}>
          <CircleAlert size={17} /><span><strong>{venueName(entry.venueId)}</strong>
            <small>{exclusion[entry.reason]} · {entry.message}</small>
            <small>规则 {entry.reason}{text(snapshot.ruleVersionId) && ` · ${text(snapshot.ruleVersionId)}`}</small>
            {conflictWindows(snapshot, entry.venueId).map((window, index) => <small key={index}>
              {window.activityId} · 交叠 {formatDate(window.start)} 至 {formatDate(window.end)}
            </small>)}
          </span>
        </li>)}</ul></div>}
        <PlanningComparison options={options} selected={candidateId} choose={chooseCandidate} ids={job?.candidateIds ?? []} />
        {job && job.candidateIds.length > 1 && !options.length && <label className="field">候选方案<select value={candidateId} onChange={(event) => chooseCandidate(event.target.value)}>
          {job.candidateIds.map((id, index) => <option value={id} key={id}>第 {index + 1} 选 · {id}</option>)}
        </select></label>}
        {candidateId && !current && candidateError == null && <Empty>正在读取候选差异…</Empty>}
        {current && <article className="candidate">
          <div className="candidate-heading"><h3><MapPin size={18} /> 候选场地</h3><span className="pill pill-active">{candidateStatus[current.status]}</span></div>
          <div className="venue-change"><span>{venueName(current.fromVenueId)}</span><ArrowRight size={18} /><strong>{current.toVenueName}</strong></div>
          <dl className="candidate-facts"><div><dt>候选时段</dt><dd>{formatDate(current.startAt)}–{formatTime(current.endAt)}</dd></div>
            <div><dt>容量 / 预计到场</dt><dd>{current.venueCapacity} / {current.expectedAttendees} 人</dd></div></dl>
          <p className="reason">{current.reason}</p>
          <details><summary>基线与运行记录</summary><dl><div><dt>计划基线</dt><dd>{current.basePlanVersionId}</dd></div>
            <div><dt>资源快照</dt><dd>{current.resourceSnapshotId}</dd></div><div><dt>规则版本</dt><dd>{current.ruleVersionId}</dd></div>
            <div><dt>Agent 运行编号</dt><dd>{current.agentRunIds.join('、') || '暂无记录'}</dd></div></dl></details>
          {stale && <p className="meta">此候选的基线已过期，请重新规划。</p>}
          {approval && <p className="result" role="status"><Check size={16} /> {approval.decision === 'APPROVE' ? '审批通过并发布' : '已驳回 · 原版本继续生效'}
            <code>{approval.publicationId ?? approval.approvalId}</code></p>}
          {current.status === 'REJECTED' && rejectComment && <p>驳回意见 · {rejectComment}</p>}
          {current.status === 'PENDING_REVIEW' && <button type="button" className="primary" disabled={blocked} onClick={() => {
            setApprovalError(undefined); setApproving(true);
          }}>审核并确认</button>}
        </article>}
        {approvalError != null && !approving && <Failure error={approvalError} />}
      </>}
    </div>
    {approving && current && <ApprovalDialog defaultReject={defaultReject} error={approvalError} close={() => setApproving(false)} decide={decide} venue={current.toVenueName} />}
  </section>;
}

function ApprovalDialog({ defaultReject, venue, close, decide, error }: {
  defaultReject: boolean; venue: string; close: () => void; error: unknown;
  decide: (decision: Schema['ApprovalInput']['decision'], comment: string) => Promise<void>;
}) {
  const [decision, setDecision] = useState<Schema['ApprovalInput']['decision']>(defaultReject ? 'REJECT' : 'APPROVE');
  const [comment, setComment] = useState('');
  const [pending, setPending] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending || (decision === 'REJECT' && !comment.trim())) return;
    setPending(true);
    try { await decide(decision, comment.trim()); }
    finally { setPending(false); }
  }
  return <Dialog title="确认审批" close={() => { if (!pending) close(); }}>
    <p>候选会场为「{venue}」。批准后，服务端复核通过即发布新版本。</p>
    <form className="form" onSubmit={submit}>
      <label>审批决定<select value={decision} onChange={(event) => setDecision(event.target.value === 'REJECT' ? 'REJECT' : 'APPROVE')}>
        <option value="APPROVE">批准并发布</option><option value="REJECT">驳回方案</option>
      </select></label>
      <label>{decision === 'REJECT' ? '驳回意见（必填）' : '审批意见（选填）'}
        <textarea value={comment} maxLength={500} required={decision === 'REJECT'} onChange={(event) => setComment(event.target.value)} rows={3} /></label>
      {error != null && <Failure error={error} />}
      <div className="actions modal-actions"><button type="button" disabled={pending} onClick={close}>取消</button>
        <button type="submit" className="primary" disabled={pending || (decision === 'REJECT' && !comment.trim())}>{pending ? '提交中…' : '确认提交'}</button></div>
    </form>
  </Dialog>;
}
