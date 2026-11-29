"""Tests for vmget utility functions."""

from pathlib import PurePosixPath, PureWindowsPath
import pytest
from unittest.mock import patch, MagicMock

from vmget.utils import (
    _SafeRedirectHandler,
    sanitize_filename,
    validate_url,
    redact_url,
    redact_sensitive_text,
    is_path_within_directory,
    parse_playlist_items,
    ensure_directory,
    check_ffmpeg,
    format_size,
    is_playlist_url,
    format_time,
    read_urls_from_file,
    expand_url,
)
from vmget.logging_utils import configure_logging


class TestSanitizeFilename:
    """Tests for sanitize_filename function."""

    def test_removes_special_characters(self):
        assert sanitize_filename("Hello@World!") == "HelloWorld"

    def test_keeps_alphanumeric(self):
        assert sanitize_filename("Hello123World") == "Hello123World"

    def test_keeps_allowed_characters(self):
        assert sanitize_filename("Hello-World_Test") == "Hello-World_Test"

    def test_keeps_spaces(self):
        assert sanitize_filename("Hello World") == "Hello World"

    def test_strips_whitespace(self):
        assert sanitize_filename("  Hello World  ") == "Hello World"

    def test_empty_string(self):
        assert sanitize_filename("") == "download"

    def test_only_special_characters(self):
        assert sanitize_filename("@#$%^&*()") == "_"

    def test_unicode_characters(self):
        # Unicode alphanumeric characters are allowed by isalnum()
        result = sanitize_filename("Видео-Test")
        assert result == "Видео-Test"

    def test_replaces_path_separators(self):
        assert sanitize_filename("../a/b") == "_a_b"

    def test_removes_trailing_dots_and_spaces(self):
        assert sanitize_filename("name. ") == "name"

    def test_avoids_windows_reserved_names(self):
        assert sanitize_filename("CON.txt") == "_CON.txt"

    @pytest.mark.parametrize(
        "filename",
        [
            "folder/name",
            r"folder\name",
            'name<>:"/\\|?*',
            "name. ",
            "COM1.log",
        ],
    )
    def test_sanitized_names_are_safe_for_windows_and_posix(self, filename):
        sanitized = sanitize_filename(filename)

        assert PureWindowsPath(sanitized).name == sanitized
        assert PurePosixPath(sanitized).name == sanitized
        assert not any(character in sanitized for character in '<>:"/\\|?*')
        assert not sanitized.endswith((".", " "))

    def test_filename_length_is_bounded(self):
        assert len(sanitize_filename("a" * 300)) <= 180


class TestValidateUrl:
    def test_accepts_http_and_https_urls(self):
        assert validate_url("https://example.com/video") is None
        assert validate_url("http://example.com/video") is None

    @pytest.mark.parametrize(
        "url",
        ["", "example.com/video", "file:///video.mp4", "https:///missing-host"],
    )
    def test_rejects_malformed_or_non_web_urls(self, url):
        assert validate_url(url) is not None

    def test_rejects_invalid_port(self):
        assert validate_url("https://example.com:invalid/video") is not None

    def test_rejects_control_characters(self):
        assert validate_url("https://example.com/video\nAuthorization: secret") is not None


class TestSensitiveDataRedaction:
    def test_redacts_credentials_and_authentication_query_parameters(self):
        url = (
            "https://alice:password@example.com/watch?v=abc"
            "&access_token=secret&list=public"
        )

        result = redact_url(url)

        assert result == (
            "https://example.com/watch?v=abc"
            "&access_token=%5BREDACTED%5D&list=public"
        )
        assert "alice" not in result
        assert "password" not in result
        assert "secret" not in result

    def test_redacts_authentication_headers_and_urls(self):
        text = (
            "Authorization: Bearer secret\n"
            "Request https://example.com/video?token=private"
        )

        result = redact_sensitive_text(text)

        assert "Bearer secret" not in result
        assert "token=private" not in result
        assert "[REDACTED]" in result


class TestSafeOutputPath:
    def test_accepts_paths_beneath_output_directory(self, tmp_path):
        candidate = tmp_path / "nested" / "video.mp4"

        assert is_path_within_directory(str(tmp_path), str(candidate))

    def test_rejects_path_traversal_outside_output_directory(self, tmp_path):
        candidate = tmp_path.parent / "outside.mp4"

        assert not is_path_within_directory(str(tmp_path), str(candidate))


class TestParsePlaylistItems:
    def test_parses_indices_and_ranges(self):
        assert parse_playlist_items("1-3,5,7-10") == [(1, 3), (5, 5), (7, 10)]

    @pytest.mark.parametrize("items", ["0", "3-1", "1,,2", "1-", "-2", "1-2,"])
    def test_rejects_invalid_ranges(self, items):
        with pytest.raises(ValueError):
            parse_playlist_items(items)


