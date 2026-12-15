import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  DatabaseOutlined,
  ForwardOutlined,
} from '@ant-design/icons';
import type { ReactNode } from 'react';
import type { DownloadStatus } from '../types';

interface StatusTagProps {
  status: DownloadStatus;
}

const STATUS_STYLE_MAP: Record<
  DownloadStatus,
  { label: string; background: string; color: string; icon: ReactNode }
> = {
  downloaded: {
    label: 'Đã tải',
    background: '#EDF3EC',
    color: '#346538',
    icon: <CheckCircleOutlined aria-hidden="true" />,
  },
  metadata_only: {
    label: 'Chỉ metadata',
    background: '#E1F3FE',
    color: '#1F6C9F',
    icon: <DatabaseOutlined aria-hidden="true" />,
  },
  skipped_archive: {
    label: 'Bỏ qua (Archive)',
    background: '#FBF3DB',
    color: '#956400',
    icon: <ForwardOutlined aria-hidden="true" />,
  },
  failed: {
    label: 'Lỗi',
    background: '#FDEBEC',
    color: '#9F2F2D',
    icon: <CloseCircleOutlined aria-hidden="true" />,
  },
};

export function StatusTag({ status }: StatusTagProps) {
  const cfg = STATUS_STYLE_MAP[status] ?? STATUS_STYLE_MAP.metadata_only;
  return (
    <span
      className="status-pill"
      style={{ backgroundColor: cfg.background, color: cfg.color }}
    >
      {cfg.icon}
      <span>{cfg.label}</span>
    </span>
  );
}
