"""Tests for vmget downloader module."""

import os
from pathlib import PureWindowsPath
import pytest
from unittest.mock import patch, MagicMock

from vmget.downloader import (
    get_playlist_info,
    get_video_info,
    get_media_info,
    build_ydl_options,
    download_content,
    download_multiple,
    is_audio_format,
    ProgressHook,
)
from vmget.config import DEFAULT_VIDEO_QUALITY, DEFAULT_AUDIO_QUALITY
from vmget.models import PlaylistInfo, VideoInfo
from vmget.logging_utils import configure_logging


class TestBuildYdlOptions:
    """Tests for build_ydl_options function."""

    def test_mp3_options(self, tmp_path):
        opts = build_ydl_options("mp3", "720p", str(tmp_path), is_playlist=False)

        assert opts["format"] == "bestaudio/best"
        assert "postprocessors" in opts
        assert opts["postprocessors"][0]["key"] == "FFmpegExtractAudio"
        assert opts["postprocessors"][0]["preferredcodec"] == "mp3"
        assert opts["postprocessors"][0]["preferredquality"] == DEFAULT_AUDIO_QUALITY

    def test_mp4_options_720p(self, tmp_path):
        opts = build_ydl_options("mp4", "720p", str(tmp_path), is_playlist=False)

        # MP4 prefers H.264 (avc) for Premiere Pro compatibility
        assert "vcodec^=avc" in opts["format"]
        assert "height<=720" in opts["format"]
        assert opts["merge_output_format"] == "mp4"

    def test_mp4_options_1080p(self, tmp_path):
        opts = build_ydl_options("mp4", "1080p", str(tmp_path), is_playlist=False)

        assert "height<=1080" in opts["format"]
        assert "vcodec^=avc" in opts["format"]

    def test_mp4_options_best_quality(self, tmp_path):
        opts = build_ydl_options("mp4", "best", str(tmp_path), is_playlist=False)

        # MP4 prefers H.264 (avc) + AAC audio for Premiere Pro compatibility
        assert "vcodec^=avc" in opts["format"]
        assert "acodec^=mp4a" in opts["format"]
        assert "bestvideo+bestaudio/best" in opts["format"]  # Fallback

    def test_playlist_output_template(self, tmp_path):
        opts = build_ydl_options("mp4", "720p", str(tmp_path), is_playlist=True)

        assert "%(playlist_index)s" in opts["outtmpl"]

    def test_single_video_output_template(self, tmp_path):
        opts = build_ydl_options("mp4", "720p", str(tmp_path), is_playlist=False)

        assert "%(playlist_index)s" not in opts["outtmpl"]
        assert "%(title)s" in opts["outtmpl"]
        assert "%(id)s" in opts["outtmpl"]

    def test_resume_and_archive_options(self, tmp_path):
        opts = build_ydl_options(
            "mp4",
            "720p",
            str(tmp_path),
            resume_download=False,
            download_archive=str(tmp_path / "archive.txt"),
        )

        assert opts["continuedl"] is False
        assert opts["download_archive"] == str(tmp_path / "archive.txt")

    def test_output_template_handles_native_paths_with_spaces_and_unicode(self, tmp_path):
        output_dir = tmp_path / "My Videos" / "旅行"
        opts = build_ydl_options(
            "mp4", "720p", str(output_dir), is_playlist=False
        )

        assert opts["outtmpl"] == os.path.join(
            str(output_dir), "%(title)s [%(id)s].%(ext)s"
        )
        assert PureWindowsPath(opts["outtmpl"]).parent == PureWindowsPath(
            str(output_dir)
        )


