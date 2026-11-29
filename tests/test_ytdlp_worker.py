"""Tests for the isolated yt-dlp worker protocol."""

import io
import json
import sys
from unittest.mock import MagicMock, patch

from vmget.downloader import ProgressHook, _run_ytdlp_worker, _worker_command
from vmget import ytdlp_worker


def test_worker_command_uses_isolated_python_mode():
    if getattr(sys, "frozen", False):
        assert _worker_command() == [sys.executable, "--_vmget_worker"]
    else:
        assert _worker_command() == [
            sys.executable,
            "-I",
            "-m",
            "vmget.ytdlp_worker",
        ]


@patch("vmget.downloader.subprocess.Popen")
def test_worker_uses_a_separate_process_and_forwards_progress(mock_popen):
    process = MagicMock()
    process.stdin = MagicMock()
    process.stdout = io.StringIO(
        '{"type":"progress","data":{"status":"finished","filename":"video.mp4"}}\n'
        '{"type":"result","exit_code":0}\n'
    )
    process.wait.return_value = 0
    process.poll.return_value = 0
    mock_popen.return_value = process
    progress = ProgressHook(show_progress=False)

    result = _run_ytdlp_worker(
        {"mode": "download", "urls": ["https://example.com/video"]}, progress
    )

    assert result["exit_code"] == 0
    assert progress.downloaded_files == ["video.mp4"]
    popen_args, popen_kwargs = mock_popen.call_args
    assert popen_args[0] == _worker_command()
    assert popen_kwargs["shell"] is False
    if sys.platform == "win32":
        assert popen_kwargs["creationflags"] != 0
    else:
        assert popen_kwargs["start_new_session"] is True
    written_request = json.loads(process.stdin.write.call_args.args[0])
    assert written_request["mode"] == "download"


def test_worker_reports_existing_files_without_overwriting(tmp_path, monkeypatch):
    output_file = tmp_path / "existing.mp4"
    output_file.write_bytes(b"existing content")
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.__exit__.return_value = False
    mock_ydl.params = {}
    mock_ydl.prepare_filename.return_value = str(output_file)

    def download(_urls):
        callback = mock_ydl.params["match_filter"]
        assert callback({"title": "existing", "ext": "mp4"}) is not None
        return 0

    mock_ydl.download.side_effect = download
    youtube_dl = MagicMock(return_value=mock_ydl)
    monkeypatch.setattr(ytdlp_worker.yt_dlp, "YoutubeDL", youtube_dl)
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps(
                {
                    "mode": "download",
                    "urls": ["https://example.com/video"],
                    "output_dir": str(tmp_path),
                    "options": {"outtmpl": str(tmp_path / "%(title)s.%(ext)s")},
                }
            )
        ),
    )
    output = io.StringIO()
    monkeypatch.setattr("sys.stdout", output)

    assert ytdlp_worker.main() == 0
    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert events[0]["type"] == "warning"
    assert events[0]["filename"] == "existing.mp4"
    assert youtube_dl.call_args.args[0]["overwrites"] is False
    assert output_file.read_bytes() == b"existing content"


def test_worker_rejects_output_paths_outside_the_download_directory(
    tmp_path, monkeypatch
):
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.__exit__.return_value = False
    mock_ydl.params = {}
    mock_ydl.prepare_filename.return_value = str(tmp_path.parent / "outside.mp4")

    def download(_urls):
        callback = mock_ydl.params["match_filter"]
        assert callback({"title": "outside", "ext": "mp4"}) is not None
        return 0

    mock_ydl.download.side_effect = download
    monkeypatch.setattr(ytdlp_worker.yt_dlp, "YoutubeDL", lambda _options: mock_ydl)
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps(
                {
                    "mode": "download",
                    "urls": ["https://example.com/video"],
                    "output_dir": str(tmp_path),
                    "options": {"outtmpl": str(tmp_path / "%(title)s.%(ext)s")},
                }
            )
        ),
    )
    output = io.StringIO()
    monkeypatch.setattr("sys.stdout", output)

    assert ytdlp_worker.main() == 0
    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert events[0] == {"type": "rejected", "reason": "unsafe_output_path"}


def test_metadata_worker_applies_proxy_and_browser_cookies(monkeypatch):
    mock_ydl = MagicMock()
    mock_ydl.__enter__.return_value = mock_ydl
    mock_ydl.__exit__.return_value = False
    mock_ydl.extract_info.return_value = {"id": "abc", "title": "Private"}
    youtube_dl = MagicMock(return_value=mock_ydl)
    monkeypatch.setattr(ytdlp_worker.yt_dlp, "YoutubeDL", youtube_dl)
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps(
                {
                    "mode": "metadata",
                    "url": "https://example.com/private",
                    "options": {
                        "proxy": "http://localhost:8080",
                        "cookiesfrombrowser": ["firefox", None, None, None],
                    },
                }
            )
        ),
    )
    output = io.StringIO()
    monkeypatch.setattr("sys.stdout", output)

    assert ytdlp_worker.main() == 0
    options = youtube_dl.call_args.args[0]
    assert options["proxy"] == "http://localhost:8080"
    assert options["cookiesfrombrowser"] == ["firefox", None, None, None]
