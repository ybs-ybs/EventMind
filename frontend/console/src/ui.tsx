import { AlertCircle, Aperture, Clock3, MapPin, UsersRound } from 'lucide-react';
import type { ReactNode } from 'react';
import { ApiError, type Schema } from './api';

export const roles: Record<Schema['SessionUser']['role'], string> = {
  COMMANDER: '指挥负责人', VENUE_MANAGER: '场地管理员', STAFF: '工作人员', PARTICIPANT: '参与者',
};

export const risk: Record<Schema['Incident']['riskSeverity'], string> = {
  HIGH: '高风险', MEDIUM: '中风险', LOW: '低风险', UNKNOWN: '未定级',
};

const date = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const time = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

export const formatDate = (value: string) => date.format(new Date(value));
export const formatTime = (value: string) => time.format(new Date(value));

export function localIncidentTime(value: string) { return new Date(`${value}+08:00`).toISOString(); }

export function currentLocalTime() {
  return new Date(Date.now() + 8 * 60 * 60 * 1000).toISOString().slice(0, 16);
}

export function Brand() {
  return <div className="brand"><span className="brand-mark"><Aperture size={22} /></span>
    <strong>EventMind</strong><span className="brand-divider" /><span className="brand-label">现场指挥台</span></div>;
}

export function Summary({ item }: { item: Schema['ActivityWithPlan'] }) {
  const { activity, publishedPlan: plan } = item;
  return <section className="activity" aria-label="活动概览">
    <div className="activity-top"><span className="pill pill-active"><span className="dot" /> 当前生效 · V{plan.version}</span></div>
    <h2>{activity.name}</h2>
    <div className="activity-details">
      <div><Clock3 /><span><small>活动时间 · 北京时间</small>{formatDate(activity.startAt)}–{formatTime(activity.endAt)}</span></div>
      <div><MapPin /><span><small>当前会场</small>{plan.venue.name}</span></div>
      <div><UsersRound /><span><small>预计到场</small>{activity.expectedAttendees.toLocaleString('zh-CN')} 人</span></div>
    </div>
  </section>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

const messages: Partial<Record<Schema['Error']['code'], string>> = {
  UNAUTHENTICATED: '登录已过期，请重新登录。', INVALID_CREDENTIALS: '账号或密码有误。',
  FORBIDDEN: '当前账号无权执行此操作。',
  CANDIDATE_ALREADY_DECIDED: '该记录已有审批结果。',
  RULE_VIOLATION: '当前候选未通过场地规则复核。请查看原因后重新规划。',
  TASK_VERSION_CONFLICT: '任务版本已更新。请核对刷新后的任务再提交。',
  INVALID_TASK_TRANSITION: '任务状态已变化，当前无法执行该操作。',
  IDEMPOTENCY_CONFLICT: '本次动作的重试内容发生变化。请检查当前数据后再提交。',
};

export function Failure({ error }: { error: unknown }) {
  const issue = error instanceof ApiError ? error.problem : undefined;
  const text = issue ? messages[issue.code] ?? issue.message : error instanceof Error ? error.message : '请求失败，请重试。';
  const reasons = issue?.details?.violations;
  const requestId = issue?.requestId ?? (error instanceof ApiError ? error.requestId : undefined);
  return <div className="failure" role="alert"><AlertCircle size={17} /><div>{text}
    {Array.isArray(reasons) && <ul>{reasons.flatMap((row, index) => typeof row?.reason === 'string'
      ? [<li key={index}>{row.reason}
        {[row.ruleId, row.ruleVersionId, row.field].filter((value) => typeof value === 'string' && value).length > 0 &&
          <small>{[row.ruleId, row.ruleVersionId, row.field].filter((value) => typeof value === 'string' && value).join(' · ')}</small>}
      </li>] : [])}</ul>}
    {requestId && <small>请求编号 <code>{requestId}</code></small>}
  </div></div>;
}
