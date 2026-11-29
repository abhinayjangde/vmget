"""Typed data models shared by the CLI and downloader."""

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class VideoInfo:
    """Video metadata returned by yt-dlp."""

    title: str
    video_id: str | None = None
    duration: int | float | None = None
    uploader: str | None = None
    channel: str | None = None
    view_count: int | None = None
    filesize: int | None = None

    @classmethod
    def from_yt_dlp(cls, data: Mapping[str, object]) -> "VideoInfo":
        title = data.get("title")
        video_id = data.get("id")
        duration = data.get("duration")
        uploader = data.get("uploader")
        channel = data.get("channel")
        view_count = data.get("view_count")
        filesize = data.get("filesize") or data.get("filesize_approx")
        return cls(
            title=title if isinstance(title, str) else "Unknown",
            video_id=video_id if isinstance(video_id, str) else None,
            duration=duration if isinstance(duration, (int, float)) else None,
            uploader=uploader if isinstance(uploader, str) else None,
            channel=channel if isinstance(channel, str) else None,
            view_count=view_count if isinstance(view_count, int) else None,
            filesize=filesize if isinstance(filesize, int) else None,
        )


@dataclass(frozen=True)
class PlaylistInfo:
    """Playlist metadata needed for validation and output organization."""

    title: str
    playlist_id: str | None
    entry_count: int
    total_items: int

    @classmethod
    def from_yt_dlp(cls, data: Mapping[str, object]) -> "PlaylistInfo":
        entries = data.get("entries")
        entry_count = len(entries) if isinstance(entries, (list, tuple)) else 0
        playlist_count = data.get("playlist_count")
        total_items = (
            playlist_count
            if isinstance(playlist_count, int) and playlist_count > 0
            else entry_count
        )
        title = data.get("title")
        playlist_id = data.get("id")
        return cls(
            title=title if isinstance(title, str) else "Unknown Playlist",
            playlist_id=playlist_id if isinstance(playlist_id, str) else None,
            entry_count=entry_count,
            total_items=total_items,
        )


@dataclass(frozen=True)
class InteractiveOptions:
    """Download settings collected by interactive prompts."""

    url: str
    file_format: str
    quality: str | None
    output_dir: str
    write_thumbnail: bool


@dataclass(frozen=True)
class DownloadRequest:
    """Validated options required to run one or more downloads."""

    urls: tuple[str, ...]
    file_format: str
    quality: str | None
    output_dir: str
    playlist_items: str | None = None
    no_playlist: bool = False
    show_progress: bool = True
    write_thumbnail: bool = False
    resume_download: bool = True
    download_archive: str | None = None


@dataclass(frozen=True)
class DownloadSummary:
    """Outcome counts for a batch download."""

    successful: int
    failed: int
    failed_urls: tuple[str, ...]
