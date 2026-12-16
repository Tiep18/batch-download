import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../../App';
import type { AppSettings, ChannelMetadata, ChannelSummary, JobStatus } from '../../types';

type EventSourceListener = (event: MessageEvent<string>) => void;

class MockEventSource {
  static instances: MockEventSource[] = [];
  url: string;
  onmessage: EventSourceListener | null = null;
  onerror: ((ev: Event) => void) | null = null;
  closed = false;
  private listeners = new Map<string, Set<EventSourceListener>>();

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, cb: EventSourceListener) {
    const set = this.listeners.get(type) ?? new Set<EventSourceListener>();
    set.add(cb);
    this.listeners.set(type, set);
  }

  removeEventListener(type: string, cb: EventSourceListener) {
    this.listeners.get(type)?.delete(cb);
  }

  emitMessage(payload: unknown) {
    const ev = new MessageEvent('message', {
      data: JSON.stringify(payload),
    });
    if (this.onmessage) {
      this.onmessage(ev);
    }
    this.listeners.get('message')?.forEach((cb) => cb(ev));
  }

  close() {
    this.closed = true;
  }
}

const defaultSettings: AppSettings = {
  output_dir: 'output',
  quality: '1080p',
  youtube_scope: 'shorts',
  sleep_min: 2,
  sleep_max: 5,
  cookie_source: 'none',
  cookies_file: null,
  cookies_browser: null,
};

