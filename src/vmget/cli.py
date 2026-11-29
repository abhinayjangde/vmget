"""Command-line interface for vmget."""

import argparse
import contextlib
import io
import json
import logging
import os
import sqlite3
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yt_dlp

from vmget import __version__, __description__
from vmget.config import (
    SUPPORTED_QUALITIES,
    SUPPORTED_FORMATS,
    VIDEO_FORMATS,
    AUDIO_FORMATS,
)
from vmget.downloader import (
    download_content,
    download_multiple,
    get_media_info,
)
from vmget.utils import (
    check_ffmpeg,
    read_urls_from_file,
    expand_url,
    parse_playlist_items,
    validate_url,
    redact_url,
)
from vmget.user_config import (
    get_config_paths,
    get_sample_config,
    load_config,
    UserConfig,
)
from vmget.history import list_downloads
from vmget.models import DownloadRequest, InteractiveOptions
from vmget.logging_utils import configure_logging
from vmget.colors import (
    print_warning,
    print_error,
    print_info,
)
from vmget.ytdlp_worker import main as run_ytdlp_worker_process

logger = logging.getLogger(__name__)


def create_parser() -> argparse.ArgumentParser:
    """Create and configure argument parser.

    Returns:
        Configured ArgumentParser instance
    """
    # Format help strings
    video_formats_str = ", ".join(VIDEO_FORMATS)
    audio_formats_str = ", ".join(AUDIO_FORMATS)

    parser = argparse.ArgumentParser(
        prog="vmget",
        description=f"VMGET v{__version__} - {__description__}",
        epilog=(
            "Examples:\n"
            '  vmget "https://www.youtube.com/watch?v=VIDEO_ID" mp4 720p\n'
            '  vmget "https://www.youtube.com/watch?v=VIDEO_ID" mp4             # defaults to 720p\n'
            '  vmget "https://www.youtube.com/watch?v=VIDEO_ID" mp4 best        # best quality\n'
            '  vmget "https://www.youtube.com/watch?v=VIDEO_ID" mp3 -o ./downloads\n'
            "\n"
            "Using flags (alternative):\n"
            '  vmget "https://www.youtube.com/watch?v=VIDEO_ID" -F mp4 -q 720p\n'
            "\n"
            "Multiple URLs:\n"
            '  vmget "URL1" "URL2" "URL3" -F mp4 -q 720p                       # multiple URLs\n'
            "  vmget -f urls.txt -F mp4 -q 720p                                # from file\n"
            "\n"
            "Audio formats:\n"
            '  vmget "URL" mp3                                                 # MP3 audio\n'
            '  vmget "URL" flac                                                # FLAC lossless\n'
            '  vmget "URL" m4a                                                 # M4A audio\n'
            "\n"
            "Playlist examples:\n"
            '  vmget "https://www.youtube.com/playlist?list=ID" mp4 720p\n'
            '  vmget "https://www.youtube.com/playlist?list=ID" mp3 --items 1-5\n'
            '  vmget "URL" mp4 --no-playlist                                   # skip playlist\n'
            "\n"
            "Interactive mode:\n"
            "  vmget                                                           # prompts for URL and options\n"
            "  vmget -i                                                        # same as above\n"
            "\n"
            f"Video formats: {video_formats_str}\n"
            f"Audio formats: {audio_formats_str}\n"
            "\n"
            "Supported sites: YouTube, Vimeo, Twitter/X, TikTok, Instagram,\n"
            "                 SoundCloud, Bandcamp, Twitch, and 1000+ more!\n"
            "                 (Powered by yt-dlp - https://github.com/yt-dlp/yt-dlp)\n"
            "\n"
            "Configuration: Create ~/.vmgetrc or vmget.toml to set defaults.\n"
            "               Run 'vmget --show-config' to see sample config.\n"
            "Commands: vmget config init | vmget history [--json] | vmget update\n"
            "\n"
            "Note: FFmpeg must be installed and in PATH for audio extraction."
        ),
        formatter_class=argparse.RawTextHelpFormatter,
    )

    parser.add_argument(
        "url",
        nargs="*",
        help="URL(s) to download; positional format and quality may appear anywhere",
    )
    parser.add_argument(
        "-F",
        "--format",
        dest="file_format",
        choices=SUPPORTED_FORMATS,
        default=None,
        help=f"Output format (default: mp4). Options: {', '.join(SUPPORTED_FORMATS)}",
        metavar="FORMAT",
    )
    parser.add_argument(
        "-q",
        "--quality",
        choices=SUPPORTED_QUALITIES,
        default=None,
        help=f"Video quality (default: 720p). Options: {', '.join(SUPPORTED_QUALITIES)}",
        metavar="QUALITY",
    )
    parser.add_argument(
        "-f",
        "--file",
        help="Read URLs from a file (one URL per line)",
        metavar="FILE",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Output directory for the downloaded file(s)",
        default=None,
        metavar="DIR",
    )
    parser.add_argument(
        "--items",
        help="Playlist items to download (e.g., '1-3,5,7-10')",
        default=None,
        metavar="RANGE",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="Do not resume partially downloaded files",
    )
    parser.add_argument(
        "--download-archive",
        help="File recording downloaded items to skip on future runs",
        metavar="FILE",
    )
    parser.add_argument(
        "--no-playlist",
        action="store_true",
        help="Download only the video, not the playlist (if URL contains both)",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Disable progress bar display",
    )
    log_group = parser.add_mutually_exclusive_group()
    log_group.add_argument(
        "--verbose",
        action="store_true",
        help="Emit structured diagnostic logs",
    )
    log_group.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress normal output while preserving errors",
    )
    parser.add_argument(
        "--thumbnail",
        action="store_true",
        help="Save video thumbnail as JPG file",
    )
    parser.add_argument(
        "--audio-quality",
        choices=[*(str(value) for value in range(11)), "32K", "64K", "96K", "128K", "160K", "192K", "224K", "256K", "320K"],
        default=None,
        help="Audio bitrate (e.g. 128K, 192K, 320K) or VBR quality (0-10)",
        metavar="QUALITY",
    )
    parser.add_argument("--subtitles", action="store_true", help="Download subtitles")
    parser.add_argument("--embed-subs", action="store_true", help="Download and embed subtitles")
    parser.add_argument("--sub-langs", default=None, help="Subtitle language selector (comma-separated)")
    parser.add_argument("--embed-metadata", action="store_true", help="Embed media metadata")
    parser.add_argument("--embed-thumbnail", action="store_true", help="Embed thumbnail in the media file")
    parser.add_argument(
        "--concurrent-downloads",
        type=int,
        default=None,
        metavar="N",
        help="Number of URLs to download simultaneously (1-32)",
    )
    parser.add_argument(
        "-N",
        "--concurrent-fragments",
        type=int,
        default=None,
        metavar="N",
        help="Number of fragments to download simultaneously (1-32)",
    )
    parser.add_argument("--limit-rate", default=None, metavar="RATE", help="Maximum download rate (e.g. 2M)")
    parser.add_argument("--proxy", default=None, metavar="URL", help="Use the specified HTTP(S)/SOCKS proxy")
    parser.add_argument(
        "--cookies-from-browser",
        default=None,
        metavar="BROWSER",
        help="Load cookies from a browser (e.g. firefox or chrome)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Inspect media and options without downloading")
    parser.add_argument("--json", action="store_true", dest="json_output", help="Write machine-readable JSON to stdout")
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Run in interactive mode (prompts for URL and options)",
    )
    parser.add_argument(
        "--show-config",
        action="store_true",
        help="Show sample configuration file and exit",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    return parser


def _parse_positional_arguments(
    arguments: list[str],
) -> tuple[list[str], str | None, str | None]:
    """Separate URL arguments from optional positional format and quality."""
    urls = []
    positional_format = None
    positional_quality = None
    for argument in arguments:
        value = argument.lower()
        if value in SUPPORTED_FORMATS and positional_format is None:
            positional_format = value
        elif value in SUPPORTED_QUALITIES and positional_quality is None:
            positional_quality = value
        else:
            urls.append(argument)
    return urls, positional_format, positional_quality


def _build_download_request(
    args: argparse.Namespace, user_config: UserConfig
) -> DownloadRequest | None:
    """Resolve CLI arguments and user defaults into a validated request."""
    urls, positional_format, positional_quality = _parse_positional_arguments(
        args.url
    )
    if args.file:
        urls.extend(read_urls_from_file(args.file))
    if not urls:
        message = (
            "Error: No URLs found in the input file."
            if args.file
            else "Error: No URLs provided."
        )
        print_error(message)
        return None

    if args.items:
        try:
            parse_playlist_items(args.items)
        except ValueError as exc:
            print_error(f"Error: {exc}")
            return None

    fragments = (
        args.concurrent_fragments
        if args.concurrent_fragments is not None
        else user_config.concurrent_fragments
    )
    concurrency = (
        args.concurrent_downloads
        if args.concurrent_downloads is not None
        else user_config.concurrent_downloads
    )
    if not 1 <= fragments <= 32 or not 1 <= concurrency <= 32:
        print_error("Error: concurrency settings must be between 1 and 32.")
        return None
    if args.items and args.no_playlist:
        print_error("Error: --items cannot be combined with --no-playlist.")
        return None

    download_urls = []
    valid_url_count = 0
    invalid_url_errors: list[tuple[str, str]] = []
    for url in urls:
        validation_error = validate_url(url)
        if validation_error:
            invalid_url_errors.append((url, validation_error))
            download_urls.append(url)
            continue
        expanded_url = expand_url(url)
        validation_error = validate_url(expanded_url)
        if validation_error:
            invalid_url_errors.append((url, "Expanded URL is invalid"))
            download_urls.append(expanded_url)
            continue
        valid_url_count += 1
        download_urls.append(expanded_url)

    if not valid_url_count:
        for url, validation_error in invalid_url_errors:
            print_error(f"Error: {validation_error} ({redact_url(url)})")
        return None

    return DownloadRequest(
        urls=tuple(download_urls),
        file_format=args.file_format or positional_format or user_config.format,
        quality=args.quality or positional_quality or user_config.quality,
        output_dir=args.output or user_config.output_dir or os.getcwd(),
        playlist_items=args.items,
        no_playlist=args.no_playlist,
        show_progress=(
            not args.no_progress and not args.quiet and user_config.show_progress
        ),
        write_thumbnail=args.thumbnail or user_config.thumbnail,
        resume_download=not args.no_resume,
        download_archive=args.download_archive,
        audio_quality=args.audio_quality or user_config.audio_quality,
        write_subtitles=args.subtitles or user_config.write_subtitles,
        embed_subtitles=args.embed_subs or user_config.embed_subtitles,
        subtitle_languages=args.sub_langs or user_config.subtitle_languages,
        embed_metadata=args.embed_metadata or user_config.embed_metadata,
        embed_thumbnail=args.embed_thumbnail or user_config.embed_thumbnail,
        concurrent_fragments=fragments,
        concurrent_downloads=concurrency,
        rate_limit=args.limit_rate or user_config.rate_limit,
        proxy=args.proxy or user_config.proxy,
        cookies_from_browser=args.cookies_from_browser or user_config.cookies_from_browser,
        dry_run=args.dry_run,
        json_output=args.json_output,
    )


def _build_interactive_request(
    options: InteractiveOptions, args: argparse.Namespace, user_config: UserConfig
) -> DownloadRequest | None:
    """Validate interactive inputs and convert them to a download request."""
    validation_error = validate_url(options.url)
    if validation_error:
        print_error(f"Error: {validation_error} ({redact_url(options.url)})")
        return None
    expanded_url = expand_url(options.url)
    validation_error = validate_url(expanded_url)
    if validation_error:
        print_error(f"Error: Expanded URL is invalid ({redact_url(expanded_url)})")
        return None
    fragments = (
        args.concurrent_fragments
        if args.concurrent_fragments is not None
        else user_config.concurrent_fragments
    )
    concurrency = (
        args.concurrent_downloads
        if args.concurrent_downloads is not None
        else user_config.concurrent_downloads
    )
    if not 1 <= fragments <= 32 or not 1 <= concurrency <= 32:
        print_error("Error: concurrency settings must be between 1 and 32.")
        return None
    return DownloadRequest(
        urls=(expanded_url,),
        file_format=options.file_format,
        quality=options.quality,
        output_dir=options.output_dir,
        show_progress=not args.no_progress and not args.quiet,
        write_thumbnail=options.write_thumbnail,
        resume_download=not args.no_resume,
        download_archive=args.download_archive,
        audio_quality=args.audio_quality or user_config.audio_quality,
        write_subtitles=args.subtitles or user_config.write_subtitles,
        embed_subtitles=args.embed_subs or user_config.embed_subtitles,
        subtitle_languages=args.sub_langs or user_config.subtitle_languages,
        embed_metadata=args.embed_metadata or user_config.embed_metadata,
        embed_thumbnail=args.embed_thumbnail or user_config.embed_thumbnail,
        concurrent_fragments=(
            args.concurrent_fragments
            if args.concurrent_fragments is not None
            else user_config.concurrent_fragments
        ),
        concurrent_downloads=(
            args.concurrent_downloads
            if args.concurrent_downloads is not None
            else user_config.concurrent_downloads
        ),
        rate_limit=args.limit_rate or user_config.rate_limit,
        proxy=args.proxy or user_config.proxy,
        cookies_from_browser=args.cookies_from_browser or user_config.cookies_from_browser,
        dry_run=args.dry_run,
        json_output=args.json_output,
    )


def _run_download_request(request: DownloadRequest) -> int:
    """Execute a validated download request."""
    if request.dry_run:
        results: list[dict[str, Any]] = []
        try:
            for url in request.urls:
                media = get_media_info(
                    url,
                    proxy=request.proxy,
                    cookies_from_browser=request.cookies_from_browser,
                )
                results.append(
                    {
                        "url": redact_url(url),
                        "media": asdict(media) if media is not None else None,
                        "options": {
                            "format": request.file_format,
                            "quality": request.quality,
                            "output_dir": request.output_dir,
                            "audio_quality": request.audio_quality,
                            "write_thumbnail": request.write_thumbnail,
                            "subtitles": request.write_subtitles or request.embed_subtitles,
                            "embed_subtitles": request.embed_subtitles,
                            "subtitle_languages": request.subtitle_languages,
                            "embed_metadata": request.embed_metadata,
                            "embed_thumbnail": request.embed_thumbnail,
                            "playlist_items": request.playlist_items,
                            "no_playlist": request.no_playlist,
                            "resume_download": request.resume_download,
                            "concurrent_downloads": request.concurrent_downloads,
                            "concurrent_fragments": request.concurrent_fragments,
                            "rate_limit": request.rate_limit,
                            "proxy": bool(request.proxy),
                            "cookies_from_browser": request.cookies_from_browser,
                        },
                    }
                )
        except (
            OSError,
            ValueError,
            yt_dlp.utils.DownloadError,
            yt_dlp.utils.ExtractorError,
        ) as exc:
            message = f"Dry-run metadata extraction failed: {exc}"
            if request.json_output:
                print(json.dumps({"ok": False, "error": message}))
            else:
                print_error(message)
            return 1
        if request.json_output:
            print(json.dumps({"ok": True, "dry_run": True, "results": results}))
        else:
            for result in results:
                print(f"Would download: {result['url']}")
                if result["media"] is not None:
                    print(f"  Title: {result['media'].get('title', 'Unknown')}")
                print(f"  Format: {request.file_format}; output: {request.output_dir}")
        return 0

    requires_ffmpeg = request.file_format in AUDIO_FORMATS or any(
        (request.embed_subtitles, request.embed_metadata, request.embed_thumbnail)
    )
    if requires_ffmpeg and not check_ffmpeg():
        if request.json_output:
            print("Warning: FFmpeg not found in PATH. Audio extraction may fail.", file=sys.stderr)
        else:
            print_warning("Warning: FFmpeg not found in PATH. Audio extraction may fail.")
            print_info("Please install FFmpeg: https://ffmpeg.org/download.html")

    logger.info(
        "download_request_accepted",
        extra={
            "event_data": {
                "url_count": len(request.urls),
                "file_format": request.file_format,
                "playlist_items": request.playlist_items,
            }
        },
    )
    def perform_downloads() -> tuple[int, int]:
        if len(request.urls) == 1:
            succeeded = download_content(
                url=request.urls[0],
                quality=request.quality,
                file_format=request.file_format,
                output_dir=request.output_dir,
                playlist_items=request.playlist_items,
                no_playlist=request.no_playlist,
                show_progress=request.show_progress,
                write_thumbnail=request.write_thumbnail,
                resume_download=request.resume_download,
                download_archive=request.download_archive,
                audio_quality=request.audio_quality,
                write_subtitles=request.write_subtitles,
                embed_subtitles=request.embed_subtitles,
                subtitle_languages=request.subtitle_languages,
                embed_metadata=request.embed_metadata,
                embed_thumbnail=request.embed_thumbnail,
                concurrent_fragments=request.concurrent_fragments,
                rate_limit=request.rate_limit,
                proxy=request.proxy,
                cookies_from_browser=request.cookies_from_browser,
            )
            return (1, 0) if succeeded else (0, 1)
        return download_multiple(
            urls=list(request.urls),
            quality=request.quality,
            file_format=request.file_format,
            output_dir=request.output_dir,
            playlist_items=request.playlist_items,
            no_playlist=request.no_playlist,
            show_progress=request.show_progress,
            write_thumbnail=request.write_thumbnail,
            resume_download=request.resume_download,
            download_archive=request.download_archive,
            audio_quality=request.audio_quality,
            write_subtitles=request.write_subtitles,
            embed_subtitles=request.embed_subtitles,
            subtitle_languages=request.subtitle_languages,
            embed_metadata=request.embed_metadata,
            embed_thumbnail=request.embed_thumbnail,
            concurrent_fragments=request.concurrent_fragments,
            concurrent_downloads=request.concurrent_downloads,
            rate_limit=request.rate_limit,
            proxy=request.proxy,
            cookies_from_browser=request.cookies_from_browser,
        )

    if request.json_output:
        with contextlib.redirect_stdout(io.StringIO()):
            succeeded, failed = perform_downloads()
        print(
            json.dumps(
                {
                    "ok": failed == 0,
                    "successful": succeeded,
                    "failed": failed,
                    "urls": [redact_url(url) for url in request.urls],
                }
            )
        )
    else:
        succeeded, failed = perform_downloads()
    return 0 if failed == 0 else 1


def _run_config_init(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vmget config init")
    parser.add_argument("--path", default=None, help="Configuration file path")
    args = parser.parse_args(arguments)
    path = Path(args.path).expanduser() if args.path else get_config_paths()[0]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as config_file:
            config_file.write(get_sample_config())
    except FileExistsError:
        print_error(f"Error: Configuration file already exists: {path}")
        return 1
    except OSError as exc:
        print_error(f"Error: Could not initialize configuration at {path}: {exc}")
        return 1
    print_info(f"Created configuration file: {path}")
    return 0


def _run_history(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vmget history")
    parser.add_argument("--json", action="store_true", dest="json_output")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args(arguments)
    if args.limit < 1:
        print_error("Error: history limit must be at least 1.")
        return 1
    try:
        entries = list_downloads(args.limit)
    except (OSError, sqlite3.Error) as exc:
        print_error(f"Error: Could not read download history: {exc}")
        return 1
    if args.json_output:
        print(json.dumps({"downloads": entries}))
    else:
        for item in entries:
            print(f"{item['downloaded_at']}  {item['title'] or item['url']}  {item['output_path']}")
    return 0


def _run_updater(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vmget update")
    parser.parse_args(arguments)
    print_info("Updating yt-dlp...")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"],
            check=False,
        )
    except OSError as exc:
        print_error(f"Error: Could not start yt-dlp updater: {exc}")
        return 1
    if result.returncode:
        print_error(f"Error: yt-dlp update failed with exit code {result.returncode}.")
        return result.returncode
    print_info("yt-dlp is up to date.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse command-line options and run vmget."""
    arguments = list(argv) if argv is not None else sys.argv[1:]
    if arguments == ["--_vmget_worker"]:
        return run_ytdlp_worker_process()
    if arguments[:2] == ["config", "init"]:
        return _run_config_init(arguments[2:])
    if arguments and arguments[0] == "history":
        return _run_history(arguments[1:])
    if arguments and arguments[0] == "update":
        return _run_updater(arguments[1:])

    parser = create_parser()
    args = parser.parse_args(arguments)
    configure_logging(verbose=args.verbose, quiet=args.quiet)

    if args.show_config:
        print(get_sample_config())
        return 0

    if args.json_output and (args.interactive or (not args.url and not args.file)):
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "JSON mode requires URL input and cannot be interactive.",
                }
            )
        )
        return 1

    config_output = io.StringIO()
    if args.quiet or args.json_output:
        with contextlib.redirect_stdout(config_output):
            user_config = load_config()
    else:
        user_config = load_config()
    if args.json_output and config_output.getvalue():
        print(config_output.getvalue(), file=sys.stderr, end="")

    if args.json_output:
        captured_output = io.StringIO()
        with contextlib.redirect_stdout(captured_output):
            request = _build_download_request(args, user_config)
        if request is None:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": captured_output.getvalue().strip()
                        or "Invalid download request.",
                    }
                )
            )
            return 1
    elif args.interactive or (not args.url and not args.file):
        from vmget.interactive import run_interactive_mode

        interactive_options = run_interactive_mode()
        if interactive_options is None:
            return 1
        request = _build_interactive_request(interactive_options, args, user_config)
    else:
        request = _build_download_request(args, user_config)

    if request is None:
        return 1

    if args.quiet and not args.json_output:
        with contextlib.redirect_stdout(io.StringIO()):
            return _run_download_request(request)
    return _run_download_request(request)


if __name__ == "__main__":
    sys.exit(main())
