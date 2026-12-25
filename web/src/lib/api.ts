import type {
  AssemblyBuildPayload,
  AssemblyBuildResponse,
  AssemblyState,
  Job,
  JobCreateInput,
  JobDetail,
  JobResult,
  ScriptCreateInput,
  ScriptDiff,
  ScriptVersion,
  Source,
  SourcesPayload,
  StorageAction,
  StorageStatus,
  Story,
  StoryCreateInput,
  StoryPatch,
  StoryStatus,
  TranscriptDoc
} from './types';

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, detail: unknown, message?: string) {
    super(message ?? detailToMessage(detail, status));
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function describeFailed(value: unknown): string {
  if (!value || typeof value !== 'object') return '';
  return Object.entries(value as Record<string, unknown>)
    .map(([key, message]) => `${key.slice(0, 8)}: ${String(message)}`)
    .join('; ');
}

export function detailToMessage(detail: unknown, status = 0): string {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((item) => {
      if (item && typeof item === 'object') {
        const record = item as Record<string, unknown>;
        const loc = Array.isArray(record.loc)
          ? record.loc.filter((part) => part !== 'body').join('.')
          : '';
        const msg = typeof record.msg === 'string' ? record.msg : JSON.stringify(item);
        return loc ? `${loc}: ${msg}` : msg;
      }
      return String(item);
    });
    return parts.join('; ');
  }
  if (detail && typeof detail === 'object') {
    const record = detail as Record<string, unknown>;
    if (Array.isArray(record.reasons) && record.reasons.length > 0) {
      return record.reasons.map(String).join('; ');
    }
    if (record.errors && Array.isArray(record.errors)) {
      const errors = record.errors.map(String).join('; ');
      const base = typeof record.message === 'string' ? record.message : 'Validation failed';
      return `${base}: ${errors}`;
    }
    if (typeof record.message === 'string') {
      const result = record.result as Record<string, unknown> | undefined;
      const failed = result && result.failed ? describeFailed(result.failed) : '';
      return failed ? `${record.message} (${failed})` : record.message;
    }
    if (typeof record.failed === 'object' && record.failed) {
      return describeFailed(record.failed);
    }
  }
  return status ? `Request failed (${status})` : 'Request failed';
}

const API_BASE = '';

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch (error) {
    throw new ApiError(0, null, error instanceof Error ? error.message : 'Network error');
  }
  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }
  if (!response.ok) {
    const detail =
      payload && typeof payload === 'object' && 'detail' in payload
        ? (payload as { detail: unknown }).detail
        : payload;
    throw new ApiError(response.status, detail, detailToMessage(detail, response.status));
  }
  return payload as T;
}

const enc = (value: string) => encodeURIComponent(value);

export const getStories = () => request<Story[]>('/api/stories');

export const getStory = (slug: string) =>
  request<Story>(`/api/stories/${enc(slug)}`);

export const createStory = (input: StoryCreateInput) =>
  request<Story>('/api/stories', {
    method: 'POST',
    body: JSON.stringify(input)
  });

export const updateStory = (slug: string, patch: StoryPatch) =>
  request<Story>(`/api/stories/${enc(slug)}`, {
    method: 'PATCH',
    body: JSON.stringify(patch)
  });

export const moveStory = (
  slug: string,
  status: StoryStatus,
  reason?: string
) =>
  request<Story>(`/api/stories/${enc(slug)}/move`, {
    method: 'POST',
    body: JSON.stringify(reason ? { status, reason } : { status })
  });

export const getScripts = (slug: string) =>
  request<ScriptVersion[]>(`/api/stories/${enc(slug)}/scripts`);

export const createScript = (slug: string, input: ScriptCreateInput) =>
  request<ScriptVersion>(`/api/stories/${enc(slug)}/scripts`, {
    method: 'POST',
    body: JSON.stringify(input)
  });

export const getScriptDiff = (slug: string, a: string, b: string) => {
  const params = new URLSearchParams({ a, b });
  return request<ScriptDiff>(
    `/api/stories/${enc(slug)}/diff?${params.toString()}`
  );
};

export const getSources = (slug: string) =>
  request<SourcesPayload>(`/api/stories/${enc(slug)}/sources`);

