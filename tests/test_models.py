"""Tests for typed VMGET data models."""

from vmget.models import PlaylistInfo, VideoInfo


def test_video_info_maps_optional_yt_dlp_fields():
    info = VideoInfo.from_yt_dlp(
        {
            "title": "Sample",
            "id": "abc123",
            "duration": 12.5,
            "channel": "Channel",
            "view_count": 8,
            "filesize_approx": 1024,
        }
    )

    assert info.title == "Sample"
    assert info.video_id == "abc123"
    assert info.duration == 12.5
    assert info.uploader is None
    assert info.channel == "Channel"
    assert info.view_count == 8
    assert info.filesize == 1024


def test_playlist_info_uses_playlist_count_when_entries_are_flat():
    info = PlaylistInfo.from_yt_dlp(
        {
            "title": "Playlist",
            "id": "playlist123",
            "entries": [{"id": "one"}],
            "playlist_count": 10,
        }
    )

    assert info.title == "Playlist"
    assert info.playlist_id == "playlist123"
    assert info.entry_count == 1
    assert info.total_items == 10