class TestEnsureDirectory:
    """Tests for ensure_directory function."""

    def test_existing_directory(self, tmp_path):
        assert ensure_directory(str(tmp_path)) is True

    def test_existing_file(self, tmp_path, capsys):
        output_file = tmp_path / "output.txt"
        output_file.write_text("existing file")

        assert ensure_directory(str(output_file)) is False
        assert "not a directory" in capsys.readouterr().err

    def test_create_new_directory(self, tmp_path):
        new_dir = tmp_path / "new_folder"
        assert ensure_directory(str(new_dir)) is True
        assert new_dir.exists()

    def test_create_nested_directory(self, tmp_path):
        nested_dir = tmp_path / "level1" / "level2" / "level3"
        assert ensure_directory(str(nested_dir)) is True
        assert nested_dir.exists()

    def test_empty_path(self):
        assert ensure_directory("") is True

    def test_none_path(self):
        assert ensure_directory(None) is True

    @patch("os.makedirs")
    def test_permission_error(self, mock_makedirs, tmp_path):
        mock_makedirs.side_effect = OSError("Permission denied")
        new_dir = tmp_path / "forbidden"
        # First check should pass (path doesn't exist), then makedirs fails
        with patch("os.path.exists", return_value=False):
            assert ensure_directory(str(new_dir)) is False


class TestCheckFfmpeg:
    """Tests for check_ffmpeg function."""

    @patch("shutil.which")
    def test_ffmpeg_available(self, mock_which):
        mock_which.return_value = "/usr/bin/ffmpeg"
        assert check_ffmpeg() is True
        mock_which.assert_called_once_with("ffmpeg")

    @patch("shutil.which")
    def test_ffmpeg_not_available(self, mock_which):
        mock_which.return_value = None
        assert check_ffmpeg() is False


class TestFormatSize:
    """Tests for format_size function."""

    def test_bytes(self):
        assert format_size(500) == "500.0 B"

    def test_kilobytes(self):
        assert format_size(1024) == "1.0 KB"

    def test_megabytes(self):
        assert format_size(1024 * 1024) == "1.0 MB"

    def test_gigabytes(self):
        assert format_size(1024 * 1024 * 1024) == "1.0 GB"

    def test_terabytes(self):
        assert format_size(1024**4) == "1.0 TB"

    def test_zero(self):
        assert format_size(0) == "0.0 B"

    def test_fractional_megabytes(self):
        assert format_size(int(1.5 * 1024 * 1024)) == "1.5 MB"


class TestIsPlaylistUrl:
    """Tests for is_playlist_url function."""

    def test_youtube_playlist_url(self):
        url = "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf"
        assert is_playlist_url(url) is True

    def test_youtube_video_with_playlist(self):
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf"
        assert is_playlist_url(url) is True

    def test_youtube_single_video(self):
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert is_playlist_url(url) is False

    def test_youtube_short_url(self):
        url = "https://youtu.be/dQw4w9WgXcQ"
        assert is_playlist_url(url) is False

    def test_soundcloud_set(self):
        url = "https://soundcloud.com/artist/sets/album-name"
        assert is_playlist_url(url) is True

    def test_bandcamp_album(self):
        url = "https://artist.bandcamp.com/album/album-name"
        assert is_playlist_url(url) is True

    def test_empty_url(self):
        assert is_playlist_url("") is False


class TestFormatTime:
    """Tests for format_time function."""

    def test_seconds_only(self):
        assert format_time(45) == "00:45"

    def test_minutes_and_seconds(self):
        assert format_time(125) == "02:05"

    def test_hours_minutes_seconds(self):
        assert format_time(3661) == "1:01:01"

    def test_zero(self):
        assert format_time(0) == "00:00"

    def test_none(self):
        assert format_time(None) == "--:--"

    def test_negative(self):
        assert format_time(-10) == "--:--"

    def test_float_seconds(self):
        assert format_time(65.7) == "01:05"

    def test_large_value(self):
        assert format_time(7200) == "2:00:00"


