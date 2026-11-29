"""Core download functionality for vmget."""

import os
import signal
import subprocess
import sys
import json
import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
import yt_dlp

from vmget.config import (
    DEFAULT_VIDEO_QUALITY,
    DEFAULT_AUDIO_QUALITY,
    SUPPORTED_FORMATS,
    AUDIO_FORMATS,
    AUDIO_CODEC_MAP,
    PROGRESS_BAR_WIDTH,
)
from vmget.utils import (
    sanitize_filename,
    ensure_directory,
    format_size,
    format_time,
    parse_playlist_items,
    validate_url,
    redact_sensitive_text,
    redact_url,
)
from vmget.models import DownloadSummary, PlaylistInfo, VideoInfo
from vmget.history import is_downloaded, record_download
from vmget.colors import (
    success,
    error,
    info,
    highlight,
    bold,
    dim,
    print_success,
    print_error,
    print_warning,
    Colors,
)

logger = logging.getLogger(__name__)

def _worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--_vmget_worker"]
    return [sys.executable, "-I", "-m", "vmget.ytdlp_worker"]


def _terminate_worker(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return

    if os.name == "nt":
        try:
            process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM))
        except OSError:
            process.terminate()
    else:
        kill_process_group = getattr(os, "killpg", None)
        if kill_process_group is None:
            process.terminate()
        else:
            try:
                kill_process_group(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            process.kill()
        else:
            kill_process_group = getattr(os, "killpg", None)
            if kill_process_group is None:
                process.kill()
            else:
                kill_signal = getattr(signal, "SIGKILL", signal.SIGTERM)
                try:
                    kill_process_group(process.pid, kill_signal)
                except ProcessLookupError:
                    pass
        process.wait()


def _run_ytdlp_worker(
    request: dict[str, Any], progress_hook: "ProgressHook | None" = None
) -> dict[str, Any]:
    """Run yt-dlp in a separate process and consume its structured events."""
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment.pop("PYTHONHOME", None)
    environment["PYTHONNOUSERSITE"] = "1"
    if hasattr(sys, "_MEIPASS"):
        environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"

    process_options: dict[str, Any] = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.DEVNULL,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
        "env": environment,
        "shell": False,
    }
    if os.name == "nt":
        process_options["creationflags"] = getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    else:
        process_options["start_new_session"] = True

    process = subprocess.Popen(_worker_command(), **process_options)
    if process.stdin is None or process.stdout is None:
        _terminate_worker(process)
        raise yt_dlp.utils.DownloadError("Could not start the isolated yt-dlp worker.")

    result: dict[str, Any] | None = None
    error_type: str | None = None
    try:
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.close()
        for line in process.stdout:
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise yt_dlp.utils.DownloadError(
                    "The isolated yt-dlp worker returned an invalid response."
                ) from exc
            if not isinstance(event, dict):
                raise yt_dlp.utils.DownloadError(
                    "The isolated yt-dlp worker returned an invalid response."
                )

            event_type = event.get("type")
            if event_type == "progress" and progress_hook is not None:
                data = event.get("data")
                if isinstance(data, dict):
                    progress_hook(data)
            elif event_type == "warning":
                filename = event.get("filename")
                printable_name = (
                    redact_sensitive_text(filename)
                    if isinstance(filename, str)
                    else "output file"
                )
                print_warning(
                    f"Warning: {printable_name} already exists; skipping to avoid overwriting."
                )
            elif event_type == "rejected":
                if progress_hook is not None:
                    progress_hook.error_count += 1
                print_error("Error: yt-dlp generated an unsafe output path; download rejected.")
            elif event_type == "error":
                error_type = str(event.get("error_type", "WorkerError"))
            elif event_type == "result":
                result = event
            else:
                raise yt_dlp.utils.DownloadError(
                    "The isolated yt-dlp worker returned an invalid response."
                )
        return_code = process.wait()
    except KeyboardInterrupt:
        _terminate_worker(process)
        raise
    except (BrokenPipeError, OSError, json.JSONDecodeError) as exc:
        _terminate_worker(process)
        logger.error(
            "yt_dlp_worker_failed",
            extra={"event_data": {"error_type": type(exc).__name__}},
        )
        raise yt_dlp.utils.DownloadError(
            "The isolated yt-dlp worker could not complete its operation."
        ) from exc
    except yt_dlp.utils.DownloadError:
        _terminate_worker(process)
        raise

    if return_code != 0 or result is None or error_type:
        logger.error(
            "yt_dlp_worker_failed",
            extra={
                "event_data": {
                    "error_type": error_type or "WorkerProcessError",
                    "exit_code": return_code,
                }
            },
        )
        raise yt_dlp.utils.DownloadError(
            f"The isolated yt-dlp worker failed ({error_type or return_code})."
        )
    return result


