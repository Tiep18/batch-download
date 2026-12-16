import type {
  AppSettings,
  BatchJobRequest,
  BrowserName,
  ChannelExportTemplateResult,
  ChannelMetadata,
  ChannelSummary,
  CookieCheckResult,
  ExportTemplate,
  JobStatus,
  SelectiveDownloadRequest,
} from './types';

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const contentType = response.headers.get('content-type') ?? '';
  const isJson = contentType.includes('application/json');

  if (!response.ok) {
    let detail = `Yêu cầu thất bại (HTTP ${response.status}).`;
    if (isJson) {
      try {
        const body = (await response.json()) as { detail?: unknown; message?: unknown };
        if (typeof body.detail === 'string' && body.detail.trim()) {
          detail = body.detail;
        } else if (typeof body.message === 'string' && body.message.trim()) {
          detail = body.message;
        }
      } catch {
        // Ignore parse error and keep HTTP status fallback
      }
    }
    throw new ApiError(response.status, detail);
  }

  return (await response.json()) as T;
}

export function getSettings(): Promise<AppSettings> {
  return requestJson<AppSettings>('/api/settings');
}

export function updateSettings(payload: AppSettings): Promise<AppSettings> {
  return requestJson<AppSettings>('/api/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function uploadCookies(file: File): Promise<{ path: string }> {
  const formData = new FormData();
  formData.append('file', file);
  return requestJson<{ path: string }>('/api/cookies/upload', {
    method: 'POST',
    body: formData,
  });
}

export function checkCookies(payload: {
  source: 'file' | 'browser';
  cookies_file: string | null;
  cookies_browser: BrowserName | null;
}): Promise<CookieCheckResult> {
  return requestJson<CookieCheckResult>('/api/cookies/check', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function startBatchJob(payload: BatchJobRequest): Promise<{ job_id: string }> {
  return requestJson<{ job_id: string }>('/api/jobs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function cancelJob(): Promise<{ cancelled: boolean }> {
  return requestJson<{ cancelled: boolean }>('/api/jobs/cancel', {
    method: 'POST',
  });
}

export function getJobStatus(): Promise<JobStatus> {
  return requestJson<JobStatus>('/api/jobs/status');
}

export function listChannels(): Promise<ChannelSummary[]> {
  return requestJson<ChannelSummary[]>('/api/channels');
}

export function getChannelDetail(channelKey: string): Promise<ChannelMetadata> {
  return requestJson<ChannelMetadata>(`/api/channels/${encodeURIComponent(channelKey)}`);
}

export function downloadSelected(
  channelKey: string,
  payload: SelectiveDownloadRequest,
): Promise<{ job_id: string }> {
  return requestJson<{ job_id: string }>(
    `/api/channels/${encodeURIComponent(channelKey)}/download-selected`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

export function exportChannelExcel(channelKey: string): Promise<{ ok: boolean; path: string }> {
  return requestJson<{ ok: boolean; path: string }>(
    `/api/channels/${encodeURIComponent(channelKey)}/export-excel`,
    {
      method: 'POST',
    },
  );
}

export function updateChannelExportTemplate(
  channelKey: string,
  exportTemplate: ExportTemplate | null,
): Promise<ChannelExportTemplateResult> {
  return requestJson<ChannelExportTemplateResult>(
    `/api/channels/${encodeURIComponent(channelKey)}/export-template`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ export_template: exportTemplate }),
    },
  );
}

export function openPath(path: string): Promise<{ ok: boolean; path: string }> {
  return requestJson<{ ok: boolean; path: string }>('/api/open-path', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path }),
  });
}
