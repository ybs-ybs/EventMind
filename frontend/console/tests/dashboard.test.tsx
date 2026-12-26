import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it } from 'vitest';
import { createConsoleMock, sample, type Scenario } from '../../mocks/console/scenarios';
import { consoleClient, requireData, WriteKeys, type Schema } from '../src/api';
import { ConsoleDashboard } from '../src/dashboard';

afterEach(cleanup);

async function openDashboard(scenario: Scenario, respond: (path: string, response: Response) => Promise<Response>) {
  const mock = createConsoleMock(scenario);
  let token: string | undefined;
  const client = consoleClient(async (input, init) => {
    const request = new Request(input, init);
    return respond(new URL(request.url).pathname, await mock(request));
  }, () => token, () => {});
  const session = requireData(await client.POST('/auth/login', {
    body: { username: 'demo-commander', password: 'mock-only' },
  }));
  token = session.accessToken;
  render(<ConsoleDashboard client={client} user={session.user} keys={new WriteKeys()} scenario={scenario} />);
  await screen.findByRole('combobox', { name: '异常排序' });
  return userEvent.setup();
}

it('风险优先，同级按上报时间和编号排序，切换顺序后保留选中的事件', async () => {
  const fixture = sample<Schema['IncidentList']>('/activities/{activityId}/incidents', 'get', 200).items[0]!;
  const incident = (id: string, riskSeverity: Schema['Incident']['riskSeverity'], day: number) => ({
    ...fixture, incidentId: id, description: id, riskSeverity, reportedAt: `2026-01-0${day}T10:00:00Z`,
  });
  const items = [
    incident('未定级事件', 'UNKNOWN', 5), incident('低风险事件', 'LOW', 4),
    incident('中风险事件', 'MEDIUM', 3), incident('高风险B', 'HIGH', 2),
    incident('高风险A', 'HIGH', 2), incident('高风险C', 'HIGH', 1),
  ];
  const user = await openDashboard('success', async (path, response) =>
    path.endsWith('/incidents') ? Response.json({ items }) : response);
  const list = within(screen.getByRole('list'));
  const order = () => list.getAllByRole('button').map((button) => button.textContent?.split('发生 ')[0]);
  expect(order()).toEqual(['高风险A', '高风险B', '高风险C', '中风险事件', '低风险事件', '未定级事件']);
  expect(list.getByRole('button', { pressed: true }).textContent).toContain('高风险A');
  await user.selectOptions(screen.getByRole('combobox', { name: '异常排序' }), 'time');
  expect(order()).toEqual(['未定级事件', '低风险事件', '中风险事件', '高风险A', '高风险B', '高风险C']);
  expect(list.getByRole('button', { pressed: true }).textContent).toContain('高风险A');
  await user.click(list.getByRole('button', { name: /高风险B/ }));
  await user.selectOptions(screen.getByRole('combobox', { name: '异常排序' }), 'risk');
  expect(list.getByRole('button', { pressed: true }).textContent).toContain('高风险B');
});

it.each(['success', 'no-solution'] as const)('只显示当前任务的降级原因，历史读取失败可重试（%s）', async (scenario) => {
  let failed = false;
  const user = await openDashboard(scenario, async (path, response) => {
    if (!path.endsWith('/history')) return response;
    const history = await response.json();
    const jobId = history.jobs[0]?.jobId;
    history.stages = [{ jobId: 'old-job', status: 'DEGRADED', stage: 'EVENT_ANALYSIS', errorCode: 'TIMEOUT' }];
    if (jobId && !failed) {
      failed = true;
      return Response.json({ code: 'FORBIDDEN', message: '无法读取', requestId: 'req-test' }, { status: 403 });
    }
    if (jobId) history.stages.push(
      { jobId, stage: 'IMPACT_ANALYSIS', status: 'DEGRADED', modelRun: { status: 'TIMEOUT' } },
      { jobId, stage: 'RESOURCE_SCHEDULING', status: 'OK' },
    );
    return Response.json(history);
  });
  expect(screen.queryByText(/本次规划已降级/)).toBeNull();
  await user.click(screen.getByRole('button', { name: '发起规划' }));
  const retry = await screen.findByRole('button', { name: '重查运行记录' }, { timeout: 4000 });
  expect(screen.getByText('req-test')).toBeTruthy();
  await user.click(retry);
  expect(await screen.findByText('影响分析 · 运行超时')).toBeTruthy();
  expect(screen.queryByText('事件分析 · 运行超时')).toBeNull();
  expect(screen.queryByText('资源调度')).toBeNull();
  if (scenario === 'success') {
    const approve = await screen.findByRole('button', { name: '审核并确认' });
    expect(approve.hasAttribute('disabled')).toBe(false);
  } else {
    expect(screen.getByText('无解人工处置')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '审核并确认' })).toBeNull();
  }
}, 8000);