class ProgressHook:
    """Progress hook for displaying download progress."""

    def __init__(self, output_dir: str | None = None, show_progress: bool = True):
        self.current_file: str | None = None
        self.last_percent = -1
        self.output_dir = output_dir
        self.show_progress = show_progress
        self.downloaded_files: list[str] = []
        self.error_count = 0

    def __call__(self, d: dict) -> None:
        """Handle progress updates from yt-dlp.

        Args:
            d: Progress dictionary from yt-dlp
        """
        if d["status"] == "downloading":
            if self.show_progress:
                self._show_progress(d)
        elif d["status"] == "finished":
            self._show_finished(d)
        elif d["status"] == "error":
            self.error_count += 1
            print(f"\n{error('Download error occurred.')}")

    def _show_progress(self, d: dict) -> None:
        """Display download progress bar."""
        filename = redact_sensitive_text(d.get("filename", "Unknown"))

        # Get progress info
        total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
        downloaded = d.get("downloaded_bytes", 0)
        speed = d.get("speed", 0)
        eta = d.get("eta", 0)

        # Calculate percentage
        if total > 0:
            percent = (downloaded / total) * 100
        else:
            percent = 0

        # Only update on significant change (avoid flickering)
        if int(percent) == self.last_percent and self.current_file == filename:
            return

        self.last_percent = int(percent)
        self.current_file = filename

        # Build progress bar with color
        filled = int(PROGRESS_BAR_WIDTH * percent / 100)
        if Colors._enabled:
            bar = f"{Colors.GREEN}{'█' * filled}{Colors.RESET}{'░' * (PROGRESS_BAR_WIDTH - filled)}"
        else:
            bar = "█" * filled + "░" * (PROGRESS_BAR_WIDTH - filled)

        # Format speed and ETA
        speed_str = f"{format_size(speed)}/s" if speed else "---"
        eta_str = format_time(eta) if eta else "--:--"
        size_str = (
            f"{format_size(downloaded)}/{format_size(total)}"
            if total
            else format_size(downloaded)
        )

        # Print progress line (overwrite previous)
        progress_line = (
            f"\r  [{bar}] {percent:5.1f}% | {size_str} | {speed_str} | ETA: {eta_str}"
        )
        sys.stdout.write(progress_line)
        sys.stdout.flush()

    def _show_finished(self, d: dict) -> None:
        """Display download finished message."""
        filepath = d.get("filename", "Unknown")
        filename = redact_sensitive_text(os.path.basename(filepath))
        total = d.get("total_bytes", 0)

        # Track downloaded files for final summary
        self.downloaded_files.append(filepath)

        if not self.show_progress:
            return

        # Clear the progress line and show completion
        sys.stdout.write("\r" + " " * 100 + "\r")
        if total:
            print(
                f"  {success('✓')} Downloaded: {highlight(filename)} ({format_size(total)})"
            )
        else:
            print(f"  {success('✓')} Downloaded: {highlight(filename)}")


