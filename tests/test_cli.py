from pathlib import Path

from app.cli import build_parser, run_cli
from app.ytdlp_service import ChannelProcessResult


def test_build_parser_defaults():
    parser = build_parser()
    args = parser.parse_args(["--url", "https://youtube.com/@demo"])

    assert args.url == ["https://youtube.com/@demo"]
    assert args.urls_file is None
    assert args.mode == "metadata"
    assert args.limit is None
    assert args.date_from is None
    assert args.date_to is None
    assert args.youtube_scope == "shorts"
    assert args.quality == "1080p"
    assert args.cookies_file is None
    assert args.cookies_browser is None
    assert args.sleep_min == 2.0
    assert args.sleep_max == 5.0
    assert args.output_dir == "output"


def test_cli_parses_all_spec_flags_and_calls_service(tmp_path: Path):
    urls_file = tmp_path / "urls.txt"
    urls_file.write_text(
        "\n  # comment line\nhttps://youtube.com/@chan2\nhttps://tiktok.com/@chan1\n   \n",
        encoding="utf-8",
    )
    recorded: list[tuple[str, dict]] = []

    class FakeService:
        def process_channel(self, url, **kwargs):
            recorded.append((url, kwargs))
            return ChannelProcessResult(
                channel_key="k",
                channel_dir=str(tmp_path),
                processed=1,
                succeeded=1,
                skipped=0,
                failed=0,
                cancelled=False,
            )

    out_dir = tmp_path / "out"
    code = run_cli(
        [
            "--url",
            "https://tiktok.com/@chan1",
            "--urls-file",
            str(urls_file),
            "--mode",
            "download",
            "--limit",
            "10",
            "--date-from",
            "2026-01-01",
            "--date-to",
            "2026-12-31",
            "--youtube-scope",
            "all",
            "--quality",
            "720p",
            "--sleep-min",
            "1",
            "--sleep-max",
            "2",
            "--output-dir",
            str(out_dir),
        ],
        service=FakeService(),
    )

    assert code == 0
    assert [u for u, _ in recorded] == [
        "https://tiktok.com/@chan1",
        "https://youtube.com/@chan2",
    ]
    first_kwargs = recorded[0][1]
    assert first_kwargs["output_dir"] == out_dir
    assert first_kwargs["mode"] == "download"
    assert first_kwargs["limit"] == 10
    assert first_kwargs["date_from"] == "2026-01-01"
    assert first_kwargs["date_to"] == "2026-12-31"
    assert first_kwargs["youtube_scope"] == "all"
    assert first_kwargs["quality"] == "720p"
    assert first_kwargs["sleep_min"] == 1.0
    assert first_kwargs["sleep_max"] == 2.0
    assert first_kwargs["cookie_source"] == "none"
    assert first_kwargs["cookies_file"] is None
    assert first_kwargs["cookies_browser"] is None


def test_cli_returns_1_when_no_urls_provided(tmp_path: Path, capsys):
    called = False

    class FakeService:
        def process_channel(self, url, **kwargs):
            nonlocal called
            called = True
            return ChannelProcessResult(channel_key="k", channel_dir=str(tmp_path))

    assert run_cli([], service=FakeService()) == 1
    assert called is False

    empty_file = tmp_path / "empty.txt"
    empty_file.write_text("# only comments\n\n   \n", encoding="utf-8")
    assert run_cli(["--urls-file", str(empty_file)], service=FakeService()) == 1
    assert called is False

    missing_file = tmp_path / "does_not_exist.txt"
    assert run_cli(["--urls-file", str(missing_file)], service=FakeService()) == 1
    assert called is False

    captured = capsys.readouterr()
    assert captured.err.strip() != ""


def test_cli_cookie_flags_resolution(tmp_path: Path):
    recorded: list[dict] = []

    class FakeService:
        def process_channel(self, url, **kwargs):
            recorded.append(kwargs)
            return ChannelProcessResult(
                channel_key="k",
                channel_dir=str(tmp_path),
                processed=1,
                succeeded=1,
            )

    cookies_path = tmp_path / "cookies.txt"
    cookies_path.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    code_file = run_cli(
        ["--url", "https://tiktok.com/@a", "--cookies-file", str(cookies_path)],
        service=FakeService(),
    )
    assert code_file == 0
    assert recorded[-1]["cookie_source"] == "file"
    assert recorded[-1]["cookies_file"] == str(cookies_path)
    assert recorded[-1]["cookies_browser"] is None

    code_browser = run_cli(
        ["--url", "https://tiktok.com/@b", "--cookies-browser", "edge"],
        service=FakeService(),
    )
    assert code_browser == 0
    assert recorded[-1]["cookie_source"] == "browser"
    assert recorded[-1]["cookies_file"] is None
    assert recorded[-1]["cookies_browser"] == "edge"

    before_len = len(recorded)
    code_both = run_cli(
        [
            "--url",
            "https://tiktok.com/@c",
            "--cookies-file",
            str(cookies_path),
            "--cookies-browser",
            "chrome",
        ],
        service=FakeService(),
    )
    assert code_both == 1
    assert len(recorded) == before_len


