import {
  CheckOutlined,
  FolderOpenOutlined,
  InboxOutlined,
  SafetyCertificateOutlined,
  SaveOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  DatePicker,
  Input,
  InputNumber,
  Radio,
  Select,
  Space,
  Typography,
  Upload,
} from 'antd';
import type { UploadProps } from 'antd';
import type { Dayjs } from 'dayjs';
import { useState } from 'react';
import { ApiError, checkCookies, uploadCookies } from '../api';
import type {
  AppSettings,
  BatchJobRequest,
  BrowserName,
  CookieCheckResult,
  CookieSource,
  ExcelLockedNotice,
  JobMode,
  JobStatus,
  LogEntry,
  QualityPreset,
  YoutubeScope,
} from '../types';
import { normalizeExportTemplate } from '../types';
import { ExportTemplateFields } from './ExportTemplateFields';
import { LiveLogPanel } from './LiveLogPanel';

const TARGET_DOMAINS = ['tiktok.com', 'instagram.com', 'facebook.com', 'youtube.com'] as const;

interface NewJobTabProps {
  settings: AppSettings;
  activeConfig: AppSettings;
  onUpdateActiveConfig: (patch: Partial<AppSettings>) => void;
  onSaveSettings: (next: AppSettings) => Promise<void>;
  jobStatus: JobStatus;
  logs: LogEntry[];
  excelLocked: ExcelLockedNotice | null;
  onStartBatchJob: (payload: BatchJobRequest) => Promise<void>;
  onCancelJob: () => Promise<void>;
  onClearLogs: () => void;
  onRetryExportExcel: (channelKey: string) => void;
  onDismissExcelLocked: () => void;
}