export const saveSources = (slug: string, sources: Source[]) =>
  request<SourcesPayload>(`/api/stories/${enc(slug)}/sources`, {
    method: 'PUT',
    body: JSON.stringify({ sources })
  });

export const saveFacts = (slug: string, facts: string) =>
  request<{ facts: string }>(`/api/stories/${enc(slug)}/facts`, {
    method: 'PUT',
    body: JSON.stringify({ facts })
  });

export const getStorageStatus = () =>
  request<StorageStatus>('/api/storage/status');

export const storageAction = (
  action: StorageAction,
  payload: { story?: string; paths?: string[]; owner?: string }
) =>
  request<Record<string, unknown>>(`/api/storage/${action}`, {
    method: 'POST',
    body: JSON.stringify(payload)
  });

export const syncNow = () =>
  request<Record<string, unknown>>('/api/sync', { method: 'POST' });

export const getJobs = (filters?: { state?: string; type?: string; story?: string }) => {
  const params = new URLSearchParams();
  if (filters?.state) params.set('state', filters.state);
  if (filters?.type) params.set('type', filters.type);
  if (filters?.story) params.set('story', filters.story);
  const qs = params.toString();
  return request<Job[]>(qs ? `/api/jobs?${qs}` : '/api/jobs');
};

export const getJob = (jobId: string) =>
  request<JobDetail>(`/api/jobs/${enc(jobId)}`);

export const createJob = (input: JobCreateInput) =>
  request<Job>('/api/jobs', {
    method: 'POST',
    body: JSON.stringify(input)
  });

export const reopenJob = (jobId: string, reason?: string) =>
  request<Job>(`/api/jobs/${enc(jobId)}/reopen`, {
    method: 'POST',
    body: JSON.stringify(reason ? { reason } : {})
  });

export const getContextPack = (jobId: string, confirmConfidential = false) =>
  request<string>(
    `/api/jobs/${enc(jobId)}/context-pack${confirmConfidential ? '?confirm_confidential=true' : ''}`
  );

export const importJobResult = (
  jobId: string,
  payload: { text: string; model: string; runner?: string; notes?: string }
) =>
  request<{ job: Job; result: JobResult; schema_valid: boolean }>(
    `/api/jobs/${enc(jobId)}/import-result`,
    {
      method: 'POST',
      body: JSON.stringify(payload)
    }
  );

export const acceptResult = (jobId: string, output?: unknown) =>
  request<{ result: JobResult; accepted_path: string | null }>(
    `/api/results/${enc(jobId)}/accept`,
    {
      method: 'POST',
      body: JSON.stringify(output !== undefined ? { output } : {})
    }
  );

export const rejectResult = (jobId: string, reason: string, reopen = false) =>
  request<{ result: JobResult; job: Job | null }>(
    `/api/results/${enc(jobId)}/reject`,
    {
      method: 'POST',
      body: JSON.stringify({ reason, reopen })
    }
  );

export const setClaimVerified = (jobId: string, claimId: string, verified: boolean) =>
  request<{ result: JobResult }>(
    `/api/results/${enc(jobId)}/claims/${enc(claimId)}`,
    {
      method: 'POST',
      body: JSON.stringify({ verified })
    }
  );

export const getAssembly = (slug: string) =>
  request<AssemblyState>(`/api/assembly/${enc(slug)}`);

export const buildAssembly = (slug: string, payload: AssemblyBuildPayload) =>
  request<AssemblyBuildResponse>(`/api/assembly/${enc(slug)}/build`, {
    method: 'POST',
    body: JSON.stringify(payload)
  });

export const saveAssemblyTranscript = (slug: string, transcript: TranscriptDoc) =>
  request<{ version: string; transcript: TranscriptDoc }>(
    `/api/assembly/${enc(slug)}/transcript`,
    {
      method: 'PUT',
      body: JSON.stringify({ transcript })
    }
  );

export const assemblyPreviewUrl = (slug: string, version = '') =>
  `/api/assembly/${enc(slug)}/preview.mp4${version ? `?v=${enc(version)}` : ''}`;

export const assemblyExportUrl = (slug: string, fmt: 'edl' | 'srt' | 'fcpxml') =>
  `/api/assembly/${enc(slug)}/export?fmt=${fmt}`;
