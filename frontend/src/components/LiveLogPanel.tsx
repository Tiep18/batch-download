import {
  ClearOutlined,
  FileExcelOutlined,
  PauseCircleOutlined,
  PlayCircleOutlined,
} from '@ant-design/icons';
import { Alert, Button, Progress, Space, Typography } from 'antd';
import { useEffect, useRef } from 'react';
import type { ExcelLockedNotice, JobStatus, LogEntry } from '../types';

interface LiveLogPanelProps {
  jobStatus: JobStatus;
  logs: LogEntry[];
  excelLocked: ExcelLockedNotice | null;
  startingJob: boolean;
  onStartJob: () => void;
  onCancelJob: () => void;
  onClearLogs: () => void;
  onRetryExportExcel?: (channelKey: string) => void;
  onDismissExcelLocked: () => void;
}

export function LiveLogPanel({
  jobStatus,
  logs,
  excelLocked,
  startingJob,
  onStartJob,
  onCancelJob,
  onClearLogs,
  onRetryExportExcel,
  onDismissExcelLocked,
}: LiveLogPanelProps) {
  const consoleRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = consoleRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [logs.length]);

  const channelPercent =
    jobStatus.channel_total > 0
      ? Math.min(100, Math.round((jobStatus.channel_index / jobStatus.channel_total) * 100))
      : 0;
  const videoPercent =
    jobStatus.video_total > 0
      ? Math.min(100, Math.round((jobStatus.video_index / jobStatus.video_total) * 100))
      : 0;

  return (
    <section className="surface-card sticky-panel" aria-label="Tiến độ và nhật ký xử lý">
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 12,
          marginBottom: 16,
          flexWrap: 'wrap',
        }}
      >
        <div>
          <Typography.Title level={5} style={{ margin: 0, color: '#111111' }}>
            Tiến độ &amp; Nhật ký trực tiếp
          </Typography.Title>
          <span className="field-hint">
            {jobStatus.running
              ? jobStatus.cancel_requested
                ? 'Đang yêu cầu dừng sau video hiện tại...'
                : 'Đang chạy tuần tự từng kênh...'
              : 'Sẵn sàng thực thi tác vụ mới'}
          </span>
        </div>

        <Space size={8}>
          {jobStatus.running ? (
            <Button
              danger
              icon={<PauseCircleOutlined />}
              onClick={onCancelJob}
              loading={jobStatus.cancel_requested}
            >
              Dừng
            </Button>
          ) : (
            <Button
              type="primary"
              icon={<PlayCircleOutlined />}
              onClick={onStartJob}
              loading={startingJob}
            >
              Bắt đầu
            </Button>
          )}
        </Space>
      </div>

      {excelLocked ? (
        <Alert
          type="warning"
          showIcon
          icon={<FileExcelOutlined />}
          closable
          onClose={onDismissExcelLocked}
          style={{ marginBottom: 14, borderRadius: 6 }}
          message="File Excel đang bị khóa"
          description={
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <span>{excelLocked.message}</span>
              <span>Vui lòng đóng file trong Excel rồi bấm Xuất lại Excel.</span>
              {excelLocked.channel_key && onRetryExportExcel ? (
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
            </div>
          }
        />
      ) : null}

      <div
        style={{
          backgroundColor: '#F9F9F8',
          border: '1px solid #EAEAEA',
          borderRadius: 6,
          padding: 12,
          marginBottom: 14,
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
          <span>Kênh đang xử lý</span>
          <span className="mono-num">
            {jobStatus.channel_index}/{jobStatus.channel_total}
          </span>
        </div>
        <Progress
          percent={channelPercent}
          showInfo={false}
          size="small"
          strokeColor="#111111"
          trailColor="#EAEAEA"
          style={{ marginBottom: 8 }}
        />

        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
          <span>Video trong kênh</span>
          <span className="mono-num">
            {jobStatus.video_total > 0
              ? `${jobStatus.video_index}/${jobStatus.video_total}`
              : jobStatus.video_index}
          </span>
        </div>
        <Progress
          percent={videoPercent}
          showInfo={false}
          size="small"
          strokeColor="#4F4E4A"
          trailColor="#EAEAEA"
          style={{ marginBottom: 10 }}
        />

        {jobStatus.current_url ? (
          <div
            className="field-hint"
            style={{
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
              marginBottom: 8,
            }}
            title={jobStatus.current_url}
          >
            Mục tiêu: <span className="mono-num">{jobStatus.current_url}</span>
          </div>
        ) : null}

        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(3, minmax(0, 1fr))',
            gap: 8,
            borderTop: '1px solid #EAEAEA',
            paddingTop: 8,
            fontSize: 12,
          }}
        >
          <div>
            <span style={{ color: '#6B6A67' }}>Thành công: </span>
            <strong className="mono-num" style={{ color: '#346538' }}>
              {jobStatus.succeeded}
            </strong>
          </div>
          <div>
            <span style={{ color: '#6B6A67' }}>Bỏ qua: </span>
            <strong className="mono-num" style={{ color: '#956400' }}>
              {jobStatus.skipped}
            </strong>
          </div>
          <div>
            <span style={{ color: '#6B6A67' }}>Lỗi: </span>
            <strong className="mono-num" style={{ color: '#9F2F2D' }}>
              {jobStatus.failed}
            </strong>
          </div>
        </div>
      </div>

      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: 8,
        }}
      >
        <span className="field-label">Nhật ký thời gian thực (tối đa 500 dòng)</span>
        <Button
          size="small"
          type="text"
          icon={<ClearOutlined />}
          onClick={onClearLogs}
          disabled={logs.length === 0}
        >
          Xóa log
        </Button>
      </div>

      <div
        ref={consoleRef}
        className="log-console"
        role="log"
        aria-live="polite"
        aria-label="Nhật ký tiến trình"
      >
        {logs.length === 0 ? (
          <div style={{ color: '#6B6A67', padding: '12px 4px' }}>
            Chưa có sự kiện nào. Nhập link kênh và nhấn Bắt đầu để theo dõi tiến trình.
          </div>
        ) : (
          logs.map((entry) => (
            <div key={entry.id} className="log-line">
              <span className="log-time">{entry.timestamp}</span>
              <span className={`log-msg-${entry.level}`}>{entry.message}</span>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