class TestGetPlaylistInfo:
    """Tests for get_playlist_info function."""

    @patch("vmget.downloader.YoutubeDL")
    def test_returns_playlist_info(self, mock_ydl_class):
        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl.extract_info.return_value = {
            "_type": "playlist",
            "title": "Test Playlist",
            "entries": [{"id": "1"}, {"id": "2"}],
        }
        mock_ydl_class.return_value = mock_ydl

        result = get_playlist_info("https://youtube.com/playlist?list=test")

        assert result is not None
        assert result.title == "Test Playlist"
        assert result.entry_count == 2

    @patch("vmget.downloader.YoutubeDL")
    def test_returns_none_for_single_video(self, mock_ydl_class):
        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl.extract_info.return_value = {
            "_type": "video",
            "title": "Single Video",
        }
        mock_ydl_class.return_value = mock_ydl

        result = get_playlist_info("https://youtube.com/watch?v=test")

        assert result is None

    @patch("vmget.downloader.YoutubeDL")
    def test_returns_typed_video_info(self, mock_ydl_class):
        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl.extract_info.return_value = {"_type": "video", "title": "Sample"}
        mock_ydl_class.return_value = mock_ydl

        result = get_video_info("https://youtube.com/watch?v=test")

        assert result == VideoInfo("Sample")

    @patch("vmget.downloader.YoutubeDL")
    def test_propagates_extraction_errors(self, mock_ydl_class):
        import yt_dlp

        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl.extract_info.side_effect = yt_dlp.utils.DownloadError(
            "Network error"
        )
        mock_ydl_class.return_value = mock_ydl

        with pytest.raises(yt_dlp.utils.DownloadError):
            get_playlist_info("https://invalid-url.com")