def test_cli_continues_after_channel_exception_and_returns_1(tmp_path: Path, capsys):
    calls: list[str] = []

    class FakeService:
        def process_channel(self, url, on_event=None, **kwargs):
            calls.append(url)
            if "fail" in url:
                raise RuntimeError("HTTP Error 429: Too Many Requests")
            if on_event is not None:
                on_event({"type": "video_metadata", "video_id": "v1", "title": "Title 1", "index": 1, "total": 1})
                on_event({"type": "video_start", "video_id": "v1", "title": "Title 1", "index": 1, "total": 1})
                on_event({"type": "video_done", "video_id": "v1", "status": "downloaded"})
            return ChannelProcessResult(
                channel_key="ok_chan",
                channel_dir=str(tmp_path / "ok_chan"),
                processed=1,
                succeeded=1,
                skipped=0,
                failed=0,
            )

    code = run_cli(
        [
            "--url",
            "https://tiktok.com/@fail",
            "--url",
            "https://tiktok.com/@ok",
        ],
        service=FakeService(),
    )

    assert code == 1
    assert calls == ["https://tiktok.com/@fail", "https://tiktok.com/@ok"]
    captured = capsys.readouterr()
    assert "429" in captured.err
    assert "ok_chan" in captured.out


def test_cli_returns_1_on_video_failure_or_excel_error_and_continues(tmp_path: Path, capsys):
    calls: list[str] = []

    class FakeService:
        def process_channel(self, url, on_event=None, **kwargs):
            calls.append(url)
            if "partial" in url:
                if on_event is not None:
                    on_event({"type": "video_done", "video_id": "v1", "status": "failed", "error_note": "Private"})
                return ChannelProcessResult(
                    channel_key="partial_chan",
                    channel_dir=str(tmp_path / "partial_chan"),
                    processed=2,
                    succeeded=1,
                    skipped=0,
                    failed=1,
                )
            return ChannelProcessResult(
                channel_key="locked_chan",
                channel_dir=str(tmp_path / "locked_chan"),
                processed=1,
                succeeded=1,
                skipped=0,
                failed=0,
                excel_error="File Excel đang bị khóa bởi Excel.",
            )

    code = run_cli(
        [
            "--url",
            "https://tiktok.com/@partial",
            "--url",
            "https://tiktok.com/@locked",
        ],
        service=FakeService(),
    )

    assert code == 1
    assert calls == ["https://tiktok.com/@partial", "https://tiktok.com/@locked"]
    captured = capsys.readouterr()
    assert "Private" in captured.err
    assert "File Excel" in captured.err


def test_cli_urls_file_handles_utf8_bom_and_video_start_without_total(tmp_path: Path, capsys):
    urls_file = tmp_path / "bom_urls.txt"
    urls_file.write_bytes(
        b"\xef\xbb\xbf# BOM comment\nhttps://tiktok.com/@bom1\nhttps://youtube.com/@bom2\n"
    )
    recorded_urls: list[str] = []

    class FakeService:
        def process_channel(self, url, on_event=None, **kwargs):
            recorded_urls.append(url)
            if on_event is not None:
                on_event({"type": "video_start", "video_id": "v1", "title": "Clip 1", "index": 1, "total": None})
            return ChannelProcessResult(
                channel_key="k",
                channel_dir=str(tmp_path),
                processed=1,
                succeeded=1,
            )

    code = run_cli(["--urls-file", str(urls_file)], service=FakeService())
    assert code == 0
    assert recorded_urls == ["https://tiktok.com/@bom1", "https://youtube.com/@bom2"]
    out = capsys.readouterr().out
    assert "[download 1] v1: Clip 1" in out
    assert "1/None" not in out


def test_cli_rejects_negative_sleep_values(tmp_path: Path, capsys):
    called = False

    class FakeService:
        def process_channel(self, url, **kwargs):
            nonlocal called
            called = True
            return ChannelProcessResult(channel_key="k", channel_dir=str(tmp_path))

    assert run_cli(["--url", "https://tiktok.com/@a", "--sleep-min", "-1"], service=FakeService()) == 1
    assert run_cli(["--url", "https://tiktok.com/@a", "--sleep-max", "-0.5"], service=FakeService()) == 1
    assert called is False
    assert "không được âm" in capsys.readouterr().err