def get_media_info(
    url: str,
    proxy: str | None = None,
    cookies_from_browser: str | None = None,
) -> VideoInfo | PlaylistInfo | None:
    """Extract typed video or playlist information without downloading."""
    response = _run_ytdlp_worker(
        {
            "mode": "metadata",
            "url": url,
            "options": {
                "proxy": proxy,
                "cookiesfrombrowser": (
                    [cookies_from_browser, None, None, None]
                    if cookies_from_browser
                    else None
                ),
            },
        }
    )
    media = response.get("media")
    if not isinstance(media, dict):
        return None
    data = media.get("data")
    if not isinstance(data, dict):
        return None
    if media.get("type") == "playlist":
        logger.debug(
            "media_metadata_extracted",
            extra={"event_data": {"media_type": "playlist"}},
        )
        return PlaylistInfo(**data)
    logger.debug(
        "media_metadata_extracted",
        extra={"event_data": {"media_type": "video"}},
    )
    if media.get("type") == "video":
        return VideoInfo(**data)
    return None


def get_playlist_info(url: str) -> PlaylistInfo | None:
    """Extract playlist information without downloading."""
    info = get_media_info(url)
    return info if isinstance(info, PlaylistInfo) else None


def get_video_info(url: str) -> VideoInfo | None:
    """Extract video information without downloading."""
    info = get_media_info(url)
    return info if isinstance(info, VideoInfo) else None


def display_video_info(video_info: VideoInfo) -> None:
    """Display video information before downloading."""
    title = redact_sensitive_text(video_info.title)
    duration = video_info.duration
    uploader = video_info.uploader or video_info.channel
    view_count = video_info.view_count
    filesize = video_info.filesize

    print()
    print(f"  {bold('Title:')}    {highlight(title)}")

    if uploader:
        print(f"  {bold('Channel:')}  {redact_sensitive_text(uploader)}")

    if duration:
        print(f"  {bold('Duration:')} {format_time(duration)}")

    if filesize:
        print(f"  {bold('Size:')}     ~{format_size(filesize)}")

    if view_count:
        view_str = f"{view_count:,}" if isinstance(view_count, int) else str(view_count)
        print(f"  {bold('Views:')}    {view_str}")

    print()


def is_audio_format(file_format: str) -> bool:
    """Check if the format is an audio-only format.

    Args:
        file_format: Format string

    Returns:
        True if audio format, False otherwise
    """
    return file_format in AUDIO_FORMATS


