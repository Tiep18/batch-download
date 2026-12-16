import {
  DownloadOutlined,
  FileExcelOutlined,
  FolderOpenOutlined,
  ReloadOutlined,
  SearchOutlined,
  SettingOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  Empty,
  Input,
  Modal,
  Select,
  Skeleton,
  Space,
  Spin,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useMemo, useState } from 'react';
import {
  ApiError,
  downloadSelected,
  exportChannelExcel,
  openPath,
  updateChannelExportTemplate,
} from '../api';
import type {
  AppSettings,
  ChannelMetadata,
  ChannelSummary,
  DownloadStatus,
  ExcelLockedNotice,
  ExportTemplate,
  VideoRecord,
} from '../types';
import { DEFAULT_EXPORT_TEMPLATE, normalizeExportTemplate } from '../types';
import { ExportTemplateFields } from './ExportTemplateFields';
import { StatusTag } from './StatusTag';

interface ChannelsTabProps {
  channels: ChannelSummary[];
  loadingChannels: boolean;
  selectedChannelKey: string | null;
  channelDetail: ChannelMetadata | null;
  loadingDetail: boolean;
  detailError: string | null;
  activeConfig: AppSettings;
  globalExportTemplate?: ExportTemplate;
  excelLocked: ExcelLockedNotice | null;
  jobRunning: boolean;
  onRefreshChannels: () => Promise<void>;
  onSelectChannel: (channelKey: string) => Promise<void>;
  onChannelUpdated: (metadata: ChannelMetadata) => void;
  onSelectiveJobStarted: () => void;
  onRetryExportExcel: (channelKey: string) => void;
  onDismissExcelLocked: () => void;
}

type StatusFilter = 'all' | DownloadStatus;

const numberFormatter = new Intl.NumberFormat('vi-VN');

function formatMetric(value: number | null | undefined): string {
  if (value === null || value === undefined) {
    return '—';
  }
  return numberFormatter.format(value);
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || seconds < 0) {
    return '—';
  }
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function safeHttpUrl(url: string | null | undefined): string | undefined {
  if (!url) {
    return undefined;
  }
  const trimmed = url.trim();
  return /^https?:\/\//i.test(trimmed) ? trimmed : undefined;
}

function formatActiveCookieLabel(config: AppSettings): string {
  if (config.cookie_source === 'file') {
    const file = config.cookies_file?.trim();
    return file ? `File (${file})` : 'File cookies.txt (chưa chọn file)';
  }
  if (config.cookie_source === 'browser') {
    return `Trình duyệt (${config.cookies_browser ?? 'chrome'})`;
  }
  return 'Không dùng';
}

