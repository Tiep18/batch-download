"""Tests for local cookie validation and upload storage."""

import http.cookiejar
import time
from pathlib import Path

from app.cookies import (
    TARGET_COOKIE_DOMAINS,
    check_browser_cookies,
    check_cookies_file,
    save_uploaded_cookies,
)


def test_save_and_check_cookies_file_counts_non_expired_domains(tmp_path: Path):
    future = int(time.time()) + 3600
    past = int(time.time()) - 3600
    raw = (
        "# Netscape HTTP Cookie File\n"
        f".tiktok.com\tTRUE\t/\tTRUE\t{future}\tsessionid\tabc\n"
        f".instagram.com\tTRUE\t/\tTRUE\t{future}\tsessionid\txyz\n"
        f".facebook.com\tTRUE\t/\tTRUE\t{past}\tc_user\told\n"
    ).encode("utf-8")
    saved = save_uploaded_cookies(raw, tmp_path / ".secrets", "../evil.txt")
    assert saved.parent == (tmp_path / ".secrets").resolve()
    res = check_cookies_file(saved)
    assert res.ok is True
    assert res.domain_counts["tiktok.com"] == 1
    assert res.domain_counts["instagram.com"] == 1
    assert res.domain_counts["facebook.com"] == 0
    assert res.domain_counts["youtube.com"] == 0


def test_check_cookies_file_missing_returns_clear_error(tmp_path: Path):
    res = check_cookies_file(tmp_path / "missing.txt")
    assert res.ok is False and "Không tìm thấy" in res.message


def test_check_browser_cookies_handles_windows_encryption_error(monkeypatch):
    def fake_extract(*args, **kwargs):
        raise RuntimeError("Failed to decrypt cookie with DPAPI / App-Bound Encryption")

    monkeypatch.setattr("app.cookies._load_browser_cookie_jar", fake_extract)
    res = check_browser_cookies("chrome")
    assert res.ok is False
    assert "cookies.txt" in res.message


def test_save_uploaded_cookies_sanitizes_windows_traversal_and_empty_name(tmp_path: Path):
    secrets_dir = tmp_path / ".secrets"
    saved_backslash = save_uploaded_cookies(b"data", secrets_dir, r"..\..\nested\my:cookies?.txt")
    assert saved_backslash.parent == secrets_dir.resolve()
    assert saved_backslash.read_bytes() == b"data"

    saved_empty = save_uploaded_cookies(b"abc", secrets_dir, "..")
    assert saved_empty.parent == secrets_dir.resolve()
    assert saved_empty.name == "cookies.txt"


def test_check_cookies_file_fallback_handles_missing_header_and_httponly(tmp_path: Path):
    future = int(time.time()) + 3600
    cookie_file = tmp_path / "custom_cookies.txt"
    cookie_file.write_text(
        "\n".join(
            [
                f"#HttpOnly_.tiktok.com\tTRUE\t/\tTRUE\t{future}\tsid_tt\t123",
                f"www.youtube.com\tFALSE\t/\tFALSE\t0\tVISITOR_INFO1_LIVE\t456",
            ]
        ),
        encoding="utf-8",
    )
    res = check_cookies_file(cookie_file)
    assert res.ok is True
    assert res.domain_counts["tiktok.com"] == 1
    assert res.domain_counts["youtube.com"] == 1
    assert res.domain_counts["instagram.com"] == 0
    assert res.domain_counts["facebook.com"] == 0


def test_check_cookies_file_empty_or_all_expired_returns_ok_false(tmp_path: Path):
    past = int(time.time()) - 3600
    cookie_file = tmp_path / "expired.txt"
    cookie_file.write_text(
        "# Netscape HTTP Cookie File\n"
        f".tiktok.com\tTRUE\t/\tTRUE\t{past}\tsessionid\told\n",
        encoding="utf-8",
    )
    res = check_cookies_file(cookie_file)
    assert res.ok is False
    assert res.domain_counts == {d: 0 for d in TARGET_COOKIE_DOMAINS}


def test_check_browser_cookies_success_and_sqlite_lock(monkeypatch):
    future = int(time.time()) + 3600
    jar = http.cookiejar.CookieJar()
    jar.set_cookie(
        http.cookiejar.Cookie(
            version=0,
            name="sessionid",
            value="abc",
            port=None,
            port_specified=False,
            domain=".tiktok.com",
            domain_specified=True,
            domain_initial_dot=True,
            path="/",
            path_specified=True,
            secure=True,
            expires=future,
            discard=False,
            comment=None,
            comment_url=None,
            rest={},
        )
    )
    monkeypatch.setattr("app.cookies._load_browser_cookie_jar", lambda browser: jar)
    res = check_browser_cookies("edge")
    assert res.ok is True
    assert res.domain_counts["tiktok.com"] == 1

    def fake_locked(*args, **kwargs):
        raise PermissionError("database is locked / Could not copy Chrome cookie database")

    monkeypatch.setattr("app.cookies._load_browser_cookie_jar", fake_locked)
    locked_res = check_browser_cookies("chrome")
    assert locked_res.ok is False
    assert "đóng trình duyệt" in locked_res.message.lower()
    assert "cookies.txt" in locked_res.message


def test_check_cookies_file_catches_oserror_in_fallback_parser(tmp_path: Path, monkeypatch):
    cookie_file = tmp_path / "broken_cookies.txt"
    cookie_file.write_text("not a netscape header", encoding="utf-8")

    def fail_fallback(_path: Path):
        raise OSError("Permission denied")

    monkeypatch.setattr("app.cookies._parse_netscape_lines", fail_fallback)
    res = check_cookies_file(cookie_file)
    assert res.ok is False
    assert "Không thể đọc file cookies" in res.message
