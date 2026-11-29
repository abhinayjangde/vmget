"""Tests for local download history."""

from vmget.history import is_downloaded, list_downloads, record_download


def test_download_history_records_and_detects_duplicate_url(tmp_path, monkeypatch):
    history_path = tmp_path / "vmget" / "history.sqlite3"
    monkeypatch.setattr("vmget.history.get_history_path", lambda: history_path)
    url = "https://example.com/watch?v=abc&token=secret"

    assert is_downloaded(url) is False
    record_download(url, "abc", "A title", str(tmp_path), extractor_key="Example")

    assert is_downloaded(url) is True
    entry = list_downloads()[0]
    assert entry["media_id"] == "abc"
    assert entry["title"] == "A title"
    assert "secret" not in entry["url"]
    assert (
        is_downloaded(
            "https://short.example/alternate",
            media_id="abc",
            extractor_key="Example",
        )
        is True
    )