def build_ydl_options(
    file_format: str,
    quality: str,
    output_dir: str,
    is_playlist: bool = False,
    show_progress: bool = True,
    write_thumbnail: bool = False,
    progress_hook: ProgressHook | None = None,
    resume_download: bool = True,
    download_archive: str | None = None,
    audio_quality: str = DEFAULT_AUDIO_QUALITY,
    write_subtitles: bool = False,
    embed_subtitles: bool = False,
    subtitle_languages: str = "en.*,en",
    embed_metadata: bool = False,
    embed_thumbnail: bool = False,
    concurrent_fragments: int = 1,
    rate_limit: str | None = None,
    proxy: str | None = None,
    cookies_from_browser: str | None = None,
) -> dict[str, Any]:
    """Build yt-dlp options dictionary.

    Args:
        file_format: Output format (mp4, mp3, etc.)
        quality: Video quality (e.g., "720p", "best")
        output_dir: Output directory path
        is_playlist: Whether downloading a playlist
        show_progress: Whether to show progress bar
        write_thumbnail: Whether to save video thumbnail
        progress_hook: Optional ProgressHook instance to use

    Returns:
        yt-dlp options dictionary
    """
    # Base output template
    if is_playlist:
        outtmpl = os.path.join(
            output_dir, "%(playlist_index)s - %(title)s [%(id)s].%(ext)s"
        )
    else:
        outtmpl = os.path.join(output_dir, "%(title)s [%(id)s].%(ext)s")

    # Base options
    ydl_opts: dict[str, Any] = {
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "continuedl": resume_download,
        "overwrites": False,
        "windowsfilenames": True,
        "socket_timeout": 15,
        "retries": 3,
        "ignoreconfig": True,
        "no_call_home": True,
        "cachedir": False,
        "concurrent_fragment_downloads": concurrent_fragments,
    }
    if rate_limit:
        ydl_opts["ratelimit"] = rate_limit
    if proxy:
        ydl_opts["proxy"] = proxy
    if cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_from_browser, None, None, None)
    if download_archive:
        ydl_opts["download_archive"] = download_archive
    if audio_quality.lower().endswith("k"):
        audio_quality = audio_quality.upper()
    if any(
        (write_thumbnail, embed_thumbnail, write_subtitles, embed_subtitles, embed_metadata)
    ):
        ydl_opts["postprocessors"] = []

    # Add progress hook if enabled
    if show_progress or progress_hook is not None:
        hook = progress_hook or ProgressHook(output_dir=output_dir)
        ydl_opts["progress_hooks"] = [hook]

    # Thumbnail options
    if write_thumbnail or embed_thumbnail:
        ydl_opts["writethumbnail"] = True
        # Convert thumbnail to jpg for compatibility
        if "postprocessors" not in ydl_opts:
            ydl_opts["postprocessors"] = []
        ydl_opts["postprocessors"].append(
            {
                "key": "FFmpegThumbnailsConvertor",
                "format": "jpg",
            }
        )
    if write_subtitles or embed_subtitles:
        ydl_opts["writesubtitles"] = True
        ydl_opts["subtitleslangs"] = [language.strip() for language in subtitle_languages.split(",")]
    if embed_subtitles and not is_audio_format(file_format):
        ydl_opts["postprocessors"].append(
            {
                "key": "FFmpegEmbedSubtitle",
                "already_have_subtitle": True,
            }
        )

    # Audio formats
    if is_audio_format(file_format):
        ydl_opts["format"] = "bestaudio/best"
        codec = AUDIO_CODEC_MAP.get(file_format, file_format)

        # Initialize postprocessors if not exists
        if "postprocessors" not in ydl_opts:
            ydl_opts["postprocessors"] = []

        # WAV doesn't need quality setting
        if file_format == "wav":
            ydl_opts["postprocessors"].append(
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": codec,
                }
            )
        else:
            ydl_opts["postprocessors"].append(
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": codec,
                    "preferredquality": audio_quality,
                }
            )
    # Video formats
    else:
        # For MP4: prefer H.264 video + AAC audio for Premiere Pro compatibility
        # VP9/Opus codecs are not supported by many video editors
        if file_format == "mp4":
            # Tell yt-dlp to prefer H.264 + AAC when ranking formats.
            # This ensures VP9/Opus aren't chosen over H.264/AAC even when
            # yt-dlp considers them "better" quality.
            ydl_opts["format_sort"] = ["vcodec:h264", "acodec:aac"]

            if quality == "best":
                # Fallback chain: H.264+AAC -> H.264+any -> any+AAC -> any+any
                format_str = (
                    "bestvideo[vcodec^=avc]+bestaudio[acodec^=mp4a]/"
                    "bestvideo[vcodec^=avc]+bestaudio/"
                    "bestvideo+bestaudio[acodec^=mp4a]/"
                    "bestvideo+bestaudio/"
                    "best[vcodec^=avc]/best"
                )
            else:
                height = quality[:-1]  # Remove 'p' from quality
                # Fallback chain with height constraint, then without,
                # then unconditional best (for sites like Instagram that
                # provide single combined streams without height metadata)
                format_str = (
                    f"bestvideo[vcodec^=avc][height<={height}]+bestaudio[acodec^=mp4a]/"
                    f"bestvideo[vcodec^=avc][height<={height}]+bestaudio/"
                    f"bestvideo[height<={height}]+bestaudio[acodec^=mp4a]/"
                    f"bestvideo[height<={height}]+bestaudio/"
                    f"best[vcodec^=avc][height<={height}]/"
                    f"best[height<={height}]/"
                    f"bestvideo[vcodec^=avc]+bestaudio[acodec^=mp4a]/"
                    f"bestvideo[vcodec^=avc]+bestaudio/"
                    f"bestvideo+bestaudio/"
                    f"best[vcodec^=avc]/best"
                )
        # For webm/mkv: use best available codecs (VP9/AV1 are fine)
        else:
            if quality == "best":
                format_str = "bestvideo+bestaudio/best"
            else:
                height = quality[:-1]  # Remove 'p' from quality
                format_str = (
                    f"bestvideo[height<={height}]+bestaudio/"
                    f"best[height<={height}]/"
                    f"bestvideo+bestaudio/best"
                )

        ydl_opts["format"] = format_str
        ydl_opts["merge_output_format"] = file_format

    if embed_metadata:
        ydl_opts["postprocessors"].append(
            {
                "key": "FFmpegMetadata",
                "add_metadata": True,
            }
        )
    if embed_thumbnail:
        ydl_opts["postprocessors"].append(
            {
                "key": "EmbedThumbnail",
                "already_have_thumbnail": True,
            }
        )

    return ydl_opts


