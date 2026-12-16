"""Pydantic data models and type aliases for Social Batch Downloader."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

DownloadStatus = Literal["downloaded", "metadata_only", "skipped_archive", "failed"]
QualityPreset = Literal["best", "1080p", "720p", "480p"]
JobMode = Literal["metadata", "download"]
YoutubeScope = Literal["shorts", "all"]
CookieSource = Literal["none", "file", "browser"]
BrowserName = Literal["chrome", "edge", "firefox"]


class ExportTemplate(BaseModel):
    default_comment: str = ""
    description_suffix: str = ""
    extra_tags: str = ""
    max_duration_seconds: int | None = Field(default=None, ge=1, le=86400)

    @field_validator("default_comment", "description_suffix", "extra_tags", mode="before")
    @classmethod
    def _normalize_text_field(cls, value: Any) -> Any:
        if value is None:
            return ""
        if isinstance(value, str):
            return value.replace("\r\n", "\n").strip()
        return value

    @field_validator("max_duration_seconds", mode="before")
    @classmethod
    def _normalize_max_duration(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class AppSettings(BaseModel):
    output_dir: str = "output"
    quality: QualityPreset = "1080p"
    youtube_scope: YoutubeScope = "shorts"
    sleep_min: float = 2.0
    sleep_max: float = 5.0
    cookie_source: CookieSource = "none"
    cookies_file: str | None = None
    cookies_browser: BrowserName | None = None
    export_template: ExportTemplate = Field(default_factory=ExportTemplate)

    @field_validator("export_template", mode="before")
    @classmethod
    def _default_export_template_when_null(cls, value: Any) -> Any:
        if value is None:
            return ExportTemplate()
        return value


class VideoRecord(BaseModel):
    video_id: str
    local_file: str | None = None
    title: str = ""
    description: str = ""
    hashtags: str = ""
    upload_date: str | None = None
    duration: int | None = None
    view_count: int | None = None
    like_count: int | None = None
    comment_count: int | None = None
    repost_count: int | None = None
    platform: str
    channel_name: str = ""
    webpage_url: str = ""
    status: DownloadStatus = "metadata_only"
    error_note: str = ""
    scraped_at: str = ""


class ChannelMetadata(BaseModel):
    channel_key: str
    platform: str
    channel_slug: str
    channel_name: str
    channel_url: str
    updated_at: str
    videos: dict[str, VideoRecord] = Field(default_factory=dict)
    export_template: ExportTemplate | None = None


class BatchJobRequest(BaseModel):
    urls: list[str]
    mode: JobMode = "metadata"
    limit: int | None = None
    date_from: str | None = None
    date_to: str | None = None
    youtube_scope: YoutubeScope = "shorts"
    quality: QualityPreset = "1080p"
    sleep_min: float = 2.0
    sleep_max: float = 5.0
    cookie_source: CookieSource = "none"
    cookies_file: str | None = None
    cookies_browser: BrowserName | None = None
    output_dir: str | None = None


class SelectiveDownloadRequest(BaseModel):
    video_ids: list[str]
    quality: QualityPreset = "1080p"
    sleep_min: float = 2.0
    sleep_max: float = 5.0
    cookie_source: CookieSource = "none"
    cookies_file: str | None = None
    cookies_browser: BrowserName | None = None


class CookieCheckResult(BaseModel):
    ok: bool
    message: str
    domain_counts: dict[str, int] = Field(default_factory=dict)


class JobStatus(BaseModel):
    job_id: str | None = None
    running: bool = False
    cancel_requested: bool = False
    current_url: str = ""
    channel_index: int = 0
    channel_total: int = 0
    video_index: int = 0
    video_total: int = 0
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0


class ChannelSummary(BaseModel):
    channel_key: str
    platform: str
    channel_name: str
    channel_url: str
    total_videos: int
    downloaded_videos: int
    total_views: int
    total_likes: int
    updated_at: str
    channel_dir: str
    excel_exists: bool
