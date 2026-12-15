import { CloudDownloadOutlined, FolderViewOutlined } from '@ant-design/icons';
import { Alert, ConfigProvider, Spin, Tabs } from 'antd';
import viVN from 'antd/locale/vi_VN';
import dayjs from 'dayjs';
import 'dayjs/locale/vi';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiError,
  cancelJob,
  exportChannelExcel,
  getChannelDetail,
  getJobStatus,
  getSettings,
  listChannels,
  startBatchJob,
  updateSettings,
} from './api';
import { ChannelsTab } from './components/ChannelsTab';
import { NewJobTab } from './components/NewJobTab';
import type {
  AppSettings,
  BatchJobRequest,
  ChannelMetadata,
  ChannelSummary,
  ExcelLockedNotice,
  JobStatus,
  LogEntry,
  LogLevel,
  SseEvent,
} from './types';

dayjs.locale('vi');

const MAX_LOG_LINES = 500;

const DEFAULT_SETTINGS: AppSettings = {
  output_dir: 'output',
  quality: '1080p',
  youtube_scope: 'shorts',
  sleep_min: 2,
  sleep_max: 5,
  cookie_source: 'none',
  cookies_file: null,
  cookies_browser: null,
};

const DEFAULT_JOB_STATUS: JobStatus = {
  job_id: null,
  running: false,
  cancel_requested: false,
  current_url: '',
  channel_index: 0,
  channel_total: 0,
  video_index: 0,
  video_total: 0,
  succeeded: 0,
  skipped: 0,
  failed: 0,
};

function formatTimeNow(): string {
  const now = new Date();
  return now.toTimeString().slice(0, 8);
}

