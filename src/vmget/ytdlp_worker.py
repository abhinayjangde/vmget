"""Isolated subprocess entry point for yt-dlp operations."""

import json
import os
import shutil
import sys
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

import yt_dlp

from vmget.models import PlaylistInfo, VideoInfo
from vmget.utils import is_path_within_directory, redact_sensitive_text


def _emit(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _metadata(url: str, request_options: dict[str, Any] | None = None) -> int:
    options = {
        "quiet": True,
        "extract_flat": True,
        "no_warnings": True,
        "ignoreconfig": True,
        "no_call_home": True,
        "cachedir": False,
        "socket_timeout": 15,
    }
    if request_options:
        options.update(
            {
                key: value
                for key, value in request_options.items()
                if key in {"proxy", "cookiesfrombrowser"} and value
            }
        )
    with yt_dlp.YoutubeDL(options) as ydl:
        raw_info = ydl.extract_info(url, download=False)

    if not isinstance(raw_info, Mapping):
        _emit({"type": "result", "media": None})
        return 0

    if raw_info.get("_type") == "playlist":
        _emit(
            {
                "type": "result",
                "media": {
                    "type": "playlist",
                    "data": asdict(PlaylistInfo.from_yt_dlp(raw_info)),
                },
            }
        )
    else:
        _emit(
            {
                "type": "result",
                "media": {
                    "type": "video",
                    "data": asdict(VideoInfo.from_yt_dlp(raw_info)),
                },
            }
        )
    return 0


def _expected_output_paths(
    ydl: yt_dlp.YoutubeDL, info: dict[str, Any], options: dict[str, Any]
) -> list[str]:
    filename = ydl.prepare_filename(info)
    if not filename or filename == "-":
        return []

    extensions = [info.get("ext")]
    merge_format = options.get("merge_output_format")
    if isinstance(merge_format, str):
        extensions.append(merge_format.split("/", 1)[0])
    for postprocessor in options.get("postprocessors", []):
        if (
            postprocessor.get("key") == "FFmpegExtractAudio"
            and isinstance(postprocessor.get("preferredcodec"), str)
        ):
            extensions.append(postprocessor["preferredcodec"])

    paths = [filename]
    stem, _ = os.path.splitext(filename)
    for extension in extensions:
        if isinstance(extension, str) and extension:
            paths.append(f"{stem}.{extension}")
    return list(dict.fromkeys(paths))


def _download(request: dict[str, Any]) -> int:
    options = request["options"]
    output_dir = request["output_dir"]
    urls = request["urls"]
    options.update(
        {
            "quiet": True,
            "no_warnings": True,
            "ignoreconfig": True,
            "no_call_home": True,
            "cachedir": False,
            "socket_timeout": 15,
            "retries": 3,
            "overwrites": False,
        }
    )
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        options["ffmpeg_location"] = os.path.abspath(ffmpeg_path)

    def progress_hook(progress: dict[str, Any]) -> None:
        keys = (
            "status",
            "filename",
            "total_bytes",
            "total_bytes_estimate",
            "downloaded_bytes",
            "speed",
            "eta",
        )
        _emit(
            {
                "type": "progress",
                "data": {
                    key: progress[key]
                    for key in keys
                    if isinstance(progress.get(key), (str, int, float))
                },
            }
        )

    options["progress_hooks"] = [progress_hook]
    with yt_dlp.YoutubeDL(options) as ydl:

        def validate_output(info: dict[str, Any], *, incomplete: bool = False):
            title = info.get("title")
            if isinstance(title, str):
                info["title"] = redact_sensitive_text(title)
            output_paths = _expected_output_paths(ydl, info, options)
            if not output_paths or any(
                not is_path_within_directory(output_dir, path)
                for path in output_paths
            ):
                _emit({"type": "rejected", "reason": "unsafe_output_path"})
                return "Refusing an unsafe output path"

            existing_path = next(
                (path for path in output_paths if os.path.lexists(path)), None
            )
            if existing_path:
                _emit(
                    {
                        "type": "warning",
                        "filename": os.path.basename(existing_path),
                        "reason": "file_exists",
                    }
                )
                return "Output file already exists; refusing to overwrite"
            return None

        ydl.params["match_filter"] = validate_output
        result = ydl.download(urls)
    _emit({"type": "result", "exit_code": result})
    return 0


def main() -> int:
    """Run one metadata or download operation received over standard input."""
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("Worker request must be an object")

        mode = request.get("mode")
        if mode == "metadata":
            options = request.get("options")
            return _metadata(
                request["url"], options if isinstance(options, dict) else None
            )
        if mode == "download":
            return _download(request)
        raise ValueError("Unsupported worker operation")
    except (
        yt_dlp.utils.DownloadError,
        yt_dlp.utils.ExtractorError,
        OSError,
        TypeError,
        ValueError,
        KeyError,
        json.JSONDecodeError,
    ) as exc:
        _emit({"type": "error", "error_type": type(exc).__name__})
        return 1


if __name__ == "__main__":
    sys.exit(main())