def download_content(
    url: str,
    quality: str | None = None,
    file_format: str = "mp4",
    output_dir: str | None = None,
    playlist_items: str | None = None,
    no_playlist: bool = False,
    show_progress: bool = True,
    write_thumbnail: bool = False,
    resume_download: bool = True,
    download_archive: str | None = None,
    audio_quality: str = DEFAULT_AUDIO_QUALITY,
    write_subtitles: bool = False,
    embed_subtitles: bool = False,
    subtitle_languages: str = "en.*,en",
    embed_metadata: bool = False,
    embed_thumbnail: bool = False,
    concurrent_fragments: int = 1,
    rate_limit: str | None = None,
    proxy: str | None = None,
    cookies_from_browser: str | None = None,
) -> bool:
    """Download video/audio or entire playlist.

    Args:
        url: Video or playlist URL
        quality: Video quality (360p, 480p, 720p, 1080p, 1440p, 2160p, best).
                 Defaults to 720p for video formats.
        file_format: Output format (mp4, webm, mp3, m4a, wav, flac, etc.)
        output_dir: Directory to save the file(s)
        playlist_items: Specific playlist items to download (e.g., "1-3,5,7-10")
        no_playlist: If True, download only the video, not the playlist
        show_progress: Whether to show progress bar
        write_thumbnail: Whether to save video thumbnail as JPG
        resume_download: Whether to resume partially downloaded files
        download_archive: Optional yt-dlp archive file path

    Returns:
        True if download succeeded, False otherwise
    """
    # Validate format
    if file_format not in SUPPORTED_FORMATS:
        print_error(
            f"Error: Unsupported format '{file_format}'. Use: {', '.join(SUPPORTED_FORMATS)}"
        )
        return False

    validation_error = validate_url(url)
    if validation_error:
        print_error(f"Error: {validation_error} ({redact_url(url)})")
        return False

    try:
        if is_downloaded(url):
            print_warning(
                f"Already downloaded (history): {redact_url(url)}. Skipping."
            )
            return True
    except sqlite3.Error as exc:
        logger.error(
            "download_history_read_failed",
            extra={"event_data": {"error_type": type(exc).__name__}},
        )
        print_error(f"Error: Could not read download history: {exc}")
        return False

    if playlist_items:
        try:
            parse_playlist_items(playlist_items)
        except ValueError as exc:
            print_error(f"Error: {exc}")
            return False
        if no_playlist:
            print_error("Error: --items cannot be combined with --no-playlist.")
            return False

    if download_archive:
        download_archive = os.path.abspath(os.path.expanduser(download_archive))
        archive_directory = os.path.dirname(download_archive)
        if not ensure_directory(archive_directory):
            return False
        if os.path.isdir(download_archive):
            print_error(
                f"Error: Download archive path is a directory: {download_archive}"
            )
            return False

    # Set default output directory
    if not output_dir:
        output_dir = os.getcwd()
    try:
        output_dir = os.path.abspath(os.path.expanduser(output_dir))
    except (OSError, ValueError):
        print_error("Error: The output directory path is invalid.")
        return False

    # Ensure output directory exists
    if not ensure_directory(output_dir):
        return False

    # Default quality for video formats if not specified
    if not is_audio_format(file_format) and not quality:
        quality = DEFAULT_VIDEO_QUALITY
        print(f"{info('No quality specified, defaulting to')} {highlight(quality)}")

    # Check if URL is a playlist
    try:
        media_info = get_media_info(url, proxy, cookies_from_browser)
    except (
        yt_dlp.utils.DownloadError,
        yt_dlp.utils.ExtractorError,
        OSError,
        ValueError,
    ) as exc:
        logger.warning(
            "metadata_extraction_failed",
            extra={"event_data": {"error_type": type(exc).__name__}},
        )
        print_error(
            f"\nCould not retrieve media information: "
            f"{redact_sensitive_text(str(exc))}"
        )
        return False

    playlist_info = (
        media_info
        if isinstance(media_info, PlaylistInfo) and not no_playlist
        else None
    )
    media_id = (
        media_info.video_id
        if isinstance(media_info, VideoInfo)
        else media_info.playlist_id
        if isinstance(media_info, PlaylistInfo)
        else None
    )
    extractor_key = (
        media_info.extractor_key
        if isinstance(media_info, (VideoInfo, PlaylistInfo))
        else None
    )
    try:
        if is_downloaded(url, media_id, extractor_key):
            print_warning(
                f"Already downloaded (history): {redact_url(url)}. Skipping."
            )
            return True
    except sqlite3.Error as exc:
        logger.error(
            "download_history_read_failed",
            extra={"event_data": {"error_type": type(exc).__name__}},
        )
        print_error(f"Error: Could not read download history: {exc}")
        return False

    if playlist_items and not playlist_info:
        print_error("Error: --items can only be used with a playlist URL.")
        return False

    if playlist_info:
        playlist_title = playlist_info.title
        video_count = playlist_info.entry_count
        total_entries = playlist_info.total_items
        if playlist_items and total_entries:
            requested_ranges = parse_playlist_items(playlist_items)
            if any(end > total_entries for _, end in requested_ranges):
                print_error(
                    f"Error: Playlist item range exceeds the playlist size "
                    f"({total_entries} item(s))."
                )
                return False
        print(f"{info('Detected playlist:')} {highlight(playlist_title)}")
        print(f"{info('Total videos in playlist:')} {highlight(str(video_count))}")

        # Create subfolder for playlist
        safe_title = sanitize_filename(redact_sensitive_text(playlist_title))
        playlist_id = playlist_info.playlist_id
        if playlist_id:
            safe_title = f"{safe_title} [{sanitize_filename(str(playlist_id))}]"
        output_dir = os.path.join(output_dir, safe_title)
        if not ensure_directory(output_dir):
            return False
    else:
        if isinstance(media_info, VideoInfo):
            display_video_info(media_info)

    # Create progress hook to track downloaded files
    progress_hook = ProgressHook(
        output_dir=output_dir, show_progress=show_progress
    )

    # Build yt-dlp options
    ydl_opts = build_ydl_options(
        file_format=file_format,
        quality=quality or DEFAULT_VIDEO_QUALITY,
        output_dir=output_dir,
        is_playlist=playlist_info is not None,
        show_progress=show_progress,
        write_thumbnail=write_thumbnail,
        progress_hook=progress_hook,
        resume_download=resume_download,
        download_archive=download_archive,
        audio_quality=audio_quality,
        write_subtitles=write_subtitles,
        embed_subtitles=embed_subtitles,
        subtitle_languages=subtitle_languages,
        embed_metadata=embed_metadata,
        embed_thumbnail=embed_thumbnail,
        concurrent_fragments=concurrent_fragments,
        rate_limit=rate_limit,
        proxy=proxy,
        cookies_from_browser=cookies_from_browser,
    )

    # Playlist-specific options
    if no_playlist:
        ydl_opts["noplaylist"] = True

    if playlist_items:
        ydl_opts["playlist_items"] = playlist_items
        print(f"{info('Downloading playlist items:')} {highlight(playlist_items)}")

    def report_failure(message: str) -> None:
        logger.error(
            "download_failed",
            extra={
                "event_data": {
                    "file_format": file_format,
                    "error_count": progress_hook.error_count,
                    "completed_files": len(progress_hook.downloaded_files),
                }
            },
        )
        if progress_hook.downloaded_files:
            error_summary = (
                f"{progress_hook.error_count} progress-hook error(s) reported."
                if progress_hook.error_count
                else "yt-dlp reported a failure."
            )
            print_error(
                f"\nPartial download: {len(progress_hook.downloaded_files)} "
                f"file(s) completed before failure; {error_summary}"
            )
        elif progress_hook.error_count:
            print_error(
                f"\nDownload failed with {progress_hook.error_count} "
                "progress-hook error(s); no files completed."
            )
        print_error(redact_sensitive_text(message))

    # Execute download
    try:
        print(f"{info('Downloading from:')} {dim(redact_url(url))}")
        format_display = f"{highlight(file_format.upper())}" + (
            f" @ {highlight(quality)}"
            if quality and not is_audio_format(file_format)
            else ""
        )
        print(f"{info('Format:')} {format_display}")
        print()
        logger.info(
            "download_started",
            extra={
                "event_data": {
                    "file_format": file_format,
                    "is_playlist": playlist_info is not None,
                }
            },
        )
        worker_options = {
            key: value for key, value in ydl_opts.items() if key != "progress_hooks"
        }
        worker_result = _run_ytdlp_worker(
            {
                "mode": "download",
                "urls": [url],
                "options": worker_options,
                "output_dir": output_dir,
            },
            progress_hook,
        )
        result = worker_result.get("exit_code")
        if not isinstance(result, int):
            report_failure("\nThe isolated yt-dlp worker returned no exit code.")
            return False
        if result != 0 or progress_hook.error_count:
            report_failure(f"\nDownload ended with exit code {result}.")
            return False

        print()
        print_success("Download completed successfully!")
        print(f"{info('Saved to:')} {highlight(os.path.abspath(output_dir))}")
        logger.info(
            "download_completed",
            extra={
                "event_data": {
                    "file_format": file_format,
                    "completed_files": len(progress_hook.downloaded_files),
                }
            },
        )

        if len(progress_hook.downloaded_files) == 1:
            final_file = progress_hook.downloaded_files[0]
            print(f"{info('File:')} {highlight(os.path.basename(final_file))}")

        is_partial_playlist = isinstance(media_info, PlaylistInfo) and (
            playlist_items is not None or no_playlist
        )
        if not is_partial_playlist:
            try:
                title = (
                    media_info.title
                    if isinstance(media_info, (VideoInfo, PlaylistInfo))
                    else None
                )
                record_download(url, media_id, title, output_dir, extractor_key)
            except sqlite3.Error as exc:
                logger.warning(
                    "download_history_write_failed",
                    extra={"event_data": {"error_type": type(exc).__name__}},
                )
                print_warning(
                    f"Warning: Download succeeded but history could not be saved: {exc}"
                )
        return True
    except yt_dlp.utils.DownloadError as e:
        report_failure(f"\nDownload error: {redact_sensitive_text(str(e))}")
        return False
    except yt_dlp.utils.ExtractorError as e:
        report_failure(
            "\nExtractor error (invalid URL or unsupported site): "
            f"{redact_sensitive_text(str(e))}"
        )
        return False
    except KeyboardInterrupt:
        logger.warning("download_interrupted")
        if progress_hook.downloaded_files:
            report_failure("\nDownload cancelled by user.")
        else:
            print_warning("\n\nDownload cancelled by user.")
        return False
    except OSError as e:
        report_failure(f"\nDownload I/O error: {redact_sensitive_text(str(e))}")
        return False