class TestDownloadContent:
    """Tests for download_content function."""

    def test_invalid_format_returns_false(self, tmp_path):
        result = download_content(
            url="https://youtube.com/watch?v=test",
            file_format="avi",
            output_dir=str(tmp_path),
        )
        assert result is False

    @patch("vmget.downloader.YoutubeDL")
    def test_invalid_url_returns_false_without_extractor(self, mock_ydl_class, tmp_path):
        result = download_content(
            url="not-a-url",
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        assert result is False
        mock_ydl_class.assert_not_called()

    @patch("vmget.downloader.YoutubeDL")
    @patch("vmget.downloader.get_media_info")
    def test_playlist_range_exceeding_playlist_size_is_rejected(
        self, mock_media_info, mock_ydl_class, tmp_path
    ):
        mock_media_info.return_value = PlaylistInfo(
            title="Playlist",
            playlist_id="playlist-id",
            entry_count=2,
            total_items=2,
        )

        result = download_content(
            url="https://youtube.com/playlist?list=test",
            file_format="mp4",
            output_dir=str(tmp_path),
            playlist_items="1-3",
        )

        assert result is False
        mock_ydl_class.assert_not_called()

    @patch("vmget.downloader.get_media_info")
    def test_metadata_download_error_is_reported(
        self, mock_media_info, tmp_path, capsys
    ):
        import yt_dlp

        configure_logging(verbose=True)
        mock_media_info.side_effect = yt_dlp.utils.DownloadError("Metadata failed")

        result = download_content(
            url="https://youtube.com/watch?v=test",
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        assert result is False
        assert "metadata_extraction_failed" in capsys.readouterr().err

    @patch("vmget.downloader.YoutubeDL")
    @patch(
        "vmget.downloader.get_media_info",
        return_value=VideoInfo("Test Video"),
    )
    def test_keyboard_interrupt_is_reported(
        self, mock_media_info, mock_ydl_class, tmp_path, capsys
    ):
        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl.download.side_effect = KeyboardInterrupt
        mock_ydl_class.return_value = mock_ydl

        result = download_content(
            url="https://youtube.com/watch?v=test",
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        assert result is False
        assert "Download cancelled by user" in capsys.readouterr().out

    @patch("vmget.downloader.get_media_info", side_effect=RuntimeError("unexpected"))
    def test_unexpected_metadata_error_is_not_swallowed(
        self, mock_media_info, tmp_path
    ):
        with pytest.raises(RuntimeError, match="unexpected"):
            download_content(
                url="https://youtube.com/watch?v=test",
                file_format="mp4",
                output_dir=str(tmp_path),
            )

    @patch("vmget.downloader.YoutubeDL")
    @patch("vmget.downloader.get_media_info")
    def test_successful_download(
        self, mock_media_info, mock_ydl_class, tmp_path
    ):
        mock_media_info.return_value = VideoInfo(
            title="Test Video", duration=120, uploader="Test Channel"
        )

        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl.download.return_value = 0
        mock_ydl_class.return_value = mock_ydl

        result = download_content(
            url="https://youtube.com/watch?v=test",
            file_format="mp4",
            quality="720p",
            output_dir=str(tmp_path),
        )

        assert result is True
        assert mock_ydl_class.call_args.args[0]["continuedl"] is True

    @patch("vmget.downloader.YoutubeDL")
    @patch("vmget.downloader.get_media_info")
    def test_download_error_returns_false(
        self, mock_media_info, mock_ydl_class, tmp_path
    ):
        import yt_dlp

        mock_media_info.return_value = VideoInfo(title="Test Video")

        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl.download.side_effect = yt_dlp.utils.DownloadError("Download failed")
        mock_ydl_class.return_value = mock_ydl

        result = download_content(
            url="https://youtube.com/watch?v=invalid",
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        assert result is False

    @patch("vmget.downloader.YoutubeDL")
    @patch("vmget.downloader.get_media_info")
    def test_nonzero_download_result_returns_false(
        self, mock_media_info, mock_ydl_class, tmp_path
    ):
        mock_media_info.return_value = VideoInfo(title="Test Video")

        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl.download.return_value = 1
        mock_ydl_class.return_value = mock_ydl

        result = download_content(
            url="https://youtube.com/watch?v=failed",
            file_format="mp4",
            quality="720p",
            output_dir=str(tmp_path),
        )

        assert result is False

    @patch("vmget.downloader.YoutubeDL")
    @patch("vmget.downloader.get_media_info", return_value=VideoInfo("Test Video"))
    def test_partial_download_is_reported(
        self, mock_media_info, mock_ydl_class, tmp_path, capsys
    ):
        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)

        def partial_download(_urls):
            hook = mock_ydl_class.call_args.args[0]["progress_hooks"][0]
            hook({"status": "finished", "filename": "complete.mp4"})
            hook({"status": "error", "filename": "failed.mp4"})
            return 1

        mock_ydl.download.side_effect = partial_download
        mock_ydl_class.return_value = mock_ydl

        result = download_content(
            url="https://youtube.com/watch?v=test",
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        assert result is False
        captured = capsys.readouterr()
        assert "Partial download: 1 file(s) completed" in captured.err

    @patch("vmget.downloader.YoutubeDL")
    @patch(
        "vmget.downloader.get_media_info",
        return_value=PlaylistInfo(
            title="Mixed Results",
            playlist_id="playlist-id",
            entry_count=3,
            total_items=3,
        ),
    )
    def test_partial_playlist_failure_reports_completed_entries(
        self, mock_media_info, mock_ydl_class, tmp_path, capsys
    ):
        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)

        def partial_playlist_download(_urls):
            hook = mock_ydl_class.call_args.args[0]["progress_hooks"][0]
            hook({"status": "finished", "filename": "entry-1.mp4"})
            hook({"status": "error", "filename": "entry-2.mp4"})
            return 1

        mock_ydl.download.side_effect = partial_playlist_download
        mock_ydl_class.return_value = mock_ydl

        result = download_content(
            url="https://youtube.com/playlist?list=test",
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        captured = capsys.readouterr()
        assert result is False
        assert "Partial download: 1 file(s) completed" in captured.err
        assert "Download ended with exit code 1" in captured.err

    @patch("vmget.downloader.YoutubeDL")
    @patch("vmget.downloader.get_media_info", return_value=VideoInfo("Test Video"))
    def test_interrupted_download_reports_completed_files(
        self, mock_media_info, mock_ydl_class, tmp_path, capsys
    ):
        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)

        def interrupt_after_one_file(_urls):
            hook = mock_ydl_class.call_args.args[0]["progress_hooks"][0]
            hook({"status": "finished", "filename": "complete.mp4"})
            raise KeyboardInterrupt

        mock_ydl.download.side_effect = interrupt_after_one_file
        mock_ydl_class.return_value = mock_ydl

        result = download_content(
            url="https://youtube.com/watch?v=test",
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        captured = capsys.readouterr()
        assert result is False
        assert "Partial download: 1 file(s) completed" in captured.err
        assert "Download cancelled by user" in captured.err

    def test_default_quality_for_mp4(self, tmp_path, capsys):
        with patch("vmget.downloader.YoutubeDL") as mock_ydl_class:
            with patch(
                "vmget.downloader.get_media_info",
                return_value=VideoInfo(
                    "Test Video", duration=120, uploader="Test Channel"
                ),
            ):
                    mock_ydl = MagicMock()
                    mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
                    mock_ydl.__exit__ = MagicMock(return_value=False)
                    mock_ydl_class.return_value = mock_ydl

                    download_content(
                        url="https://youtube.com/watch?v=test",
                        file_format="mp4",
                        quality=None,  # No quality specified
                        output_dir=str(tmp_path),
                    )

                    captured = capsys.readouterr()
                    assert "defaulting to 720p" in captured.out

    @patch("vmget.downloader.YoutubeDL")
    @patch("vmget.downloader.get_media_info")
    def test_no_playlist_option(
        self, mock_media_info, mock_ydl_class, tmp_path
    ):
        mock_media_info.return_value = VideoInfo(
            "Test Video", duration=120, uploader="Test Channel"
        )

        mock_ydl = MagicMock()
        mock_ydl.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.__exit__ = MagicMock(return_value=False)
        mock_ydl_class.return_value = mock_ydl

        download_content(
            url="https://youtube.com/watch?v=test&list=playlist",
            file_format="mp4",
            output_dir=str(tmp_path),
            no_playlist=True,
        )

        # Verify noplaylist option was set
        call_args = mock_ydl_class.call_args
        assert call_args[0][0].get("noplaylist") is True


class TestIsAudioFormat:
    """Tests for is_audio_format function."""

    def test_mp3_is_audio(self):
        assert is_audio_format("mp3") is True

    def test_m4a_is_audio(self):
        assert is_audio_format("m4a") is True

    def test_wav_is_audio(self):
        assert is_audio_format("wav") is True

    def test_flac_is_audio(self):
        assert is_audio_format("flac") is True

    def test_aac_is_audio(self):
        assert is_audio_format("aac") is True

    def test_opus_is_audio(self):
        assert is_audio_format("opus") is True

    def test_mp4_is_not_audio(self):
        assert is_audio_format("mp4") is False

    def test_webm_is_not_audio(self):
        assert is_audio_format("webm") is False

    def test_mkv_is_not_audio(self):
        assert is_audio_format("mkv") is False


class TestBuildYdlOptionsFormats:
    """Tests for build_ydl_options with different formats."""

    def test_webm_format(self, tmp_path):
        opts = build_ydl_options("webm", "720p", str(tmp_path), is_playlist=False)
        assert opts["merge_output_format"] == "webm"

    def test_mkv_format(self, tmp_path):
        opts = build_ydl_options("mkv", "720p", str(tmp_path), is_playlist=False)
        assert opts["merge_output_format"] == "mkv"

    def test_m4a_format(self, tmp_path):
        opts = build_ydl_options("m4a", "720p", str(tmp_path), is_playlist=False)
        assert opts["format"] == "bestaudio/best"
        assert opts["postprocessors"][0]["preferredcodec"] == "m4a"

    def test_flac_format(self, tmp_path):
        opts = build_ydl_options("flac", "720p", str(tmp_path), is_playlist=False)
        assert opts["format"] == "bestaudio/best"
        assert opts["postprocessors"][0]["preferredcodec"] == "flac"

    def test_wav_format_no_quality(self, tmp_path):
        opts = build_ydl_options("wav", "720p", str(tmp_path), is_playlist=False)
        assert opts["postprocessors"][0]["preferredcodec"] == "wav"
        # WAV shouldn't have preferredquality
        assert "preferredquality" not in opts["postprocessors"][0]

    def test_progress_hook_disabled(self, tmp_path):
        opts = build_ydl_options("mp4", "720p", str(tmp_path), show_progress=False)
        assert "progress_hooks" not in opts

    def test_progress_hook_enabled(self, tmp_path):
        opts = build_ydl_options("mp4", "720p", str(tmp_path), show_progress=True)
        assert "progress_hooks" in opts
        assert len(opts["progress_hooks"]) == 1

    def test_thumbnail_disabled_by_default(self, tmp_path):
        opts = build_ydl_options("mp4", "720p", str(tmp_path))
        assert "writethumbnail" not in opts

    def test_thumbnail_enabled(self, tmp_path):
        opts = build_ydl_options("mp4", "720p", str(tmp_path), write_thumbnail=True)
        assert opts["writethumbnail"] is True
        assert "postprocessors" in opts
        # Find the thumbnail convertor postprocessor
        thumbnail_pp = None
        for pp in opts["postprocessors"]:
            if pp.get("key") == "FFmpegThumbnailsConvertor":
                thumbnail_pp = pp
                break
        assert thumbnail_pp is not None
        assert thumbnail_pp["format"] == "jpg"

    def test_thumbnail_with_audio_format(self, tmp_path):
        """Test that thumbnail works with audio formats (both postprocessors present)."""
        opts = build_ydl_options("mp3", "720p", str(tmp_path), write_thumbnail=True)
        assert opts["writethumbnail"] is True
        assert "postprocessors" in opts
        # Should have both FFmpegExtractAudio and FFmpegThumbnailsConvertor
        pp_keys = [pp.get("key") for pp in opts["postprocessors"]]
        assert "FFmpegThumbnailsConvertor" in pp_keys
        assert "FFmpegExtractAudio" in pp_keys


class TestProgressHook:
    """Tests for ProgressHook class."""

    def test_hook_creation(self):
        hook = ProgressHook()
        assert hook.current_file is None
        assert hook.last_percent == -1

    def test_hook_finished_status(self, capsys):
        hook = ProgressHook()
        hook(
            {
                "status": "finished",
                "filename": "/path/to/video.mp4",
                "total_bytes": 1024,
            }
        )
        captured = capsys.readouterr()
        assert "Downloaded" in captured.out


class TestDownloadMultiple:
    """Tests for download_multiple function."""

    @patch("vmget.downloader.download_content")
    def test_all_successful(self, mock_download, tmp_path):
        mock_download.return_value = True

        urls = ["https://url1.com", "https://url2.com", "https://url3.com"]
        successful, failed = download_multiple(
            urls=urls,
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        assert successful == 3
        assert failed == 0
        assert mock_download.call_count == 3

    @patch("vmget.downloader.download_content")
    def test_some_failed(self, mock_download, tmp_path, capsys):
        mock_download.side_effect = [True, False, True]

        urls = ["https://url1.com", "https://url2.com", "https://url3.com"]
        successful, failed = download_multiple(
            urls=urls,
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        assert successful == 2
        assert failed == 1
        captured = capsys.readouterr()
        assert "https://url2.com" in captured.err

    @patch("vmget.downloader.download_content")
    def test_all_failed(self, mock_download, tmp_path):
        mock_download.return_value = False

        urls = ["https://url1.com", "https://url2.com"]
        successful, failed = download_multiple(
            urls=urls,
            file_format="mp4",
            output_dir=str(tmp_path),
        )

        assert successful == 0
        assert failed == 2

    @patch("vmget.downloader.download_content")
    def test_passes_options(self, mock_download, tmp_path):
        mock_download.return_value = True

        download_multiple(
            urls=["https://url1.com"],
            quality="1080p",
            file_format="webm",
            output_dir=str(tmp_path),
            playlist_items="1-5",
            no_playlist=True,
            show_progress=False,
            write_thumbnail=True,
            resume_download=False,
            download_archive="archive.txt",
        )

        mock_download.assert_called_once_with(
            url="https://url1.com",
            quality="1080p",
            file_format="webm",
            output_dir=str(tmp_path),
            playlist_items="1-5",
            no_playlist=True,
            show_progress=False,
            write_thumbnail=True,
            resume_download=False,
            download_archive="archive.txt",
        )
