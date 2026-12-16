export type DownloadStatus = 'downloaded' | 'metadata_only' | 'skipped_archive' | 'failed';
export type QualityPreset = 'best' | '1080p' | '720p' | '480p';
export type JobMode = 'metadata' | 'download';
export type YoutubeScope = 'shorts' | 'all';
export type CookieSource = 'none' | 'file' | 'browser';
export type BrowserName = 'chrome' | 'edge' | 'firefox';

export interface ExportTemplate {
  default_comment: string;
  description_suffix: string;
  extra_tags: string;
  max_duration_seconds: number | null;
}

export const DEFAULT_EXPORT_TEMPLATE: ExportTemplate = {
  default_comment: '',
  description_suffix: '',
  extra_tags: '',
  max_duration_seconds: null,
};

export function normalizeExportTemplate(
  template: Partial<ExportTemplate> | null | undefined,
): ExportTemplate {
  return {
    default_comment: template?.default_comment ?? '',
    description_suffix: template?.description_suffix ?? '',
    extra_tags: template?.extra_tags ?? '',
    max_duration_seconds:
      typeof template?.max_duration_seconds === 'number' &&
      Number.isFinite(template.max_duration_seconds)
        ? Math.trunc(template.max_duration_seconds)
        : null,
  };
}

export interface AppSettings {
  output_dir: string;
  quality: QualityPreset;
  youtube_scope: YoutubeScope;
  sleep_min: number;
  sleep_max: number;
  cookie_source: CookieSource;
  cookies_file: string | null;
  cookies_browser: BrowserName | null;
  export_template?: ExportTemplate;
}

export interface VideoRecord {
  video_id: string;
  local_file: string | null;
  title: string;
  description: string;
  hashtags: string;
  upload_date: string | null;
  duration: number | null;
  view_count: number | null;
  like_count: number | null;
  comment_count: number | null;
  repost_count: number | null;
  platform: string;
  channel_name: string;
  webpage_url: string;
  status: DownloadStatus;
  error_note: string;
  scraped_at: string;
}

export interface ChannelMetadata {
  channel_key: string;
  platform: string;
  channel_slug: string;
  channel_name: string;
  channel_url: string;
  updated_at: string;
  videos: Record<string, VideoRecord>;
  export_template?: ExportTemplate | null;
}

export interface ChannelExportTemplateResult {
  metadata: ChannelMetadata;
  excel_path: string | null;
  excel_locked_message: string | null;
}

export interface BatchJobRequest {
  urls: string[];
  mode: JobMode;
  limit: number | null;
  date_from: string | null;
  date_to: string | null;
  youtube_scope: YoutubeScope;
  quality: QualityPreset;
  sleep_min: number;
  sleep_max: number;
  cookie_source: CookieSource;
  cookies_file: string | null;
  cookies_browser: BrowserName | null;
  output_dir: string | null;
}

export interface SelectiveDownloadRequest {
  video_ids: string[];
  quality: QualityPreset;
  sleep_min: number;
  sleep_max: number;
  cookie_source: CookieSource;
  cookies_file: string | null;
  cookies_browser: BrowserName | null;
}

export interface CookieCheckResult {
  ok: boolean;
  message: string;
  domain_counts: Record<string, number>;
}

export interface JobStatus {
  job_id: string | null;
  running: boolean;
  cancel_requested: boolean;
  current_url: string;
  channel_index: number;
  channel_total: number;
  video_index: number;
  video_total: number;
  succeeded: number;
  skipped: number;
  failed: number;
}

export interface ChannelSummary {
  channel_key: string;
  platform: string;
  channel_name: string;
  channel_url: string;
  total_videos: number;
  downloaded_videos: number;
  total_views: number;
  total_likes: number;
  updated_at: string;
  channel_dir: string;
  excel_exists: boolean;
}

export type LogLevel = 'info' | 'warning' | 'error' | 'success';

export interface LogEntry {
  id: number;
  timestamp: string;
  level: LogLevel;
  message: string;
}

export interface ExcelLockedNotice {
  channel_key?: string;
  channel_dir?: string;
  message: string;
}

export type SseEvent =
  | ({ type: 'status' } & JobStatus)
  | {
      type: 'log';
      level: LogLevel;
      message: string;
      channel_key?: string;
      url?: string;
      video_id?: string;
    }
  | {
      type: 'excel_locked';
      channel_key?: string;
      channel_dir?: string;
      message: string;
    }
  | {
      type: 'job_done';
      job_id: string;
      cancelled: boolean;
      status: JobStatus;
    }
  | {
      type: 'channel_scan_start';
      url: string;
    }
  | {
      type: 'video_metadata';
      video_id: string;
      title: string;
      index: number;
      total?: number | null;
    }
  | {
      type: 'video_start';
      video_id: string;
      title: string;
      index: number;
      total: number;
    }
  | {
      type: 'video_done';
      video_id: string;
      status: DownloadStatus;
      local_file?: string | null;
      error_note?: string;
    }
  | {
      type: 'download_progress';
      video_id: string;
      status?: string;
      downloaded_bytes?: number;
      total_bytes?: number;
      speed?: number;
      eta?: number;
    };