class TestReadUrlsFromFile:
    """Tests for read_urls_from_file function."""

    def test_read_valid_file(self, tmp_path):
        # Create a test file with URLs
        url_file = tmp_path / "urls.txt"
        url_file.write_text(
            "https://youtube.com/watch?v=1\nhttps://youtube.com/watch?v=2\n"
        )

        urls = read_urls_from_file(str(url_file))
        assert len(urls) == 2
        assert urls[0] == "https://youtube.com/watch?v=1"
        assert urls[1] == "https://youtube.com/watch?v=2"

    def test_skip_empty_lines(self, tmp_path):
        url_file = tmp_path / "urls.txt"
        url_file.write_text("https://url1.com\n\n\nhttps://url2.com\n")

        urls = read_urls_from_file(str(url_file))
        assert len(urls) == 2

    def test_skip_comments(self, tmp_path):
        url_file = tmp_path / "urls.txt"
        url_file.write_text(
            "# This is a comment\nhttps://url1.com\n# Another comment\nhttps://url2.com\n"
        )

        urls = read_urls_from_file(str(url_file))
        assert len(urls) == 2
        assert urls[0] == "https://url1.com"

    def test_file_not_found(self, tmp_path, capsys):
        urls = read_urls_from_file(str(tmp_path / "nonexistent.txt"))
        assert urls == []
        captured = capsys.readouterr()
        # Error is now printed to stderr with colored output
        assert "File not found" in captured.err

    def test_strips_whitespace(self, tmp_path):
        url_file = tmp_path / "urls.txt"
        url_file.write_text("  https://url1.com  \n  https://url2.com\t\n")

        urls = read_urls_from_file(str(url_file))
        assert urls[0] == "https://url1.com"
        assert urls[1] == "https://url2.com"


class TestExpandUrl:
    """Tests for expand_url function."""

    @patch("urllib.request.build_opener")
    def test_expands_amzn_in_url(self, mock_build_opener):
        mock_response = MagicMock()
        mock_response.geturl.return_value = "https://www.amazon.in/dp/B0CTS2TTVM"
        mock_opener = mock_build_opener.return_value
        mock_opener.open.return_value.__enter__.return_value = mock_response

        result = expand_url("https://amzn.in/d/02wl4mYI")

        assert result == "https://www.amazon.in/dp/B0CTS2TTVM"
        mock_opener.open.assert_called_once()
        assert mock_opener.open.call_args.kwargs["timeout"] == 10

    @patch("urllib.request.build_opener")
    def test_expands_amzn_com_url(self, mock_build_opener):
        mock_response = MagicMock()
        mock_response.geturl.return_value = "https://www.amazon.com/dp/B08N5WRWNW"
        mock_build_opener.return_value.open.return_value.__enter__.return_value = (
            mock_response
        )

        result = expand_url("https://amzn.to/abc123")
        assert result == "https://www.amazon.com/dp/B08N5WRWNW"

    def test_returns_original_for_non_shortener(self):
        result = expand_url("https://youtube.com/watch?v=abc123")
        assert result == "https://youtube.com/watch?v=abc123"

    @patch("urllib.request.build_opener")
    def test_returns_original_and_logs_on_network_error(
        self, mock_build_opener, capsys
    ):
        configure_logging(verbose=True)
        mock_build_opener.return_value.open.side_effect = OSError("Network error")

        result = expand_url("https://amzn.in/d/02wl4mYI")
        assert result == "https://amzn.in/d/02wl4mYI"
        assert "short_url_expansion_failed" in capsys.readouterr().err

    @patch("urllib.request.build_opener")
    def test_handles_no_redirect(self, mock_build_opener):
        mock_response = MagicMock()
        mock_response.geturl.return_value = "https://amzn.in/d/02wl4mYI"
        mock_build_opener.return_value.open.return_value.__enter__.return_value = (
            mock_response
        )

        result = expand_url("https://amzn.in/d/02wl4mYI")
        assert result == "https://amzn.in/d/02wl4mYI"


class TestSafeRedirectHandler:
    @pytest.mark.parametrize(
        "source,target",
        [
            ("https://short.example/path", "http://example.com/video"),
            ("https://short.example/path", "file:///etc/passwd"),
            ("https://short.example/path", "https://127.0.0.1/admin"),
            ("https://short.example/path", "https://localhost/admin"),
        ],
    )
    def test_rejects_unsafe_redirect_targets(self, source, target):
        from email.message import Message
        from urllib.request import Request

        handler = _SafeRedirectHandler()

        result = handler.redirect_request(
            Request(source), None, 302, "Found", Message(), target
        )

        assert result is None

    def test_limits_redirect_count(self):
        from email.message import Message
        from urllib.request import Request

        handler = _SafeRedirectHandler(max_redirects=1)
        headers = Message()

        first = handler.redirect_request(
            Request("https://short.example/"), None, 302, "Found", headers,
            "https://one.example/",
        )
        second = handler.redirect_request(
            Request("https://one.example/"), None, 302, "Found", headers,
            "https://two.example/",
        )

        assert first is not None
        assert second is None