def download_multiple(
    urls: list[str],
    quality: str | None = None,
    file_format: str = "mp4",
    output_dir: str | None = None,
    playlist_items: str | None = None,
    no_playlist: bool = False,
    show_progress: bool = True,
    write_thumbnail: bool = False,
    resume_download: bool = True,
    download_archive: str | None = None,
    audio_quality: str = DEFAULT_AUDIO_QUALITY,
    write_subtitles: bool = False,
    embed_subtitles: bool = False,
    subtitle_languages: str = "en.*,en",
    embed_metadata: bool = False,
    embed_thumbnail: bool = False,
    concurrent_fragments: int = 1,
    concurrent_downloads: int = 1,
    rate_limit: str | None = None,
    proxy: str | None = None,
    cookies_from_browser: str | None = None,
) -> tuple[int, int]:
    """Download multiple URLs.

    Args:
        urls: List of URLs to download
        quality: Video quality
        file_format: Output format
        output_dir: Directory to save files
        playlist_items: Specific playlist items
        no_playlist: If True, skip playlists
        show_progress: Whether to show progress bar
        write_thumbnail: Whether to save video thumbnail as JPG
        resume_download: Whether to resume partially downloaded files
        download_archive: Optional yt-dlp archive file path

    Returns:
        Tuple of (successful_count, failed_count)
    """
    unique_urls = list(dict.fromkeys(urls))
    total = len(unique_urls)
    successful = 0
    failed = 0
    failed_urls: list[str] = []

    if not 1 <= concurrent_downloads <= 32:
        print_error("Error: concurrent_downloads must be between 1 and 32.")
        return 0, total

    print(f"{info('Downloading')} {highlight(str(total))} {info('URL(s)...')}")
    print(bold("─" * 50))

    def download_one(url: str) -> bool:
        return download_content(
            url=url,
            quality=quality,
            file_format=file_format,
            output_dir=output_dir,
            playlist_items=playlist_items,
            no_playlist=no_playlist,
            show_progress=show_progress,
            write_thumbnail=write_thumbnail,
            resume_download=resume_download,
            download_archive=download_archive,
            audio_quality=audio_quality,
            write_subtitles=write_subtitles,
            embed_subtitles=embed_subtitles,
            subtitle_languages=subtitle_languages,
            embed_metadata=embed_metadata,
            embed_thumbnail=embed_thumbnail,
            concurrent_fragments=concurrent_fragments,
            rate_limit=rate_limit,
            proxy=proxy,
            cookies_from_browser=cookies_from_browser,
        )

    if concurrent_downloads > 1:
        with ThreadPoolExecutor(max_workers=concurrent_downloads) as executor:
            futures = {executor.submit(download_one, url): url for url in unique_urls}
            for future in as_completed(futures):
                url = futures[future]
                if future.result():
                    successful += 1
                else:
                    failed += 1
                    failed_urls.append(url)
    else:
        for i, url in enumerate(unique_urls, 1):
            print(f"\n{info(f'[{i}/{total}]')} Processing URL...")
            if download_one(url):
                successful += 1
            else:
                failed += 1
                failed_urls.append(url)

    print("\n" + bold("═" * 50))
    summary_parts = [
        success(f"{successful} successful"),
        error(f"{failed} failed") if failed > 0 else f"{failed} failed",
    ]
    print(f"{info('Completed:')} {', '.join(summary_parts)} out of {total} total")
    if failed_urls:
        print_error("Failed URL(s):")
        for failed_url in failed_urls:
            print_error(f"  - {redact_url(failed_url)}")

    summary = DownloadSummary(
        successful=successful,
        failed=failed,
        failed_urls=tuple(redact_url(url) for url in failed_urls),
    )
    logger.info(
        "download_batch_completed",
        extra={
            "event_data": {
                "successful": summary.successful,
                "failed": summary.failed,
            }
        },
    )
    return summary.successful, summary.failed
