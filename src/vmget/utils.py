"""Utility functions for vmget."""

import os
import re
import shutil
import http.client
import logging
import urllib.parse
import urllib.request
from urllib.error import URLError
from vmget.config import SAFE_FILENAME_CHARS

logger = logging.getLogger(__name__)


def sanitize_filename(filename: str) -> str:
    """Return a portable, non-empty filename component.

    Args:
        filename: Original filename

    Returns:
        Sanitized filename safe for filesystem
    """
    sanitized_chars = []
    for character in filename:
        if character.isalnum() or character in SAFE_FILENAME_CHARS or character == ".":
            sanitized_chars.append(character)
        elif ord(character) < 32 or character in '<>:"/\\|?*':
            sanitized_chars.append("_")
    sanitized = "".join(sanitized_chars)
    sanitized = re.sub(r"_+", "_", sanitized).strip(" .")
    sanitized = sanitized[:180].rstrip(" .")

    if not sanitized:
        return "download"

    reserved_names = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    if sanitized.split(".", 1)[0].upper() in reserved_names:
        sanitized = f"_{sanitized}"

    return sanitized


def validate_url(url: str) -> str | None:
    """Return a validation error for malformed or non-web URLs."""
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return "URL must include a valid http:// or https:// address."
        parsed.port
    except ValueError:
        return "URL is malformed."
    return None


def parse_playlist_items(items: str) -> list[tuple[int, int]]:
    """Parse comma-separated positive playlist indices and inclusive ranges."""
    if not re.fullmatch(r"\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*", items):
        raise ValueError(
            "Playlist items must be positive indices or ascending ranges "
            "(for example: 1-3,5,7-10)."
        )

    ranges = []
    for part in items.split(","):
        if "-" in part:
            start_text, end_text = part.split("-", 1)
            start, end = int(start_text), int(end_text)
        else:
            start = end = int(part)
        if start < 1 or end < 1 or start > end:
            raise ValueError(
                "Playlist item indices must be positive and ranges must ascend."
            )
        ranges.append((start, end))
    return ranges


def ensure_directory(path: str) -> bool:
    """Create directory if it doesn't exist.

    Args:
        path: Directory path to create

    Returns:
        True if directory exists or was created, False on error
    """
    if not path:
        return True

    if os.path.exists(path):
        if os.path.isdir(path):
            return True

        from vmget.colors import print_error

        print_error(f"Error: Output path '{path}' is not a directory")
        return False

    try:
        os.makedirs(path)
        from vmget.colors import info, highlight

        print(f"{info('Created directory:')} {highlight(path)}")
        return True
    except OSError as e:
        logger.error(
            "output_directory_creation_failed",
            extra={"event_data": {"error_type": type(e).__name__}},
        )
        from vmget.colors import print_error

        print_error(f"Error: Could not create directory '{path}': {e}")
        return False


def check_ffmpeg() -> bool:
    """Check if FFmpeg is installed and available in PATH.

    Returns:
        True if FFmpeg is available, False otherwise
    """
    return shutil.which("ffmpeg") is not None


def format_size(bytes_size: int) -> str:
    """Format bytes to human-readable size.

    Args:
        bytes_size: Size in bytes

    Returns:
        Human-readable size string (e.g., "1.5 MB")
    """
    size: float = bytes_size
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} PB"


def is_playlist_url(url: str) -> bool:
    """Check if URL likely contains a playlist.

    Args:
        url: URL to check

    Returns:
        True if URL appears to be a playlist
    """
    playlist_indicators = [
        "playlist?list=",
        "&list=",
        "/playlist/",
        "/sets/",  # SoundCloud
        "/album/",  # Bandcamp, Spotify
    ]
    return any(indicator in url.lower() for indicator in playlist_indicators)


def format_time(seconds: int | float | None) -> str:
    """Format seconds to human-readable time string.

    Args:
        seconds: Time in seconds

    Returns:
        Formatted time string (e.g., "1:23:45" or "12:34")
    """
    if seconds is None or seconds < 0:
        return "--:--"

    seconds = int(seconds)

    if seconds >= 3600:
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        return f"{hours}:{minutes:02d}:{secs:02d}"
    else:
        minutes = seconds // 60
        secs = seconds % 60
        return f"{minutes:02d}:{secs:02d}"


def read_urls_from_file(filepath: str) -> list[str]:
    """Read URLs from a text file (one URL per line).

    Args:
        filepath: Path to the file containing URLs

    Returns:
        List of URLs (empty lines and comments starting with # are ignored)
    """
    urls = []

    try:
        with open(filepath, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                # Skip empty lines and comments
                if line and not line.startswith("#"):
                    urls.append(line)
    except FileNotFoundError:
        logger.error(
            "url_file_not_found",
            extra={"event_data": {"file_name": os.path.basename(filepath)}},
        )
        from vmget.colors import print_error

        print_error(f"Error: File not found: {filepath}")
    except IOError as e:
        logger.error(
            "url_file_read_failed",
            extra={
                "event_data": {
                    "file_name": os.path.basename(filepath),
                    "error_type": type(e).__name__,
                }
            },
        )
        from vmget.colors import print_error

        print_error(f"Error reading file {filepath}: {e}")

    return urls


def expand_url(url: str) -> str:
    """Expand shortened URLs to their final destination.

    Args:
        url: Potentially shortened URL

    Returns:
        Expanded URL or original URL if expansion fails
    """
    known_shorteners = {
        "amzn.in",
        "amzn.com",
        "amzn.to",
        "bit.ly",
        "goo.gl",
        "tinyurl.com",
        "ow.ly",
        "t.co",
    }

    host = None
    try:
        parsed = urllib.parse.urlparse(url)
        host = parsed.netloc
        if parsed.netloc.lower() in known_shorteners or any(
            parsed.netloc.lower().endswith("." + s) for s in known_shorteners
        ):
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                },
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                expanded = response.url
                if expanded and expanded != url:
                    from vmget.colors import info, highlight

                    print(
                        f"{info('Expanded URL:')} {highlight(url)} -> {highlight(expanded)}"
                    )
                    return expanded
    except (URLError, http.client.HTTPException, OSError, ValueError) as exc:
        logger.warning(
            "short_url_expansion_failed",
            extra={
                "event_data": {
                    "host": host,
                    "error_type": type(exc).__name__,
                }
            },
        )

    return url