export function NewJobTab({
  settings,
  activeConfig,
  onUpdateActiveConfig,
  onSaveSettings,
  jobStatus,
  logs,
  excelLocked,
  onStartBatchJob,
  onCancelJob,
  onClearLogs,
  onRetryExportExcel,
  onDismissExcelLocked,
}: NewJobTabProps) {
  const [urlsText, setUrlsText] = useState('');
  const [mode, setMode] = useState<JobMode>('metadata');
  const [limit, setLimit] = useState<number | null>(null);
  const [dateRange, setDateRange] = useState<[Dayjs | null, Dayjs | null] | null>(null);

  const [youtubeScope, setYoutubeScope] = useState<YoutubeScope>(settings.youtube_scope);
  const [outputDir, setOutputDir] = useState<string>(settings.output_dir);

  const quality = activeConfig.quality;
  const sleepMin = activeConfig.sleep_min;
  const sleepMax = activeConfig.sleep_max;
  const cookieSource = activeConfig.cookie_source;
  const cookiesFile = activeConfig.cookies_file ?? '';
  const cookiesBrowser: BrowserName = activeConfig.cookies_browser ?? 'chrome';
  const exportTemplate = normalizeExportTemplate(
    activeConfig.export_template ?? settings.export_template,
  );

  const [formError, setFormError] = useState<string | null>(null);
  const [settingsSavedNotice, setSettingsSavedNotice] = useState<string | null>(null);
  const [savingSettings, setSavingSettings] = useState(false);
  const [startingJob, setStartingJob] = useState(false);
  const [uploadingCookie, setUploadingCookie] = useState(false);
  const [checkingCookie, setCheckingCookie] = useState(false);
  const [cookieCheckResult, setCookieCheckResult] = useState<CookieCheckResult | null>(null);

  const buildSettingsPayload = (): AppSettings => ({
    output_dir: outputDir.trim() || 'output',
    quality,
    youtube_scope: youtubeScope,
    sleep_min: sleepMin,
    sleep_max: sleepMax,
    cookie_source: cookieSource,
    cookies_file: cookieSource === 'file' ? cookiesFile.trim() || null : activeConfig.cookies_file,
    cookies_browser:
      cookieSource === 'browser' ? cookiesBrowser : activeConfig.cookies_browser,
    export_template: exportTemplate,
  });

  const handleSaveDefaultSettings = async () => {
    setFormError(null);
    setSettingsSavedNotice(null);
    setSavingSettings(true);
    try {
      await onSaveSettings(buildSettingsPayload());
      setSettingsSavedNotice('Đã lưu cấu hình mặc định thành công.');
    } catch (err) {
      const msg = err instanceof ApiError ? err.detail : 'Không thể lưu cấu hình mặc định.';
      setFormError(msg);
    } finally {
      setSavingSettings(false);
    }
  };

  const handleStart = async () => {
    setFormError(null);
    const urls = urlsText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line.length > 0 && !line.startsWith('#'));

    if (urls.length === 0) {
      setFormError('Vui lòng nhập ít nhất một link kênh hoặc trang cá nhân.');
      return;
    }

    if (sleepMin < 0 || sleepMax < 0 || sleepMax < sleepMin) {
      setFormError('Độ trễ không hợp lệ: độ trễ tối đa phải lớn hơn hoặc bằng độ trễ tối thiểu.');
      return;
    }

    const payload: BatchJobRequest = {
      urls,
      mode,
      limit: limit && limit > 0 ? limit : null,
      date_from: dateRange?.[0] ? dateRange[0].format('YYYY-MM-DD') : null,
      date_to: dateRange?.[1] ? dateRange[1].format('YYYY-MM-DD') : null,
      youtube_scope: youtubeScope,
      quality,
      sleep_min: sleepMin,
      sleep_max: sleepMax,
      cookie_source: cookieSource,
      cookies_file: cookieSource === 'file' ? cookiesFile.trim() || null : null,
      cookies_browser: cookieSource === 'browser' ? cookiesBrowser : null,
      output_dir: outputDir.trim() || null,
    };

    setStartingJob(true);
    try {
      await onStartBatchJob(payload);
    } catch (err) {
      const msg = err instanceof ApiError ? err.detail : 'Không thể khởi chạy tác vụ.';
      setFormError(msg);
    } finally {
      setStartingJob(false);
    }
  };

  const handleCheckCookies = async () => {
    setFormError(null);
    if (cookieSource === 'none') {
      setCookieCheckResult({
        ok: false,
        message: 'Bạn đang chọn chế độ Không dùng cookies. Hãy chọn Từ file cookies.txt hoặc Từ trình duyệt để kiểm tra.',
        domain_counts: {
          'tiktok.com': 0,
          'instagram.com': 0,
          'facebook.com': 0,
          'youtube.com': 0,
        },
      });
      return;
    }

    setCheckingCookie(true);
    try {
      const result = await checkCookies({
        source: cookieSource,
        cookies_file: cookieSource === 'file' ? cookiesFile.trim() || null : null,
        cookies_browser: cookieSource === 'browser' ? cookiesBrowser : null,
      });
      setCookieCheckResult(result);
    } catch (err) {
      const msg = err instanceof ApiError ? err.detail : 'Kiểm tra cookies thất bại.';
      setCookieCheckResult({
        ok: false,
        message: msg,
        domain_counts: {
          'tiktok.com': 0,
          'instagram.com': 0,
          'facebook.com': 0,
          'youtube.com': 0,
        },
      });
    } finally {
      setCheckingCookie(false);
    }
  };

  const uploadProps: UploadProps = {
    name: 'file',
    multiple: false,
    maxCount: 1,
    accept: '.txt',
    showUploadList: false,
    customRequest: async (options) => {
      const rawFile = options.file as File;
      setUploadingCookie(true);
      setFormError(null);
      try {
        const res = await uploadCookies(rawFile);
        onUpdateActiveConfig({ cookie_source: 'file', cookies_file: res.path });
        setCookieCheckResult(null);
        options.onSuccess?.(res);
      } catch (err) {
        const msg = err instanceof ApiError ? err.detail : 'Tải lên file cookies.txt thất bại.';
        setFormError(msg);
        options.onError?.(err instanceof Error ? err : new Error(msg));
      } finally {
        setUploadingCookie(false);
      }
    },
  };

  return (
    <div className="new-job-grid">
      <section className="surface-card" aria-label="Cấu hình tác vụ mới">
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
              Thiết lập tác vụ quét &amp; tải
            </Typography.Title>
            <span className="field-hint">
              Hỗ trợ TikTok, Instagram, Facebook, YouTube — xử lý tuần tự an toàn theo hàng đợi
            </span>
          </div>
          <Button
            icon={<SaveOutlined />}
            onClick={handleSaveDefaultSettings}
            loading={savingSettings}
          >
            Lưu mặc định
          </Button>
        </div>

        {formError ? (
          <Alert
            type="error"
            showIcon
            closable
            onClose={() => setFormError(null)}
            message={formError}
            style={{ marginBottom: 16, borderRadius: 6 }}
          />
        ) : null}

        {settingsSavedNotice ? (
          <Alert
            type="success"
            showIcon
            icon={<CheckOutlined />}
            closable
            onClose={() => setSettingsSavedNotice(null)}
            message={settingsSavedNotice}
            style={{ marginBottom: 16, borderRadius: 6 }}
          />
        ) : null}

        <div className="field-group">
          <label className="field-label" htmlFor="urls-input">
            Danh sách link kênh / trang cá nhân (mỗi dòng 1 URL)
          </label>
          <Input.TextArea
            id="urls-input"
            rows={5}
            value={urlsText}
            onChange={(e) => setUrlsText(e.target.value)}
            placeholder={
              'https://www.tiktok.com/@tenkenh\nhttps://www.youtube.com/@tenkenh\nhttps://www.instagram.com/tenkenh/'
            }
            style={{ fontFamily: 'var(--font-mono)', fontSize: 13 }}
          />
          <span className="field-hint">Có thể dán nhiều link cùng lúc; dòng bắt đầu bằng # sẽ được bỏ qua.</span>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="mode-radio-group">
            Chế độ thực thi
          </label>
          <Radio.Group
            id="mode-radio-group"
            value={mode}
            onChange={(e) => setMode(e.target.value as JobMode)}
          >
            <Space direction="vertical" size={6}>
              <Radio value="metadata">Chỉ quét metadata (ra Excel)</Radio>
              <Radio value="download">Tải video + cập nhật Excel</Radio>
            </Space>
          </Radio.Group>
        </div>

        <div className="form-two-col">
          <div className="field-group">
            <label className="field-label" htmlFor="limit-input">
              Giới hạn số video mỗi kênh (tùy chọn)
            </label>
            <InputNumber
              id="limit-input"
              min={1}
              max={10000}
              style={{ width: '100%' }}
              value={limit}
              onChange={(val) => setLimit(typeof val === 'number' ? val : null)}
              placeholder="Không giới hạn"
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="date-range-input">
              Khoảng ngày đăng (tùy chọn)
            </label>
            <DatePicker.RangePicker
              id="date-range-input"
              style={{ width: '100%' }}
              format="YYYY-MM-DD"
              value={dateRange}
              onChange={(dates) => setDateRange(dates)}
              placeholder={['Từ ngày', 'Đến ngày']}
            />
          </div>
        </div>

        <div className="form-two-col">
          <div className="field-group">
            <label className="field-label" htmlFor="youtube-scope-select">
              Phạm vi YouTube
            </label>
            <Select<YoutubeScope>
              id="youtube-scope-select"
              value={youtubeScope}
              onChange={setYoutubeScope}
              options={[
                { value: 'shorts', label: 'Chỉ Shorts (mặc định)' },
                { value: 'all', label: 'Toàn bộ kênh' },
              ]}
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="quality-select">
              Chất lượng video
            </label>
            <Select<QualityPreset>
              id="quality-select"
              value={quality}
              onChange={(val) => onUpdateActiveConfig({ quality: val })}
              options={[
                { value: '1080p', label: '1080p (khuyên dùng)' },
                { value: 'best', label: 'Tốt nhất (Best)' },
                { value: '720p', label: '720p' },
                { value: '480p', label: '480p' },
              ]}
            />
          </div>
        </div>

        <div className="form-two-col">
          <div className="field-group">
            <label className="field-label" htmlFor="sleep-min-input">
              Độ trễ tối thiểu giữa video (giây)
            </label>
            <InputNumber
              id="sleep-min-input"
              min={0}
              max={120}
              step={0.5}
              style={{ width: '100%' }}
              value={sleepMin}
              onChange={(val) =>
                onUpdateActiveConfig({ sleep_min: typeof val === 'number' ? val : 0 })
              }
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="sleep-max-input">
              Độ trễ tối đa giữa video (giây)
            </label>
            <InputNumber
              id="sleep-max-input"
              min={0}
              max={120}
              step={0.5}
              style={{ width: '100%' }}
              value={sleepMax}
              onChange={(val) =>
                onUpdateActiveConfig({ sleep_max: typeof val === 'number' ? val : 0 })
              }
            />
          </div>
        </div>

        <div className="field-group">
          <label className="field-label" htmlFor="output-dir-input">
            Thư mục lưu kết quả
          </label>
          <Input
            id="output-dir-input"
            prefix={<FolderOpenOutlined style={{ color: '#6B6A67' }} />}
            value={outputDir}
            onChange={(e) => setOutputDir(e.target.value)}
            style={{ fontFamily: 'var(--font-mono)', fontSize: 13 }}
          />
          <span className="field-hint">
            Mỗi kênh lưu vào thư mục con riêng kèm file metadata.json, archive.txt và file Excel .xlsx.
          </span>
        </div>

        <div
          style={{
            borderTop: '1px solid #EAEAEA',
            paddingTop: 16,
            marginTop: 8,
          }}
        >
          <div style={{ marginBottom: 12 }}>
            <Typography.Title level={5} style={{ margin: 0, color: '#111111' }}>
              Mẫu xuất Excel mặc định
            </Typography.Title>
            <span className="field-hint">
              Áp dụng khi xuất file Excel (.xlsx) cho các kênh chưa cấu hình mẫu riêng (lưu qua nút
              Lưu mặc định).
            </span>
          </div>
          <ExportTemplateFields
            idPrefix="default-template"
            value={exportTemplate}
            onChange={(next) => onUpdateActiveConfig({ export_template: next })}
          />
        </div>

        <div
          style={{
            borderTop: '1px solid #EAEAEA',
            paddingTop: 16,
            marginTop: 8,
          }}
        >
          <div className="field-group">
            <label className="field-label" htmlFor="cookie-source-group">
              Cấu hình Cookies (khuyên dùng cho Facebook / Instagram)
            </label>
            <Radio.Group
              id="cookie-source-group"
              value={cookieSource}
              onChange={(e) => {
                const nextSource = e.target.value as CookieSource;
                if (nextSource === 'browser') {
                  onUpdateActiveConfig({
                    cookie_source: nextSource,
                    cookies_browser: activeConfig.cookies_browser ?? 'chrome',
                  });
                } else {
                  onUpdateActiveConfig({ cookie_source: nextSource });
                }
                setCookieCheckResult(null);
              }}
            >
              <Space wrap>
                <Radio value="none">Không dùng</Radio>
                <Radio value="file">Từ file cookies.txt</Radio>
                <Radio value="browser">Từ trình duyệt</Radio>
              </Space>
            </Radio.Group>
          </div>

          {cookieSource === 'file' ? (
            <div className="field-group">
              <label className="field-label" htmlFor="cookies-file-input">
                Đường dẫn file cookies.txt
              </label>
              <Input
                id="cookies-file-input"
                value={cookiesFile}
                onChange={(e) => onUpdateActiveConfig({ cookies_file: e.target.value })}
                placeholder=".secrets/cookies.txt"
                style={{ fontFamily: 'var(--font-mono)', fontSize: 13, marginBottom: 8 }}
              />
              <Upload.Dragger {...uploadProps} disabled={uploadingCookie}>
                <p className="ant-upload-drag-icon">
                  <InboxOutlined style={{ color: '#111111' }} />
                </p>
                <p className="ant-upload-text" style={{ fontSize: 13 }}>
                  {uploadingCookie
                    ? 'Đang tải lên cookies.txt...'
                    : 'Kéo thả file cookies.txt vào đây hoặc nhấn để chọn file'}
                </p>
                <p className="ant-upload-hint" style={{ fontSize: 12 }}>
                  File được lưu cục bộ an toàn vào thư mục .secrets/ trên máy của bạn
                </p>
              </Upload.Dragger>
            </div>
          ) : null}

          {cookieSource === 'browser' ? (
            <div className="field-group">
              <label className="field-label" htmlFor="cookies-browser-select">
                Trình duyệt nguồn trên Windows
              </label>
              <Select<BrowserName>
                id="cookies-browser-select"
                value={cookiesBrowser}
                onChange={(val) => onUpdateActiveConfig({ cookies_browser: val })}
                options={[
                  { value: 'chrome', label: 'Google Chrome' },
                  { value: 'edge', label: 'Microsoft Edge' },
                  { value: 'firefox', label: 'Mozilla Firefox' },
                ]}
              />
              <span className="field-hint">
                Trên Windows, Chrome/Edge có thể khóa hoặc mã hóa DPAPI; nếu lỗi hãy chuyển sang dùng file cookies.txt.
              </span>
            </div>
          ) : null}

          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <Button
              icon={<SafetyCertificateOutlined />}
              onClick={handleCheckCookies}
              loading={checkingCookie}
            >
              Kiểm tra nhanh trạng thái cookies
            </Button>
            <span className="field-hint">Kiểm tra cục bộ 4 domain, không gửi request mạng.</span>
          </div>

          {cookieCheckResult ? (
            <div style={{ marginTop: 12 }}>
              <Alert
                type={cookieCheckResult.ok ? 'success' : 'warning'}
                showIcon
                message={cookieCheckResult.message}
                description={
                  !cookieCheckResult.ok ? (
                    <div style={{ fontSize: 12, marginTop: 4 }}>
                      Hướng dẫn trên Windows: Cài tiện ích{' '}
                      <strong>Get cookies.txt LOCALLY</strong> trên Chrome/Edge, đăng nhập
                      Facebook/Instagram/TikTok rồi xuất file <code>cookies.txt</code> và chọn{' '}
                      <strong>Từ file cookies.txt</strong> để tải lên.
                    </div>
                  ) : null
                }
                style={{ borderRadius: 6 }}
              />
              <div className="cookie-domain-grid">
                {TARGET_DOMAINS.map((domain) => {
                  const count = cookieCheckResult.domain_counts[domain] ?? 0;
                  return (
                    <div key={domain} className="cookie-domain-chip">
                      <span className="mono-num">{domain}</span>
                      <strong
                        className="mono-num"
                        style={{ color: count > 0 ? '#346538' : '#6B6A67' }}
                      >
                        {count} cookie
                      </strong>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : null}
        </div>
      </section>

      <LiveLogPanel
        jobStatus={jobStatus}
        logs={logs}
        excelLocked={excelLocked}
        startingJob={startingJob}
        onStartJob={handleStart}
        onCancelJob={onCancelJob}
        onClearLogs={onClearLogs}
        onRetryExportExcel={onRetryExportExcel}
        onDismissExcelLocked={onDismissExcelLocked}
      />
    </div>
  );
}
