import createClient from 'openapi-fetch';
import { ulid } from 'ulid';
import type { components, operations, paths } from '../../shared/api/generated';

export type Schema = components['schemas'];
export type WriteOperation = Extract<keyof operations,
  'reportVenueIncident' | 'createPlanningJob' | 'submitApproval' | 'submitTaskFeedback' |
  'configureOperations' | 'dispatchTask' | 'suggestSubstitute' | 'reviewSubstitute' |
  'recordResolution' | 'postAnnouncement' | 'retryDelivery'>;

export class ApiError extends Error {
  constructor(readonly status: number, readonly problem?: Schema['Error'], readonly requestId?: string) {
    super(problem?.message || `请求失败（HTTP ${status}）`);
  }
}

export function requireData<T>(result: { data?: T; error?: Schema['Error']; response: Response }): T {
  if (result.data === undefined) {
    throw new ApiError(result.response.status, result.error, result.response.headers.get('X-Request-Id') ?? undefined);
  }
  return result.data;
}

export function consoleClient(transport: typeof fetch, token: () => string | undefined, expired: () => void,
  baseUrl = `${window.location.origin}/api/v1`) {
  const client = createClient<paths>({ baseUrl, fetch: transport });
  client.use({
    onRequest({ request, schemaPath }) {
      const accessToken = token();
      if (accessToken && schemaPath !== '/auth/login') request.headers.set('Authorization', `Bearer ${accessToken}`);
      return request;
    },
    onResponse({ request, response, schemaPath }) {
      if (response.status === 401 && schemaPath !== '/auth/login' &&
          request.headers.get('Authorization') === `Bearer ${token()}`) expired();
    },
  });
  return client;
}

export type ConsoleClient = ReturnType<typeof consoleClient>;

// Reuse a key after an uncertain response. An edited payload represents a different action.
export class WriteKeys {
  private keys = new Map<string, string>();

  headers(role: Schema['SessionUser']['role'], operation: WriteOperation, resource: string, body: object) {
    const fingerprint = JSON.stringify([role, operation, resource, body]);
    const key = this.keys.get(fingerprint) ?? `${role}:${operation}:${resource}:${ulid()}`;
    this.keys.set(fingerprint, key);
    return {
      headers: { 'Idempotency-Key': key },
      complete: () => this.keys.delete(fingerprint),
    };
  }

  clear() { this.keys.clear(); }
}

export function jobLocation(response: Response, activityId: string, jobId: string) {
  const location = response.headers.get('Location');
  const expected = `/api/v1/activities/${encodeURIComponent(activityId)}/planning-jobs/${encodeURIComponent(jobId)}`;
  const url = location && new URL(location, response.url || window.location.origin);
  if (!url || url.origin !== window.location.origin || url.pathname !== expected || url.search || url.hash) {
    throw new Error('后台返回的规划任务查询地址无效。请重新查询。');
  }
  return jobId;
}