export function ChannelsTab({
  channels,
  loadingChannels,
  selectedChannelKey,
  channelDetail,
  loadingDetail,
  detailError,
  activeConfig,
  globalExportTemplate,
  excelLocked,
  jobRunning,
  onRefreshChannels,
  onSelectChannel,
  onChannelUpdated,
  onSelectiveJobStarted,
  onRetryExportExcel,
  onDismissExcelLocked,
}: ChannelsTabProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [selectedVideoIds, setSelectedVideoIds] = useState<string[]>([]);
  const [actionError, setActionError] = useState<string | null>(null);
  const [excelLockedMessage, setExcelLockedMessage] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<
    'download' | 'export' | 'open-excel' | 'open-dir' | 'template-save' | 'template-reset' | null
  >(null);
  const [templateModalOpen, setTemplateModalOpen] = useState(false);
  const [templateDraft, setTemplateDraft] = useState<ExportTemplate>(() =>
    normalizeExportTemplate(null),
  );
  const [templateModalError, setTemplateModalError] = useState<string | null>(null);

  const selectedSummary = useMemo(
    () => channels.find((item) => item.channel_key === selectedChannelKey) ?? null,
    [channels, selectedChannelKey],
  );

  const allVideos = useMemo(() => {
    if (!channelDetail) {
      return [] as VideoRecord[];
    }
    return Object.values(channelDetail.videos);
  }, [channelDetail]);

  const filteredVideos = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allVideos.filter((video) => {
      if (statusFilter !== 'all' && video.status !== statusFilter) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        video.title.toLowerCase().includes(q) ||
        video.hashtags.toLowerCase().includes(q) ||
        video.video_id.toLowerCase().includes(q) ||
        video.description.toLowerCase().includes(q)
      );
    });
  }, [allVideos, searchQuery, statusFilter]);

  const kpiStats = useMemo(() => {
    let downloaded = 0;
    let totalViews = 0;
    let totalLikes = 0;
    for (const v of allVideos) {
      if (v.status === 'downloaded') {
        downloaded += 1;
      }
      totalViews += v.view_count ?? 0;
      totalLikes += v.like_count ?? 0;
    }
    return {
      total: allVideos.length,
      downloaded,
      totalViews,
      totalLikes,
    };
  }, [allVideos]);

  const handleChannelClick = async (channelKey: string) => {
    setSelectedVideoIds([]);
    setActionError(null);
    setActionSuccess(null);
    setExcelLockedMessage(null);
    setTemplateModalOpen(false);
    setTemplateModalError(null);
    await onSelectChannel(channelKey);
  };

  const hasChannelTemplate =
    channelDetail?.export_template !== null && channelDetail?.export_template !== undefined;

  const handleOpenTemplateModal = () => {
    if (!channelDetail) {
      return;
    }
    const inheritedTemplate =
      globalExportTemplate ?? activeConfig.export_template ?? DEFAULT_EXPORT_TEMPLATE;
    setTemplateDraft(
      normalizeExportTemplate(channelDetail.export_template ?? inheritedTemplate),
    );
    setTemplateModalError(null);
    setTemplateModalOpen(true);
  };

  const handleSaveChannelTemplate = async (nextTemplate: ExportTemplate | null) => {
    if (!channelDetail) {
      return;
    }
    setTemplateModalError(null);
    setActionError(null);
    setActionSuccess(null);
    setBusyAction(nextTemplate === null ? 'template-reset' : 'template-save');
    try {
      const res = await updateChannelExportTemplate(channelDetail.channel_key, nextTemplate);
      onChannelUpdated(res.metadata);
      setTemplateModalOpen(false);
      if (res.excel_locked_message) {
        onDismissExcelLocked();
        setExcelLockedMessage(res.excel_locked_message);
      } else {
        setExcelLockedMessage(null);
        onDismissExcelLocked();
        setActionSuccess(
          nextTemplate === null
            ? 'Đã chuyển kênh về dùng mẫu xuất Excel mặc định chung.'
            : res.excel_path
              ? `Đã lưu mẫu xuất Excel và xuất lại file: ${res.excel_path}`
              : 'Đã lưu mẫu xuất Excel riêng cho kênh.',
        );
      }
      await onRefreshChannels();
    } catch (err) {
      setTemplateModalError(
        err instanceof ApiError ? err.detail : 'Không thể lưu mẫu xuất Excel của kênh.',
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownloadSelected = async () => {
    if (!selectedChannelKey || selectedVideoIds.length === 0) {
      return;
    }
    setActionError(null);
    setActionSuccess(null);
    setBusyAction('download');
    try {
      await downloadSelected(selectedChannelKey, {
        video_ids: selectedVideoIds,
        quality: activeConfig.quality,
        sleep_min: activeConfig.sleep_min,
        sleep_max: activeConfig.sleep_max,
        cookie_source: activeConfig.cookie_source,
        cookies_file:
          activeConfig.cookie_source === 'file' ? activeConfig.cookies_file?.trim() || null : null,
        cookies_browser:
          activeConfig.cookie_source === 'browser'
            ? activeConfig.cookies_browser ?? 'chrome'
            : null,
      });
      setActionSuccess(`Đã khởi chạy tải ${selectedVideoIds.length} video đã chọn.`);
      setSelectedVideoIds([]);
      onSelectiveJobStarted();
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.detail : 'Không thể bắt đầu tải các video đã chọn.',
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleExportExcel = async () => {
    if (!selectedChannelKey) {
      return;
    }
    setActionError(null);
    setActionSuccess(null);
    setExcelLockedMessage(null);
    setBusyAction('export');
    try {
      const res = await exportChannelExcel(selectedChannelKey);
      onDismissExcelLocked();
      setActionSuccess(`Đã xuất lại file Excel: ${res.path}`);
      await onRefreshChannels();
    } catch (err) {
      if (err instanceof ApiError && err.status === 423) {
        setExcelLockedMessage(err.detail);
      } else {
        setActionError(err instanceof ApiError ? err.detail : 'Không thể xuất file Excel.');
      }
    } finally {
      setBusyAction(null);
    }
  };

  const handleOpenExcel = async () => {
    if (!selectedSummary) {
      return;
    }
    setActionError(null);
    setBusyAction('open-excel');
    const sep = selectedSummary.channel_dir.includes('\\') ? '\\' : '/';
    const excelPath = `${selectedSummary.channel_dir}${sep}${selectedSummary.channel_key}.xlsx`;
    try {
      await openPath(excelPath);
    } catch (err) {
      setActionError(
        err instanceof ApiError
          ? err.detail
          : 'Không tìm thấy file Excel. Hãy bấm Xuất lại Excel trước.',
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleOpenFolder = async () => {
    if (!selectedSummary) {
      return;
    }
    setActionError(null);
    setBusyAction('open-dir');
    try {
      await openPath(selectedSummary.channel_dir);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.detail : 'Không thể mở thư mục kênh.');
    } finally {
      setBusyAction(null);
    }
  };

  const columns: ColumnsType<VideoRecord> = [
    {
      title: 'Video / Mô tả',
      dataIndex: 'title',
      key: 'title',
      width: 320,
      render: (_value, record) => {
        const displayTitle = record.title || record.video_id;
        return (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
            <Tooltip title={record.description || displayTitle} placement="topLeft">
              <a
                href={safeHttpUrl(record.webpage_url)}
                target="_blank"
                rel="noreferrer"
                style={{
                  color: '#111111',
                  fontWeight: 600,
                  display: '-webkit-box',
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: 'vertical',
                  overflow: 'hidden',
                }}
              >
                {displayTitle}
              </a>
            </Tooltip>
            <span className="field-hint mono-num">{record.video_id}</span>
            {record.hashtags ? (
              <span
                className="field-hint"
                style={{
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  maxWidth: 290,
                }}
              >
                {record.hashtags}
              </span>
            ) : null}
          </div>
        );
      },
    },
    {
      title: 'Trạng thái',
      dataIndex: 'status',
      key: 'status',
      width: 160,
      render: (status: DownloadStatus, record) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <StatusTag status={status} />
          {record.error_note ? (
            <Tooltip title={record.error_note}>
              <span
                style={{
                  fontSize: 11,
                  color: '#9F2F2D',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  maxWidth: 145,
                }}
              >
                {record.error_note}
              </span>
            </Tooltip>
          ) : null}
        </div>
      ),
    },
    {
      title: 'Ngày đăng',
      dataIndex: 'upload_date',
      key: 'upload_date',
      width: 120,
      sorter: (a, b) => (a.upload_date ?? '').localeCompare(b.upload_date ?? ''),
      render: (val: string | null) => <span className="mono-num">{val || '—'}</span>,
    },
    {
      title: 'Thời lượng',
      dataIndex: 'duration',
      key: 'duration',
      width: 100,
      align: 'right',
      render: (val: number | null) => <span className="mono-num">{formatDuration(val)}</span>,
    },
    {
      title: 'Lượt xem',
      dataIndex: 'view_count',
      key: 'view_count',
      width: 120,
      align: 'right',
      sorter: (a, b) => (a.view_count ?? -1) - (b.view_count ?? -1),
      render: (val: number | null) => <span className="mono-num">{formatMetric(val)}</span>,
    },
    {
      title: 'Lượt thích',
      dataIndex: 'like_count',
      key: 'like_count',
      width: 115,
      align: 'right',
      sorter: (a, b) => (a.like_count ?? -1) - (b.like_count ?? -1),
      render: (val: number | null) => <span className="mono-num">{formatMetric(val)}</span>,
    },
    {
      title: 'Bình luận',
      dataIndex: 'comment_count',
      key: 'comment_count',
      width: 105,
      align: 'right',
      render: (val: number | null) => <span className="mono-num">{formatMetric(val)}</span>,
    },
    {
      title: 'Chia sẻ',
      dataIndex: 'repost_count',
      key: 'repost_count',
      width: 100,
      align: 'right',
      render: (val: number | null) => <span className="mono-num">{formatMetric(val)}</span>,
    },
  ];

  return (
    <div className="channels-grid">
      <aside className="surface-card-compact" aria-label="Danh sách kênh đã quét">
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginBottom: 12,
          }}
        >
          <Typography.Title level={5} style={{ margin: 0, color: '#111111' }}>
            Kênh đã quét ({channels.length})
          </Typography.Title>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => void onRefreshChannels()}
            loading={loadingChannels}
          >
            Làm mới
          </Button>
        </div>

        {loadingChannels && channels.length === 0 ? (
          <Skeleton active paragraph={{ rows: 5 }} />
        ) : channels.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="Chưa có kênh nào được quét. Hãy chạy tác vụ ở tab Tác vụ mới."
          />
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {channels.map((ch) => {
              const isSelected = ch.channel_key === selectedChannelKey;
              return (
                <button
                  key={ch.channel_key}
                  type="button"
                  onClick={() => void handleChannelClick(ch.channel_key)}
                  className={`channel-list-item${isSelected ? ' channel-list-item-active' : ''}`}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: 8,
                      marginBottom: 4,
                    }}
                  >
                    <strong style={{ color: '#111111', fontSize: 14 }}>
                      {ch.channel_name || ch.channel_key}
                    </strong>
                    <span
                      className="mono-num"
                      style={{
                        fontSize: 11,
                        textTransform: 'uppercase',
                        padding: '1px 6px',
                        borderRadius: 4,
                        backgroundColor: '#F1F0EC',
                        color: '#4F4E4A',
                      }}
                    >
                      {ch.platform}
                    </span>
                  </div>
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      fontSize: 12,
                      color: '#6B6A67',
                    }}
                  >
                    <span className="mono-num">
                      Đã tải {ch.downloaded_videos}/{ch.total_videos}
                    </span>
                    <span className="mono-num">{formatMetric(ch.total_views)} lượt xem</span>
                  </div>
                  <div className="field-hint mono-num" style={{ marginTop: 4 }}>
                    Cập nhật: {ch.updated_at}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </aside>

      <section className="surface-card" aria-label="Chi tiết kênh đã quét">
        {excelLocked ? (
          <Alert
            type="warning"
            showIcon
            icon={<FileExcelOutlined />}
            closable
            onClose={onDismissExcelLocked}
            message="File Excel đang bị khóa"
            description={
              <Space direction="vertical" size={6}>
                <span>{excelLocked.message}</span>
                <span>
                  Hãy đóng tệp Excel đang mở trên máy rồi bấm <strong>Xuất lại Excel</strong>.
                </span>
                {excelLocked.channel_key ? (
                  <div>
                    <Button
                      size="small"
                      icon={<FileExcelOutlined />}
                      onClick={() => onRetryExportExcel(excelLocked.channel_key!)}
                    >
                      Xuất lại Excel
                    </Button>
                  </div>
                ) : null}
              </Space>
            }
            style={{ marginBottom: 16, borderRadius: 6 }}
          />
        ) : null}

        {!selectedChannelKey ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="Chọn một kênh ở danh sách bên trái để xem danh sách video và tải chọn lọc."
          />
        ) : loadingDetail ? (
          <div style={{ padding: '48px 0', textAlign: 'center' }}>
            <Spin />
            <div className="field-hint" style={{ marginTop: 10 }}>
              Đang tải dữ liệu kênh...
            </div>
          </div>
        ) : detailError ? (
          <Alert type="error" showIcon message={detailError} style={{ borderRadius: 6 }} />
        ) : !channelDetail ? (
          <Empty description="Không có dữ liệu chi tiết cho kênh này." />
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'flex-start',
                gap: 12,
                flexWrap: 'wrap',
              }}
            >
              <div>
                <Typography.Title level={4} style={{ margin: 0, color: '#111111' }}>
                  {channelDetail.channel_name || channelDetail.channel_key}
                </Typography.Title>
                <div className="field-hint">
                  {safeHttpUrl(channelDetail.channel_url) ? (
                    <a
                      href={safeHttpUrl(channelDetail.channel_url)}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {channelDetail.channel_url}
                    </a>
                  ) : (
                    <span>{channelDetail.channel_url}</span>
                  )}
                </div>
                <div className="field-hint" style={{ marginTop: 4 }}>
                  Cookies đang áp dụng:{' '}
                  <strong className="mono-num">{formatActiveCookieLabel(activeConfig)}</strong> ·
                  Chất lượng: <strong className="mono-num">{activeConfig.quality}</strong>
                </div>
                <div className="field-hint" style={{ marginTop: 4 }}>
                  Mẫu xuất Excel:{' '}
                  <Tag color={hasChannelTemplate ? 'blue' : 'default'} style={{ marginInlineEnd: 0 }}>
                    {hasChannelTemplate ? 'Mẫu riêng của kênh' : 'Đang dùng mẫu mặc định chung'}
                  </Tag>
                </div>
              </div>

              <div className="toolbar-actions">
                <Button
                  type="primary"
                  icon={<DownloadOutlined />}
                  disabled={selectedVideoIds.length === 0 || jobRunning}
                  loading={busyAction === 'download'}
                  onClick={() => void handleDownloadSelected()}
                >
                  Tải các video đã tích chọn
                  {selectedVideoIds.length > 0 ? ` (${selectedVideoIds.length})` : ''}
                </Button>
                <Button
                  icon={<SettingOutlined />}
                  onClick={handleOpenTemplateModal}
                >
                  Mẫu xuất Excel
                </Button>
                <Button
                  icon={<FileExcelOutlined />}
                  loading={busyAction === 'export'}
                  onClick={() => void handleExportExcel()}
                >
                  Xuất lại Excel
                </Button>
                <Button
                  icon={<FileExcelOutlined />}
                  loading={busyAction === 'open-excel'}
                  onClick={() => void handleOpenExcel()}
                >
                  Mở file Excel
                </Button>
                <Button
                  icon={<FolderOpenOutlined />}
                  loading={busyAction === 'open-dir'}
                  onClick={() => void handleOpenFolder()}
                >
                  Mở thư mục kênh
                </Button>
              </div>
            </div>

            {excelLockedMessage ? (
              <Alert
                type="warning"
                showIcon
                icon={<FileExcelOutlined />}
                closable
                onClose={() => setExcelLockedMessage(null)}
                message="File Excel đang bị khóa"
                description={
                  <Space direction="vertical" size={6}>
                    <span>{excelLockedMessage}</span>
                    <span>
                      Hãy đóng tệp Excel đang mở trên máy rồi bấm <strong>Xuất lại Excel</strong>.
                    </span>
                    <div>
                      <Button
                        size="small"
                        icon={<FileExcelOutlined />}
                        loading={busyAction === 'export'}
                        onClick={() => void handleExportExcel()}
                      >
                        Xuất lại Excel
                      </Button>
                    </div>
                  </Space>
                }
                style={{ borderRadius: 6 }}
              />
            ) : null}

            {actionError ? (
              <Alert
                type="error"
                showIcon
                closable
                onClose={() => setActionError(null)}
                message={actionError}
                style={{ borderRadius: 6 }}
              />
            ) : null}

            {actionSuccess ? (
              <Alert
                type="success"
                showIcon
                closable
                onClose={() => setActionSuccess(null)}
                message={actionSuccess}
                style={{ borderRadius: 6 }}
              />
            ) : null}

            <div className="kpi-grid">
              <div className="kpi-card">
                <div className="kpi-label">Tổng video quét</div>
                <div className="kpi-value">{formatMetric(kpiStats.total)}</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Đã tải về máy</div>
                <div className="kpi-value" style={{ color: '#346538' }}>
                  {formatMetric(kpiStats.downloaded)}
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Tổng lượt xem</div>
                <div className="kpi-value">{formatMetric(kpiStats.totalViews)}</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Tổng lượt thích</div>
                <div className="kpi-value">{formatMetric(kpiStats.totalLikes)}</div>
              </div>
            </div>

            <div className="form-two-col">
              <div className="field-group" style={{ marginBottom: 0 }}>
                <label className="field-label" htmlFor="channel-video-search">
                  Tìm kiếm video theo tiêu đề, hashtag hoặc ID
                </label>
                <Input
                  id="channel-video-search"
                  prefix={<SearchOutlined style={{ color: '#6B6A67' }} />}
                  allowClear
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Nhập từ khóa tiêu đề, #hashtag hoặc video_id..."
                />
              </div>

              <div className="field-group" style={{ marginBottom: 0 }}>
                <label className="field-label" htmlFor="channel-status-filter">
                  Lọc theo trạng thái
                </label>
                <Select<StatusFilter>
                  id="channel-status-filter"
                  value={statusFilter}
                  onChange={setStatusFilter}
                  options={[
                    { value: 'all', label: 'Tất cả trạng thái' },
                    { value: 'downloaded', label: 'Đã tải' },
                    { value: 'metadata_only', label: 'Chỉ metadata' },
                    { value: 'skipped_archive', label: 'Bỏ qua (Archive)' },
                    { value: 'failed', label: 'Lỗi' },
                  ]}
                />
              </div>
            </div>

            <Table<VideoRecord>
              rowKey="video_id"
              dataSource={filteredVideos}
              columns={columns}
              size="middle"
              scroll={{ x: 980 }}
              pagination={{
                pageSize: 20,
                showSizeChanger: true,
                showTotal: (total) => `Tổng ${total} video`,
              }}
              rowSelection={{
                selectedRowKeys: selectedVideoIds,
                onChange: (keys) => setSelectedVideoIds(keys.map(String)),
                getCheckboxProps: (record) => ({
                  disabled: record.status === 'downloaded' && Boolean(record.local_file),
                }),
              }}
              locale={{
                emptyText: 'Không có video nào khớp điều kiện lọc hiện tại.',
              }}
            />

            <Modal
              title={`Mẫu xuất Excel — ${channelDetail.channel_name || channelDetail.channel_key}`}
              open={templateModalOpen}
              onCancel={() => {
                if (busyAction !== 'template-save' && busyAction !== 'template-reset') {
                  setTemplateModalOpen(false);
                }
              }}
              footer={[
                ...(hasChannelTemplate
                  ? [
                      <Button
                        key="reset"
                        danger
                        loading={busyAction === 'template-reset'}
                        disabled={busyAction === 'template-save'}
                        onClick={() => void handleSaveChannelTemplate(null)}
                      >
                        Dùng lại mẫu mặc định chung
                      </Button>,
                    ]
                  : []),
                <Button
                  key="cancel"
                  disabled={busyAction === 'template-save' || busyAction === 'template-reset'}
                  onClick={() => setTemplateModalOpen(false)}
                >
                  Hủy
                </Button>,
                <Button
                  key="save"
                  type="primary"
                  loading={busyAction === 'template-save'}
                  disabled={busyAction === 'template-reset'}
                  onClick={() => void handleSaveChannelTemplate(templateDraft)}
                >
                  Lưu &amp; Xuất lại Excel
                </Button>,
              ]}
            >
              <div style={{ marginBottom: 12 }}>
                <span className="field-hint">
                  {hasChannelTemplate
                    ? 'Kênh này đang dùng mẫu xuất Excel riêng.'
                    : 'Kênh này đang kế thừa mẫu mặc định chung (khởi tạo sẵn từ cấu hình mặc định).'}
                </span>
              </div>
              {templateModalError ? (
                <Alert
                  type="error"
                  showIcon
                  closable
                  onClose={() => setTemplateModalError(null)}
                  message={templateModalError}
                  style={{ marginBottom: 12, borderRadius: 6 }}
                />
              ) : null}
              <ExportTemplateFields
                idPrefix="channel-template"
                value={templateDraft}
                onChange={setTemplateDraft}
                disabled={busyAction === 'template-save' || busyAction === 'template-reset'}
              />
            </Modal>
          </div>
        )}
      </section>
    </div>
  );
}