export default function App() {
  const [activeTab, setActiveTab] = useState<'new-job' | 'channels'>('new-job');
  const [initializing, setInitializing] = useState(true);
  const [initError, setInitError] = useState<string | null>(null);

  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);
  const [jobStatus, setJobStatus] = useState<JobStatus>(DEFAULT_JOB_STATUS);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [excelLocked, setExcelLocked] = useState<ExcelLockedNotice | null>(null);

  const [channels, setChannels] = useState<ChannelSummary[]>([]);
  const [loadingChannels, setLoadingChannels] = useState(false);
  const [selectedChannelKey, setSelectedChannelKey] = useState<string | null>(null);
  const [channelDetail, setChannelDetail] = useState<ChannelMetadata | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const logCounterRef = useRef(1);
  const selectedChannelKeyRef = useRef<string | null>(null);
  selectedChannelKeyRef.current = selectedChannelKey;

  const appendLog = useCallback((level: LogLevel, message: string) => {
    const nextEntry: LogEntry = {
      id: logCounterRef.current++,
      timestamp: formatTimeNow(),
      level,
      message,
    };
    setLogs((prev) => {
      const merged = [...prev, nextEntry];
      return merged.length > MAX_LOG_LINES ? merged.slice(-MAX_LOG_LINES) : merged;
    });
  }, []);

  const refreshChannels = useCallback(async () => {
    setLoadingChannels(true);
    try {
      const list = await listChannels();
      setChannels(list);
    } finally {
      setLoadingChannels(false);
    }
  }, []);

  const loadChannelDetail = useCallback(async (channelKey: string) => {
    setSelectedChannelKey(channelKey);
    setLoadingDetail(true);
    setDetailError(null);
    try {
      const detail = await getChannelDetail(channelKey);
      setChannelDetail(detail);
    } catch (err) {
      setChannelDetail(null);
      setDetailError(err instanceof ApiError ? err.detail : 'Không thể tải chi tiết kênh.');
    } finally {
      setLoadingDetail(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [loadedSettings, loadedStatus, loadedChannels] = await Promise.all([
          getSettings(),
          getJobStatus(),
          listChannels(),
        ]);
        if (!active) {
          return;
        }
        setSettings(loadedSettings);
        setJobStatus(loadedStatus);
        setChannels(loadedChannels);
      } catch (err) {
        if (!active) {
          return;
        }
        setInitError(
          err instanceof ApiError
            ? err.detail
            : 'Không thể kết nối tới máy chủ cục bộ. Vui lòng kiểm tra backend.',
        );
      } finally {
        if (active) {
          setInitializing(false);
        }
      }
    })();

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const eventSource = new EventSource('/api/jobs/events');

    eventSource.onmessage = (event: MessageEvent<string>) => {
      let parsed: SseEvent;
      try {
        parsed = JSON.parse(event.data) as SseEvent;
      } catch {
        return;
      }

      if (parsed.type === 'status') {
        const { type: _ignored, ...nextStatus } = parsed;
        setJobStatus(nextStatus);
        return;
      }

      if (parsed.type === 'log') {
        appendLog(parsed.level ?? 'info', parsed.message);
        return;
      }

      if (parsed.type === 'excel_locked') {
        setExcelLocked({
          channel_key: parsed.channel_key,
          channel_dir: parsed.channel_dir,
          message: parsed.message,
        });
        appendLog('warning', parsed.message);
        return;
      }

      if (parsed.type === 'video_metadata') {
        const progress = parsed.total ? `${parsed.index}/${parsed.total}` : `${parsed.index}`;
        appendLog('info', `[Metadata ${progress}] ${parsed.video_id}: ${parsed.title}`);
        return;
      }

      if (parsed.type === 'video_start') {
        appendLog(
          'info',
          `[Đang tải ${parsed.index}/${parsed.total}] ${parsed.video_id}: ${parsed.title}`,
        );
        return;
      }

      if (parsed.type === 'video_done') {
        if (parsed.status === 'downloaded') {
          appendLog('success', `Đã tải xong video ${parsed.video_id}`);
        } else if (parsed.status === 'skipped_archive') {
          appendLog('warning', `Bỏ qua (Archive): ${parsed.video_id}`);
        }
        return;
      }

      if (parsed.type === 'job_done') {
        setJobStatus(parsed.status);
        appendLog(
          parsed.cancelled ? 'warning' : 'success',
          parsed.cancelled
            ? 'Tác vụ đã dừng theo yêu cầu người dùng.'
            : 'Đã hoàn tất toàn bộ tác vụ.',
        );
        void refreshChannels();
        if (selectedChannelKeyRef.current) {
          void loadChannelDetail(selectedChannelKeyRef.current);
        }
      }
    };

    return () => {
      eventSource.close();
    };
  }, [appendLog, loadChannelDetail, refreshChannels]);

  const handleSaveSettings = async (next: AppSettings) => {
    const saved = await updateSettings(next);
    setSettings(saved);
    await refreshChannels();
  };

  const handleStartBatchJob = async (payload: BatchJobRequest) => {
    setExcelLocked(null);
    await startBatchJob(payload);
    appendLog('info', `Đã gửi tác vụ mới (${payload.urls.length} link).`);
  };

  const handleCancelJob = async () => {
    await cancelJob();
  };

  const handleRetryExportExcel = async (channelKey: string) => {
    try {
      const res = await exportChannelExcel(channelKey);
      setExcelLocked(null);
      appendLog('success', `Đã xuất lại Excel thành công: ${res.path}`);
      await refreshChannels();
    } catch (err) {
      if (err instanceof ApiError && err.status === 423) {
        setExcelLocked({ channel_key: channelKey, message: err.detail });
      } else {
        appendLog(
          'error',
          err instanceof ApiError ? err.detail : 'Không thể xuất lại file Excel.',
        );
      }
    }
  };

  return (
    <ConfigProvider
      locale={viVN}
      theme={{
        token: {
          colorPrimary: '#111111',
          colorBgLayout: '#F7F6F3',
          colorBgContainer: '#FFFFFF',
          colorBorder: '#EAEAEA',
          colorBorderSecondary: '#EAEAEA',
          colorText: '#111111',
          colorTextSecondary: '#6B6A67',
          borderRadius: 6,
          fontFamily:
            "'SF Pro Display', 'Segoe UI', 'Helvetica Neue', -apple-system, BlinkMacSystemFont, sans-serif",
        },
      }}
    >
      <div className="app-shell">
        <header className="app-header">
          <div className="app-header-inner">
            <div className="app-title-group">
              <h1 className="app-title">Trình Tải Video Hàng Loạt</h1>
              <p className="app-subtitle">
                Quét metadata ra Excel &amp; tải video chọn lọc cho TikTok, Instagram, Facebook,
                YouTube
              </p>
            </div>
            <div className="field-hint mono-num">
              Thư mục mặc định: <strong>{settings.output_dir}</strong>
            </div>
          </div>
        </header>

        <main className="app-main">
          {initError ? (
            <Alert
              type="error"
              showIcon
              message="Lỗi khởi tạo kết nối"
              description={initError}
              style={{ marginBottom: 16, borderRadius: 6 }}
            />
          ) : null}

          {initializing ? (
            <div className="surface-card" style={{ textAlign: 'center', padding: '56px 0' }}>
              <Spin size="large" />
              <div className="field-hint" style={{ marginTop: 12 }}>
                Đang tải cấu hình cục bộ...
              </div>
            </div>
          ) : (
            <Tabs
              activeKey={activeTab}
              onChange={(key) => setActiveTab(key as 'new-job' | 'channels')}
              items={[
                {
                  key: 'new-job',
                  label: (
                    <span>
                      <CloudDownloadOutlined style={{ marginRight: 6 }} />
                      Tác vụ mới
                    </span>
                  ),
                  children: (
                    <NewJobTab
                      settings={settings}
                      onSaveSettings={handleSaveSettings}
                      jobStatus={jobStatus}
                      logs={logs}
                      excelLocked={excelLocked}
                      onStartBatchJob={handleStartBatchJob}
                      onCancelJob={handleCancelJob}
                      onClearLogs={() => setLogs([])}
                      onRetryExportExcel={(key) => void handleRetryExportExcel(key)}
                      onDismissExcelLocked={() => setExcelLocked(null)}
                    />
                  ),
                },
                {
                  key: 'channels',
                  label: (
                    <span>
                      <FolderViewOutlined style={{ marginRight: 6 }} />
                      Kênh đã quét ({channels.length})
                    </span>
                  ),
                  children: (
                    <ChannelsTab
                      channels={channels}
                      loadingChannels={loadingChannels}
                      selectedChannelKey={selectedChannelKey}
                      channelDetail={channelDetail}
                      loadingDetail={loadingDetail}
                      detailError={detailError}
                      settings={settings}
                      jobRunning={jobStatus.running}
                      onRefreshChannels={refreshChannels}
                      onSelectChannel={loadChannelDetail}
                      onSelectiveJobStarted={() => setActiveTab('new-job')}
                    />
                  ),
                },
              ]}
            />
          )}
        </main>
      </div>
    </ConfigProvider>
  );
}