const idleStatus: JobStatus = {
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

const sampleChannels: ChannelSummary[] = [
  {
    channel_key: 'tiktok_shop_vn',
    platform: 'tiktok',
    channel_name: 'Shop VN',
    channel_url: 'https://www.tiktok.com/@shopvn',
    total_videos: 2,
    downloaded_videos: 1,
    total_views: 15000,
    total_likes: 1200,
    updated_at: '2026-12-15 21:00:00',
    channel_dir: 'output/tiktok_shop_vn',
    excel_exists: true,
  },
];

const sampleChannelDetail: ChannelMetadata = {
  channel_key: 'tiktok_shop_vn',
  platform: 'tiktok',
  channel_slug: 'shop_vn',
  channel_name: 'Shop VN',
  channel_url: 'https://www.tiktok.com/@shopvn',
  updated_at: '2026-12-15 21:00:00',
  videos: {
    vid_001: {
      video_id: 'vid_001',
      local_file: '20261215_vid_001_demo.mp4',
      title: 'Video đã tải sẵn',
      description: 'Mô tả video 1',
      hashtags: '#shopvn #review',
      upload_date: '2026-12-15',
      duration: 45,
      view_count: 10000,
      like_count: 800,
      comment_count: 50,
      repost_count: 12,
      platform: 'tiktok',
      channel_name: 'Shop VN',
      webpage_url: 'https://www.tiktok.com/@shopvn/video/vid_001',
      status: 'downloaded',
      error_note: '',
      scraped_at: '2026-12-15 20:55:00',
    },
    vid_002: {
      video_id: 'vid_002',
      local_file: null,
      title: 'Video chưa tải cần chọn',
      description: 'Mô tả video 2',
      hashtags: '#sale #unbox',
      upload_date: '2026-12-14',
      duration: 30,
      view_count: 5000,
      like_count: 400,
      comment_count: 20,
      repost_count: 5,
      platform: 'tiktok',
      channel_name: 'Shop VN',
      webpage_url: 'https://www.tiktok.com/@shopvn/video/vid_002',
      status: 'metadata_only',
      error_note: '',
      scraped_at: '2026-12-15 20:56:00',
    },
  },
};

function makeJsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Social Batch Downloader App', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    MockEventSource.instances = [];
    vi.stubGlobal('EventSource', MockEventSource);

    fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url === '/api/settings' && method === 'GET') {
        return makeJsonResponse(defaultSettings);
      }
      if (url === '/api/settings' && method === 'PUT') {
        const body = init?.body ? JSON.parse(String(init.body)) : defaultSettings;
        return makeJsonResponse(body);
      }
      if (url === '/api/jobs/status' && method === 'GET') {
        return makeJsonResponse(idleStatus);
      }
      if (url === '/api/channels' && method === 'GET') {
        return makeJsonResponse(sampleChannels);
      }
      if (url === '/api/channels/tiktok_shop_vn' && method === 'GET') {
        return makeJsonResponse(sampleChannelDetail);
      }
      if (url === '/api/jobs' && method === 'POST') {
        return makeJsonResponse({ job_id: 'job_abc123' });
      }
      if (url === '/api/cookies/check' && method === 'POST') {
        return makeJsonResponse({
          ok: true,
          message: 'Đã kiểm tra cookies cục bộ (tiktok.com: 4, youtube.com: 6).',
          domain_counts: {
            'tiktok.com': 4,
            'instagram.com': 0,
            'facebook.com': 2,
            'youtube.com': 6,
          },
        });
      }
      if (url === '/api/channels/tiktok_shop_vn/download-selected' && method === 'POST') {
        return makeJsonResponse({ job_id: 'sel_001' });
      }
      if (url === '/api/channels/tiktok_shop_vn/export-excel' && method === 'POST') {
        return makeJsonResponse({ ok: true, path: 'output/tiktok_shop_vn/tiktok_shop_vn.xlsx' });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it('hiển thị giao diện tiếng Việt với 2 tab Tác vụ mới và Kênh đã quét', async () => {
    render(<App />);

    expect(await screen.findByText(/^Tác vụ mới$/i)).toBeInTheDocument();
    expect(screen.getByText(/Kênh đã quét/i)).toBeInTheDocument();
  });

  it('gửi POST /api/jobs đúng payload mặc định (youtube_scope: shorts, quality: 1080p) và hiển thị log SSE', async () => {
    const user = userEvent.setup();
    render(<App />);

    const urlTextarea = await screen.findByLabelText(/Danh sách link kênh/i);
    await user.type(
      urlTextarea,
      'https://www.tiktok.com/@shopvn\nhttps://www.youtube.com/@shortsdemo',
    );

    const startButton = screen.getByText('Bắt đầu').closest('button')!;
    await user.click(startButton);

    await waitFor(() => {
      const postJobCall = fetchMock.mock.calls.find(
        ([url, init]) => url === '/api/jobs' && init?.method === 'POST',
      );
      expect(postJobCall).toBeDefined();
      const body = JSON.parse(String(postJobCall![1]!.body));
      expect(body.urls).toEqual([
        'https://www.tiktok.com/@shopvn',
        'https://www.youtube.com/@shortsdemo',
      ]);
      expect(body.youtube_scope).toBe('shorts');
      expect(body.quality).toBe('1080p');
    });

    expect(MockEventSource.instances.length).toBeGreaterThan(0);
    const es = MockEventSource.instances[0];
    act(() => {
      es.emitMessage({
        type: 'log',
        level: 'info',
        message: 'Đang xử lý kênh (1/2): https://www.tiktok.com/@shopvn',
      });
    });

    expect(
      await screen.findByText(/Đang xử lý kênh \(1\/2\): https:\/\/www\.tiktok\.com\/@shopvn/i),
    ).toBeInTheDocument();

    act(() => {
      es.emitMessage({
        type: 'status',
        ...idleStatus,
        running: true,
        video_index: 3,
        video_total: 0,
      });
    });
    expect(await screen.findByText('3')).toBeInTheDocument();
    expect(screen.queryByText('3/0')).not.toBeInTheDocument();
  });

  it('kiểm tra nhanh cookies gọi POST /api/cookies/check và hiển thị đếm theo domain hoặc hướng dẫn cookies.txt khi lỗi', async () => {
    const user = userEvent.setup();
    render(<App />);

    const browserRadio = await screen.findByLabelText(/Từ trình duyệt/i);
    await user.click(browserRadio);

    const checkBtn = screen.getByText(/Kiểm tra nhanh trạng thái cookies/i).closest('button')!;
    await user.click(checkBtn);

    await waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([url, init]) => url === '/api/cookies/check' && init?.method === 'POST',
      );
      expect(call).toBeDefined();
    });

    expect(await screen.findByText(/^tiktok\.com$/i)).toBeInTheDocument();
    expect(screen.getByText(/^youtube\.com$/i)).toBeInTheDocument();

    fetchMock.mockImplementationOnce(async () =>
      makeJsonResponse({
        ok: false,
        message: 'Không thể giải mã cookies từ trình duyệt chrome do DPAPI.',
        domain_counts: {
          'tiktok.com': 0,
          'instagram.com': 0,
          'facebook.com': 0,
          'youtube.com': 0,
        },
      }),
    );

    await user.click(checkBtn);
    expect(await screen.findByText(/Get cookies\.txt LOCALLY/i)).toBeInTheDocument();
  });

  it('chọn kênh ở tab Kênh đã quét, tích chọn video và gọi download-selected đúng video_ids', async () => {
    const user = userEvent.setup();
    render(<App />);

    const channelsTab = await screen.findByText(/Kênh đã quét/i);
    await user.click(channelsTab);

    const channelItem = await screen.findByText('Shop VN');
    await user.click(channelItem);

    const rowTitle = await screen.findByText('Video chưa tải cần chọn');
    const row = rowTitle.closest('tr');
    expect(row).not.toBeNull();
    const checkbox = within(row as HTMLElement).getByRole('checkbox');
    await user.click(checkbox);

    const downloadSelectedBtn = screen.getByText(/Tải các video đã tích chọn/i).closest('button')!;
    await user.click(downloadSelectedBtn);

    await waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([url, init]) =>
          url === '/api/channels/tiktok_shop_vn/download-selected' && init?.method === 'POST',
      );
      expect(call).toBeDefined();
      const body = JSON.parse(String(call![1]!.body));
      expect(body.video_ids).toEqual(['vid_002']);
    });
  });

  it('hiển thị thông báo đóng Excel khi API export-excel trả về 423', async () => {
    const user = userEvent.setup();
    render(<App />);

    const channelsTab = await screen.findByText(/Kênh đã quét/i);
    await user.click(channelsTab);

    const channelItem = await screen.findByText('Shop VN');
    await user.click(channelItem);
    await screen.findByText('Video chưa tải cần chọn');

    fetchMock.mockImplementationOnce(async () =>
      makeJsonResponse(
        {
          detail:
            'Không thể ghi file Excel vì file đang được mở trong Excel. Vui lòng đóng file rồi thử lại.',
        },
        423,
      ),
    );

    const exportBtn = screen.getByText('Xuất lại Excel').closest('button')!;
    await user.click(exportBtn);

    expect(await screen.findByText(/đang được mở trong Excel/i)).toBeInTheDocument();
  });

  it('truyền cấu hình cookies & chất lượng vừa chỉnh ở Tab 1 (chưa bấm Lưu mặc định) sang tải chọn lọc ở Tab 2', async () => {
    const user = userEvent.setup();
    render(<App />);

    const browserRadio = await screen.findByLabelText(/Từ trình duyệt/i);
    await user.click(browserRadio);

    const channelsTab = screen.getByText(/Kênh đã quét/i);
    await user.click(channelsTab);

    const channelItem = await screen.findByText('Shop VN');
    await user.click(channelItem);

    expect(await screen.findByText(/Cookies đang áp dụng:/i)).toBeInTheDocument();
    expect(screen.getByText(/Trình duyệt \(chrome\)/i)).toBeInTheDocument();

    const rowTitle = await screen.findByText('Video chưa tải cần chọn');
    const row = rowTitle.closest('tr')!;
    await user.click(within(row).getByRole('checkbox'));

    const downloadSelectedBtn = screen.getByText(/Tải các video đã tích chọn/i).closest('button')!;
    await user.click(downloadSelectedBtn);

    await waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([url, init]) =>
          url === '/api/channels/tiktok_shop_vn/download-selected' && init?.method === 'POST',
      );
      expect(call).toBeDefined();
      const body = JSON.parse(String(call![1]!.body));
      expect(body.video_ids).toEqual(['vid_002']);
      expect(body.cookie_source).toBe('browser');
      expect(body.cookies_browser).toBe('chrome');
    });
  });

  it('hiển thị cảnh báo excel_locked từ SSE ngay trên Tab 2 với nút Xuất lại Excel và xóa kênh đang chọn khi đổi output_dir', async () => {
    const user = userEvent.setup();
    render(<App />);

    const channelsTab = await screen.findByText(/Kênh đã quét/i);
    await user.click(channelsTab);

    const channelItem = await screen.findByText('Shop VN');
    await user.click(channelItem);
    await screen.findByText('Video chưa tải cần chọn');

    const es = MockEventSource.instances[0];
    act(() => {
      es.emitMessage({
        type: 'excel_locked',
        channel_key: 'tiktok_shop_vn',
        channel_dir: 'output/tiktok_shop_vn',
        message: 'Cannot overwrite tiktok_shop_vn.xlsx; close Excel.',
      });
    });

    const detailPanel = screen.getByLabelText('Chi tiết kênh đã quét');
    const lockedAlertText = await within(detailPanel).findByText(
      /Cannot overwrite tiktok_shop_vn\.xlsx/i,
    );
    const lockedAlert = lockedAlertText.closest('[role="alert"]') as HTMLElement;
    expect(lockedAlert).not.toBeNull();
    const retryBtn = within(lockedAlert).getByRole('button', { name: /Xuất lại Excel/i });
    await user.click(retryBtn);

    await waitFor(() => {
      const exportCall = fetchMock.mock.calls.find(
        ([url, init]) =>
          url === '/api/channels/tiktok_shop_vn/export-excel' && init?.method === 'POST',
      );
      expect(exportCall).toBeDefined();
    });

    // Switch back to Tab 1, change output_dir, save defaults -> selected channel on Tab 2 should be cleared
    await user.click(screen.getByText(/^Tác vụ mới$/i));
    const outputInput = await screen.findByLabelText(/Thư mục lưu kết quả/i);
    await user.clear(outputInput);
    await user.type(outputInput, 'output_v2');
    await user.click(screen.getByText('Lưu mặc định').closest('button')!);

    await waitFor(() => {
      const putCall = fetchMock.mock.calls.find(
        ([url, init]) => url === '/api/settings' && init?.method === 'PUT',
      );
      expect(putCall).toBeDefined();
    });

    await user.click(screen.getByRole('tab', { name: /Kênh đã quét/i }));
    expect(
      await within(screen.getByLabelText('Chi tiết kênh đã quét')).findByText(
        /Chọn một kênh ở danh sách bên trái để xem danh sách video/i,
      ),
    ).toBeInTheDocument();
  });

  it('hiển thị và lưu Mẫu xuất Excel mặc định ở tab Tác vụ mới qua PUT /api/settings', async () => {
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByText(/Mẫu xuất Excel mặc định/i)).toBeInTheDocument();

    const commentInput = screen.getByLabelText(/Comment mặc định/i);
    const suffixInput = screen.getByLabelText(/Hậu tố mô tả/i);
    const tagsInput = screen.getByLabelText(/Tag bổ sung/i);
    const maxDurationInput = screen.getByLabelText(/Thời lượng tối đa \(giây\)/i);

    await user.type(commentInput, 'Link mua tại đây');
    await user.type(suffixInput, 'Theo dõi kênh nhé');
    await user.type(tagsInput, '#affiliate, #review');
    await user.type(maxDurationInput, '60');

    await user.click(screen.getByText('Lưu mặc định').closest('button')!);

    await waitFor(() => {
      const putCall = fetchMock.mock.calls.find(
        ([url, init]) => url === '/api/settings' && init?.method === 'PUT',
      );
      expect(putCall).toBeDefined();
      const body = JSON.parse(String(putCall![1]!.body));
      expect(body.export_template).toEqual({
        default_comment: 'Link mua tại đây',
        description_suffix: 'Theo dõi kênh nhé',
        extra_tags: '#affiliate, #review',
        max_duration_seconds: 60,
      });
    });
  });

  it('cấu hình Mẫu xuất Excel riêng cho kênh, xử lý excel_locked_message không mất state và khôi phục về mặc định chung', async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByText(/Kênh đã quét/i));
    await user.click(await screen.findByText('Shop VN'));
    await screen.findByText('Video chưa tải cần chọn');

    const detailPanel = screen.getByLabelText('Chi tiết kênh đã quét');
    expect(within(detailPanel).getByText(/Đang dùng mẫu mặc định chung/i)).toBeInTheDocument();

    await user.click(within(detailPanel).getByRole('button', { name: /Mẫu xuất Excel/i }));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByRole('button', { name: /Dùng lại mẫu mặc định chung/i })).toBeNull();

    await user.type(within(dialog).getByLabelText(/Comment mặc định/i), 'Comment riêng');
    await user.type(within(dialog).getByLabelText(/Hậu tố mô tả/i), 'Hậu tố riêng');
    await user.type(within(dialog).getByLabelText(/Tag bổ sung/i), '#dealhot');
    await user.type(within(dialog).getByLabelText(/Thời lượng tối đa \(giây\)/i), '90');

    const savedTemplate = {
      default_comment: 'Comment riêng',
      description_suffix: 'Hậu tố riêng',
      extra_tags: '#dealhot',
      max_duration_seconds: 90,
    };

    fetchMock.mockImplementationOnce(async () =>
      makeJsonResponse({
        metadata: {
          ...sampleChannelDetail,
          export_template: savedTemplate,
        },
        excel_path: null,
        excel_locked_message: 'File tiktok_shop_vn.xlsx đang được mở trong Excel.',
      }),
    );

    await user.click(within(dialog).getByRole('button', { name: /Lưu & Xuất lại Excel/i }));

    await waitFor(() => {
      const putCall = fetchMock.mock.calls.find(
        ([url, init]) =>
          url === '/api/channels/tiktok_shop_vn/export-template' && init?.method === 'PUT',
      );
      expect(putCall).toBeDefined();
      expect(JSON.parse(String(putCall![1]!.body))).toEqual({
        export_template: savedTemplate,
      });
    });

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    expect(within(detailPanel).getByText(/Mẫu riêng của kênh/i)).toBeInTheDocument();
    const lockedAlertText = await within(detailPanel).findByText(
      /File tiktok_shop_vn\.xlsx đang được mở trong Excel\./i,
    );
    const lockedAlert = lockedAlertText.closest('[role="alert"]') as HTMLElement;
    expect(lockedAlert).not.toBeNull();
    expect(detailPanel.querySelector('.ant-alert-error')).toBeNull();

    await user.click(within(lockedAlert).getByRole('button', { name: /Xuất lại Excel/i }));

    await waitFor(() => {
      const exportCall = fetchMock.mock.calls.find(
        ([url, init]) =>
          url === '/api/channels/tiktok_shop_vn/export-excel' && init?.method === 'POST',
      );
      expect(exportCall).toBeDefined();
    });
    expect(within(detailPanel).getByText(/Mẫu riêng của kênh/i)).toBeInTheDocument();

    // Re-open modal and verify saved values are preserved + reset to global default
    await user.click(within(detailPanel).getByRole('button', { name: /Mẫu xuất Excel/i }));
    const reopenedDialog = await screen.findByRole('dialog');
    expect(within(reopenedDialog).getByLabelText(/Comment mặc định/i)).toHaveValue('Comment riêng');

    fetchMock.mockImplementationOnce(async () =>
      makeJsonResponse({
        metadata: {
          ...sampleChannelDetail,
          export_template: null,
        },
        excel_path: 'output/tiktok_shop_vn/tiktok_shop_vn.xlsx',
        excel_locked_message: null,
      }),
    );

    await user.click(
      within(reopenedDialog).getByRole('button', { name: /Dùng lại mẫu mặc định chung/i }),
    );

    await waitFor(() => {
      const resetCall = fetchMock.mock.calls.filter(
        ([url, init]) =>
          url === '/api/channels/tiktok_shop_vn/export-template' && init?.method === 'PUT',
      )[1];
      expect(resetCall).toBeDefined();
      expect(JSON.parse(String(resetCall![1]!.body))).toEqual({ export_template: null });
    });

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(within(detailPanel).getByText(/Đang dùng mẫu mặc định chung/i)).toBeInTheDocument();
  });

  it('không rò rỉ bản nháp Mẫu xuất Excel mặc định chưa lưu sang modal Mẫu xuất Excel của kênh kế thừa', async () => {
    const user = userEvent.setup();
    const persistedTemplate = {
      default_comment: 'Comment đã lưu',
      description_suffix: 'Hậu tố đã lưu',
      extra_tags: '#saved',
      max_duration_seconds: 45,
    };
    fetchMock.mockImplementationOnce(async () =>
      makeJsonResponse({
        ...defaultSettings,
        export_template: persistedTemplate,
      }),
    );

    render(<App />);

    const commentInput = await screen.findByLabelText(/Comment mặc định/i);
    const suffixInput = screen.getByLabelText(/Hậu tố mô tả/i);
    const tagsInput = screen.getByLabelText(/Tag bổ sung/i);
    const maxDurationInput = screen.getByLabelText(/Thời lượng tối đa \(giây\)/i);

    await user.clear(commentInput);
    await user.type(commentInput, 'Nháp chưa lưu');
    await user.clear(suffixInput);
    await user.type(suffixInput, 'Hậu tố nháp');
    await user.clear(tagsInput);
    await user.type(tagsInput, '#unsaved');
    await user.clear(maxDurationInput);
    await user.type(maxDurationInput, '120');

    // Switch to Channels tab WITHOUT clicking "Lưu mặc định"
    await user.click(screen.getByRole('tab', { name: /Kênh đã quét/i }));
    await user.click(await screen.findByText('Shop VN'));
    await screen.findByText('Video chưa tải cần chọn');

    const detailPanel = screen.getByLabelText('Chi tiết kênh đã quét');
    await user.click(within(detailPanel).getByRole('button', { name: /Mẫu xuất Excel/i }));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByLabelText(/Comment mặc định/i)).toHaveValue('Comment đã lưu');
    expect(within(dialog).getByLabelText(/Hậu tố mô tả/i)).toHaveValue('Hậu tố đã lưu');
    expect(within(dialog).getByLabelText(/Tag bổ sung/i)).toHaveValue('#saved');
    expect(within(dialog).getByLabelText(/Thời lượng tối đa \(giây\)/i)).toHaveValue('45');
  });

  it('không khôi phục channelDetail khi đổi output_dir trong lúc updateChannelExportTemplate đang chờ và không chồng chéo cảnh báo khóa Excel', async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole('tab', { name: /Kênh đã quét/i }));
    await user.click(await screen.findByText('Shop VN'));
    await screen.findByText('Video chưa tải cần chọn');

    // Emit SSE excel_locked banner first, then trigger template save returning excel_locked_message
    const es = MockEventSource.instances[0];
    act(() => {
      es.emitMessage({
        type: 'excel_locked',
        channel_key: 'tiktok_shop_vn',
        channel_dir: 'output/tiktok_shop_vn',
        message: 'Cảnh báo khóa cũ từ SSE',
      });
    });
    const detailPanel = screen.getByLabelText('Chi tiết kênh đã quét');
    expect(await within(detailPanel).findByText(/Cảnh báo khóa cũ từ SSE/i)).toBeInTheDocument();

    await user.click(within(detailPanel).getByRole('button', { name: /Mẫu xuất Excel/i }));
    const dialog = await screen.findByRole('dialog');

    let resolveLockedPut!: (res: Response) => void;
    const baseFetchImpl = fetchMock.getMockImplementation()!;
    let putMode: 'locked' | 'stale' = 'locked';

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url === '/api/channels/tiktok_shop_vn/export-template' && method === 'PUT') {
        if (putMode === 'locked') {
          return makeJsonResponse({
            metadata: {
              ...sampleChannelDetail,
              export_template: {
                default_comment: '',
                description_suffix: '',
                extra_tags: '',
                max_duration_seconds: null,
              },
            },
            excel_path: null,
            excel_locked_message: 'File đang khóa khi lưu mẫu kênh.',
          });
        }
        return await new Promise<Response>((resolve) => {
          resolveLockedPut = resolve;
        });
      }
      return baseFetchImpl(input, init);
    });

    await user.click(within(dialog).getByRole('button', { name: /Lưu & Xuất lại Excel/i }));

    expect(
      await within(detailPanel).findByText(/File đang khóa khi lưu mẫu kênh\./i),
    ).toBeInTheDocument();
    expect(within(detailPanel).queryByText(/Cảnh báo khóa cũ từ SSE/i)).toBeNull();
    expect(within(detailPanel).getAllByText(/File Excel đang bị khóa/i)).toHaveLength(1);

    // Now test stale response after output_dir changes clears selection (selectedChannelKeyRef.current === null)
    putMode = 'stale';
    await user.click(within(detailPanel).getByRole('button', { name: /Mẫu xuất Excel/i }));
    const secondDialog = await screen.findByRole('dialog');
    await user.click(within(secondDialog).getByRole('button', { name: /Lưu & Xuất lại Excel/i }));

    // While PUT is still pending, switch to Tab 1 and save a new output_dir (clearing selectedChannelKey)
    await user.click(screen.getByRole('tab', { name: /Tác vụ mới/i }));
    const outputInput = await screen.findByLabelText(/Thư mục lưu kết quả/i);
    await user.clear(outputInput);
    await user.type(outputInput, 'output_v2');
    await user.click(screen.getByText('Lưu mặc định').closest('button')!);

    await waitFor(() => {
      const putSettingsCall = fetchMock.mock.calls.find(
        ([url, init]) => url === '/api/settings' && init?.method === 'PUT',
      );
      expect(putSettingsCall).toBeDefined();
    });

    // Resolve the stale PUT /export-template after selection was cleared
    await act(async () => {
      resolveLockedPut(
        makeJsonResponse({
          metadata: {
            ...sampleChannelDetail,
            channel_name: 'Stale Repopulated Shop',
          },
          excel_path: 'output/tiktok_shop_vn/tiktok_shop_vn.xlsx',
          excel_locked_message: null,
        }),
      );
    });

    await user.click(screen.getByRole('tab', { name: /Kênh đã quét/i }));
    expect(
      await within(screen.getByLabelText('Chi tiết kênh đã quét')).findByText(
        /Chọn một kênh ở danh sách bên trái để xem danh sách video/i,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText('Stale Repopulated Shop')).toBeNull();
  });
});
