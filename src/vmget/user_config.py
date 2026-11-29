"""User configuration file handling for vmget."""

import os
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vmget.config import (
    DEFAULT_AUDIO_QUALITY,
    DEFAULT_VIDEO_QUALITY,
    SUPPORTED_FORMATS,
    SUPPORTED_QUALITIES,
)

logger = logging.getLogger(__name__)


def _valid_audio_quality(value: str) -> bool:
    if value.isdigit():
        number = int(value)
        return number <= 10 or 32 <= number <= 320
    bitrate = re.fullmatch(r"([1-9]\d*)K", value, re.IGNORECASE)
    return bitrate is not None and 32 <= int(bitrate.group(1)) <= 320


@dataclass
class UserConfig:
    """User configuration settings."""

    # Default format for downloads
    format: str = "mp4"
    # Default quality for video downloads
    quality: str = DEFAULT_VIDEO_QUALITY
    # Default output directory (None means current directory)
    output_dir: str | None = None
    # Whether to show progress by default
    show_progress: bool = True
    # Whether to save thumbnails by default
    thumbnail: bool = False
    audio_quality: str = DEFAULT_AUDIO_QUALITY
    write_subtitles: bool = False
    embed_subtitles: bool = False
    subtitle_languages: str = "en.*,en"
    embed_metadata: bool = False
    embed_thumbnail: bool = False
    concurrent_fragments: int = 1
    concurrent_downloads: int = 1
    rate_limit: str | None = None
    proxy: str | None = None
    cookies_from_browser: str | None = None

    def validate(self) -> list[str]:
        """Validate configuration values.

        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []

        if self.format and self.format.lower() not in SUPPORTED_FORMATS:
            errors.append(
                f"Invalid format '{self.format}'. "
                f"Supported: {', '.join(SUPPORTED_FORMATS)}"
            )

        if self.quality and self.quality.lower() not in SUPPORTED_QUALITIES:
            errors.append(
                f"Invalid quality '{self.quality}'. "
                f"Supported: {', '.join(SUPPORTED_QUALITIES)}"
            )

        if self.output_dir:
            expanded = os.path.expanduser(self.output_dir)
            if not os.path.isdir(expanded) and os.path.exists(expanded):
                errors.append(
                    f"Output path '{self.output_dir}' exists but is not a directory"
                )

        if not _valid_audio_quality(self.audio_quality):
            errors.append("Invalid audio_quality. Use a quality number or bitrate such as 192K")
        if not 1 <= self.concurrent_fragments <= 32:
            errors.append("concurrent_fragments must be between 1 and 32")
        if not 1 <= self.concurrent_downloads <= 32:
            errors.append("concurrent_downloads must be between 1 and 32")
        return errors


def get_config_paths() -> list[Path]:
    """Get list of possible configuration file paths in priority order.

    Returns:
        List of Path objects for possible config file locations
    """
    paths = []

    # Check for VMGET_CONFIG environment variable first
    env_config = os.environ.get("VMGET_CONFIG")
    if env_config:
        paths.append(Path(env_config))

    # Get home directory
    home = Path.home()

    # Platform-specific config locations
    if sys.platform == "win32":
        # Windows: Check APPDATA and home directory
        appdata = os.environ.get("APPDATA")
        if appdata:
            paths.append(Path(appdata) / "vmget" / "config.toml")
        paths.append(home / "vmget.toml")
        paths.append(home / ".vmgetrc")
    else:
        # Unix-like: Follow XDG spec and common conventions
        xdg_config = os.environ.get("XDG_CONFIG_HOME")
        if xdg_config:
            paths.append(Path(xdg_config) / "vmget" / "config.toml")
        else:
            paths.append(home / ".config" / "vmget" / "config.toml")
        paths.append(home / ".vmgetrc")
        paths.append(home / "vmget.toml")

    return paths


def _parse_toml_simple(content: str) -> dict[str, Any]:
    """Parse a simple TOML file without external dependencies.

    This is a basic parser that handles simple key-value pairs.
    For full TOML support, use tomllib (Python 3.11+).

    Args:
        content: TOML file content

    Returns:
        Dictionary of parsed values
    """
    result: dict[str, Any] = {}

    for line in content.splitlines():
        # Strip whitespace
        line = line.strip()

        # Skip empty lines and comments
        if not line or line.startswith("#"):
            continue

        # Skip section headers (we flatten everything for simplicity)
        if line.startswith("["):
            continue

        # Parse key = value
        if "=" in line:
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()

            # Parse value based on type
            if value.lower() in ("true", "false"):
                result[key] = value.lower() == "true"
            elif value.startswith('"') and value.endswith('"'):
                result[key] = value[1:-1]
            elif value.startswith("'") and value.endswith("'"):
                result[key] = value[1:-1]
            else:
                # Try to parse as number
                try:
                    if "." in value:
                        result[key] = float(value)
                    else:
                        result[key] = int(value)
                except ValueError:
                    # Keep as string
                    result[key] = value

    return result


def _parse_toml(content: str) -> dict[str, Any]:
    """Parse TOML content using tomllib if available, fallback to simple parser.

    Args:
        content: TOML file content

    Returns:
        Dictionary of parsed values
    """
    try:
        import tomllib

        return tomllib.loads(content)
    except ImportError:
        return _parse_toml_simple(content)


def load_config() -> UserConfig:
    """Load user configuration from config file.

    Searches for config files in standard locations and returns
    a UserConfig with values from the first found config file.

    Returns:
        UserConfig instance (with defaults if no config file found)
    """
    config = UserConfig()

    for config_path in get_config_paths():
        if config_path.exists():
            try:
                content = config_path.read_text(encoding="utf-8")
                data = _parse_toml(content)

                # Map config file keys to UserConfig fields
                if "format" in data:
                    config.format = str(data["format"]).lower()
                if "quality" in data:
                    config.quality = str(data["quality"]).lower()
                if "output_dir" in data or "output" in data:
                    raw_dir = data.get("output_dir") or data.get("output")
                    config.output_dir = os.path.expanduser(str(raw_dir))
                if "show_progress" in data:
                    config.show_progress = bool(data["show_progress"])
                if "progress" in data:
                    config.show_progress = bool(data["progress"])
                if "thumbnail" in data:
                    config.thumbnail = bool(data["thumbnail"])
                if "audio_quality" in data:
                    config.audio_quality = str(data["audio_quality"])
                if "write_subtitles" in data:
                    config.write_subtitles = bool(data["write_subtitles"])
                if "embed_subtitles" in data:
                    config.embed_subtitles = bool(data["embed_subtitles"])
                if "subtitle_languages" in data:
                    config.subtitle_languages = str(data["subtitle_languages"])
                if "embed_metadata" in data:
                    config.embed_metadata = bool(data["embed_metadata"])
                if "embed_thumbnail" in data:
                    config.embed_thumbnail = bool(data["embed_thumbnail"])
                if "concurrent_fragments" in data:
                    config.concurrent_fragments = int(data["concurrent_fragments"])
                if "concurrent_downloads" in data:
                    config.concurrent_downloads = int(data["concurrent_downloads"])
                if "rate_limit" in data:
                    config.rate_limit = str(data["rate_limit"])
                if "proxy" in data:
                    config.proxy = str(data["proxy"])
                if "cookies_from_browser" in data:
                    config.cookies_from_browser = str(data["cookies_from_browser"])

                # Validate the config
                errors = config.validate()
                if errors:
                    from vmget.colors import print_warning

                    logger.warning(
                        "config_validation_failed",
                        extra={
                            "event_data": {
                                "config_name": config_path.name,
                                "error_count": len(errors),
                            }
                        },
                    )
                    print_warning(f"Warning: Config file {config_path} has issues:")
                    for err in errors:
                        print_warning(f"  - {err}")

                    if config.format.lower() not in SUPPORTED_FORMATS:
                        config.format = "mp4"
                    if config.quality.lower() not in SUPPORTED_QUALITIES:
                        config.quality = DEFAULT_VIDEO_QUALITY
                    if config.output_dir:
                        expanded_dir = os.path.expanduser(config.output_dir)
                        if os.path.exists(expanded_dir) and not os.path.isdir(
                            expanded_dir
                        ):
                            config.output_dir = None
                    if not _valid_audio_quality(config.audio_quality):
                        config.audio_quality = DEFAULT_AUDIO_QUALITY
                    if not 1 <= config.concurrent_fragments <= 32:
                        config.concurrent_fragments = 1
                    if not 1 <= config.concurrent_downloads <= 32:
                        config.concurrent_downloads = 1

                return config

            except (OSError, UnicodeError, ValueError) as e:
                from vmget.colors import print_warning

                logger.warning(
                    "config_load_failed",
                    extra={
                        "event_data": {
                            "config_name": config_path.name,
                            "error_type": type(e).__name__,
                        }
                    },
                )
                print_warning(f"Warning: Could not load config from {config_path}: {e}")

    return config


def get_sample_config() -> str:
    """Get sample configuration file content.

    Returns:
        Sample TOML configuration content
    """
    return """# VMGET Configuration File
# Place this file at one of these locations:
#   - ~/.vmgetrc
#   - ~/.config/vmget/config.toml (Linux/macOS)
#   - %APPDATA%\\vmget\\config.toml (Windows)
# Or set VMGET_CONFIG environment variable to a custom path.

# Default output format (mp4, webm, mkv, mp3, m4a, wav, flac, aac, opus)
format = "mp4"

# Default video quality (360p, 480p, 720p, 1080p, 1440p, 2160p, best)
quality = "720p"

# Default output directory (use ~ for home directory)
# output_dir = "~/Videos/vmget"

# Show progress bar during download
show_progress = true

# Save video thumbnail as JPG file
thumbnail = false

# Convert audio to this bitrate (or yt-dlp quality number 0-10)
audio_quality = "192"

# Subtitle settings
write_subtitles = false
embed_subtitles = false
subtitle_languages = "en.*,en"

# Embed metadata and thumbnails in media files
embed_metadata = false
embed_thumbnail = false

# Parallelism and network settings
concurrent_downloads = 1
concurrent_fragments = 1
# rate_limit = "2M"
# proxy = "http://127.0.0.1:8080"
# cookies_from_browser = "firefox"
"""
