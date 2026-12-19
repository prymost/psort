import datetime
import logging
import os
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.metadata import (
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    _get_image_date,
    _get_video_date,
    get_media_date,
)


def _save_image_with_subifd(path: Path, fmt: str, date_str: str) -> None:
    """Create a real image with DateTimeOriginal inside EXIF sub-IFD 0x8769."""
    img = Image.new("RGB", (16, 16), color="blue")
    exif = img.getexif()
    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[0x9003] = date_str
    img.save(path, format=fmt, exif=exif.tobytes())


def test_extension_constants():
    assert IMAGE_EXTENSIONS == frozenset(
        {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".dng", ".gif"}
    )
    assert VIDEO_EXTENSIONS == frozenset({".mp4", ".mov", ".avi", ".mkv"})


def test_real_jpeg_subifd_datetime_original(tmp_path: Path):
    """Real JPEG with DateTimeOriginal inside EXIF sub-IFD 0x8769."""
    path = tmp_path / "photo.jpg"
    _save_image_with_subifd(path, "JPEG", "2024:09:02 12:23:39")

    assert get_media_date(path) == datetime.datetime(2024, 9, 2, 12, 23, 39)


def test_real_heic_subifd_datetime_original(tmp_path: Path):
    """Real HEIC image created via pillow_heif/Pillow with EXIF sub-IFD 0x8769."""
    path = tmp_path / "photo.heic"
    _save_image_with_subifd(path, "HEIF", "2025:01:15 08:45:12")

    assert get_media_date(path) == datetime.datetime(2025, 1, 15, 8, 45, 12)


def test_real_webp_subifd_datetime_original(tmp_path: Path):
    """Real WEBP image with EXIF sub-IFD 0x8769."""
    path = tmp_path / "photo.webp"
    _save_image_with_subifd(path, "WEBP", "2024:06:20 17:05:30")

    assert get_media_date(path) == datetime.datetime(2024, 6, 20, 17, 5, 30)


def test_real_gif_recognized_and_fallback(tmp_path: Path, caplog):
    """Real GIF image is opened by Pillow and falls back to mtime without warnings."""
    path = tmp_path / "anim.gif"
    img = Image.new("RGB", (8, 8), color="green")
    img.save(path, format="GIF")

    with caplog.at_level(logging.WARNING):
        result = get_media_date(path)

    expected_mtime = datetime.datetime.fromtimestamp(path.stat().st_mtime)
    assert result == expected_mtime
    assert not caplog.records


@pytest.mark.parametrize("ext", [".heic", ".heif", ".dng", ".webp"])
def test_extension_dispatch_when_mimetype_is_none(ext: str):
    """Image extensions are recognized even when mimetypes.guess_type returns None."""
    path = Path(f"sample{ext}")
    expected = datetime.datetime(2024, 4, 1, 9, 0, 0)
    with (
        patch("mimetypes.guess_type", return_value=(None, None)),
        patch("src.metadata._get_image_date", return_value=expected) as mock_img,
    ):
        assert get_media_date(path) == expected
        mock_img.assert_called_once_with(path)


def test_video_extension_dispatch_when_mimetype_is_none():
    """Video extension .mkv is recognized when mimetypes.guess_type returns None."""
    path = Path("clip.mkv")
    expected = datetime.datetime(2024, 4, 2, 11, 30, 0)
    with (
        patch("mimetypes.guess_type", return_value=(None, None)),
        patch("src.metadata._get_video_date", return_value=expected) as mock_vid,
    ):
        assert get_media_date(path) == expected
        mock_vid.assert_called_once_with(path)


def test_subifd_priority_over_toplevel_0x9003():
    """Sub-IFD 0x8769 -> 0x9003 takes priority over top-level 0x9003."""
    mock_exif = MagicMock()
    mock_exif.get_ifd.return_value = {0x9003: "2024:09:02 12:23:39"}
    mock_exif.get.return_value = "2020:01:01 00:00:00"
    mock_img = MagicMock()
    mock_img.getexif.return_value = mock_exif

    with patch("src.metadata.Image.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_img
        result = _get_image_date(Path("test.jpg"))

    assert result == datetime.datetime(2024, 9, 2, 12, 23, 39)
    mock_exif.get_ifd.assert_called_once_with(0x8769)


def test_toplevel_0x9003_priority_over_subifd_0x9004():
    """Top-level 0x9003 takes priority over sub-IFD 0x9004."""
    mock_exif = MagicMock()
    mock_exif.get_ifd.return_value = {0x9004: "2023:12:31 23:59:59"}
    mock_exif.get.return_value = "2024:09:02 12:23:39"
    mock_img = MagicMock()
    mock_img.getexif.return_value = mock_exif

    with patch("src.metadata.Image.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_img
        result = _get_image_date(Path("test.jpg"))

    assert result == datetime.datetime(2024, 9, 2, 12, 23, 39)


def test_empty_subifd_falls_back_to_toplevel_0x9003():
    """Empty sub-IFD 0x8769 falls back to top-level 0x9003."""
    mock_exif = MagicMock()
    mock_exif.get_ifd.return_value = {}
    mock_exif.get.return_value = "2024:07:10 14:15:16"
    mock_img = MagicMock()
    mock_img.getexif.return_value = mock_exif

    with patch("src.metadata.Image.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_img
        result = _get_image_date(Path("test.jpg"))

    assert result == datetime.datetime(2024, 7, 10, 14, 15, 16)


def test_get_image_date_plain_dict_toplevel_fallback():
    """Top-level 0x9003 works with plain dict mocks without get_ifd."""
    with patch("src.metadata.Image.open") as mock_open:
        mock_img = MagicMock()
        mock_img.getexif.return_value = {0x9003: "2024:09:02 12:23:39"}
        mock_open.return_value.__enter__.return_value = mock_img
        with patch("mimetypes.guess_type", return_value=("image/jpeg", None)):
            result = get_media_date(Path("test.jpg"))

    assert result == datetime.datetime(2024, 9, 2, 12, 23, 39)


def test_subifd_0x9004_datetime_digitized_fallback():
    """Falls back to sub-IFD 0x9004 (DateTimeDigitized) when 0x9003 is absent."""
    mock_exif = MagicMock()
    mock_exif.get_ifd.return_value = {0x9004: "2023:12:31 23:59:59"}
    mock_exif.get.return_value = None
    mock_img = MagicMock()
    mock_img.getexif.return_value = mock_exif

    with patch("src.metadata.Image.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_img
        result = _get_image_date(Path("test.jpg"))

    assert result == datetime.datetime(2023, 12, 31, 23, 59, 59)


def test_trailing_nul_and_space_before_nul_stripped():
    """Trailing NUL bytes and whitespace (before and after NUL) are stripped."""
    for raw in (
        "  2024:05:04 15:30:00\x00\x00",
        "2024:05:04 15:30:00 \x00",
        "2024:05:04 15:30:00\x00 ",
    ):
        mock_exif = MagicMock()
        mock_exif.get_ifd.return_value = {0x9003: raw}
        mock_img = MagicMock()
        mock_img.getexif.return_value = mock_exif

        with patch("src.metadata.Image.open") as mock_open:
            mock_open.return_value.__enter__.return_value = mock_img
            result = _get_image_date(Path("test.jpg"))

        assert result == datetime.datetime(2024, 5, 4, 15, 30, 0)


def test_zeroed_or_blank_subifd_falls_through_to_next_candidate():
    """Zeroed or blank sub-IFD 0x9003 falls through to top-level 0x9003 / 0x9004."""
    for bad in ("0000:00:00 00:00:00", "   \x00"):
        mock_exif = MagicMock()
        mock_exif.get_ifd.return_value = {0x9003: bad, 0x9004: "2023:11:12 10:20:30"}
        mock_exif.get.return_value = "2024:08:09 01:02:03"
        mock_img = MagicMock()
        mock_img.getexif.return_value = mock_exif

        with patch("src.metadata.Image.open") as mock_open:
            mock_open.return_value.__enter__.return_value = mock_img
            result = _get_image_date(Path("test.jpg"))

        assert result == datetime.datetime(2024, 8, 9, 1, 2, 3)

    # Zeroed sub-IFD 0x9003 and missing top-level 0x9003 -> falls through to 0x9004
    mock_exif = MagicMock()
    mock_exif.get_ifd.return_value = {
        0x9003: "0000:00:00 00:00:00",
        0x9004: "2023:11:12 10:20:30",
    }
    mock_exif.get.return_value = None
    mock_img = MagicMock()
    mock_img.getexif.return_value = mock_exif

    with patch("src.metadata.Image.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_img
        assert _get_image_date(Path("test.jpg")) == datetime.datetime(
            2023, 11, 12, 10, 20, 30
        )


def test_bytes_exif_value_parsed_and_int_falls_back_to_mtime():
    """bytes EXIF values decode as ASCII; truthy int EXIF values fall back to mtime."""
    mock_exif = MagicMock()
    mock_exif.get_ifd.return_value = {0x9003: b"2024:05:04 15:30:00\x00"}
    mock_img = MagicMock()
    mock_img.getexif.return_value = mock_exif

    with patch("src.metadata.Image.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_img
        assert _get_image_date(Path("bytes.jpg")) == datetime.datetime(
            2024, 5, 4, 15, 30, 0
        )

    with (
        patch("src.metadata.Image.open") as mock_open,
        patch("src.metadata.Path.stat") as mock_stat,
        patch("mimetypes.guess_type", return_value=("image/jpeg", None)),
    ):
        mock_img.getexif.return_value = {0x9003: 12345}
        mock_open.return_value.__enter__.return_value = mock_img
        mock_stat.return_value.st_mtime = 1700000000.0
        assert get_media_date(Path("int.jpg")) == datetime.datetime.fromtimestamp(
            1700000000.0
        )


def test_invalid_exif_date_falls_back_to_mtime():
    """Malformed EXIF date string falls back to st_mtime."""
    with (
        patch("src.metadata.Image.open") as mock_open,
        patch("src.metadata.Path.stat") as mock_stat,
        patch("mimetypes.guess_type", return_value=("image/jpeg", None)),
    ):
        mock_img = MagicMock()
        mock_img.getexif.return_value = {0x9003: "0000:00:00 00:00:00"}
        mock_open.return_value.__enter__.return_value = mock_img
        mock_stat.return_value.st_mtime = 1700000000.0

        result = get_media_date(Path("bad_exif.jpg"))

    assert result == datetime.datetime.fromtimestamp(1700000000.0)


def test_missing_exif_string_returns_none():
    """EXIF dict without date tags returns None."""
    mock_exif = MagicMock()
    mock_exif.get_ifd.return_value = {}
    mock_exif.get.return_value = None
    mock_img = MagicMock()
    mock_img.getexif.return_value = mock_exif

    with patch("src.metadata.Image.open") as mock_open:
        mock_open.return_value.__enter__.return_value = mock_img
        assert _get_image_date(Path("empty_exif.jpg")) is None


def test_get_image_date_exception_returns_none():
    """Exceptions raised when opening an image return None."""
    with patch("src.metadata.Image.open", side_effect=OSError("corrupt")):
        assert _get_image_date(Path("corrupt.jpg")) is None


def test_get_video_date_success():
    """Verify video metadata extraction."""
    fixed_date = datetime.datetime(2024, 1, 1, 10, 0, 0)

    with (
        patch("src.metadata.createParser") as mock_parser,
        patch("src.metadata.extractMetadata") as mock_extract,
        patch("mimetypes.guess_type", return_value=("video/mp4", None)),
    ):
        mock_meta = MagicMock()
        mock_meta.get.return_value = fixed_date
        mock_extract.return_value = mock_meta
        mock_parser.return_value = MagicMock()

        result = get_media_date(Path("test.mp4"))
        assert result == fixed_date


def test_get_video_date_normalizes_aware_datetime(monkeypatch):
    """Timezone-aware video metadata date converts to naive local time (EST)."""
    old_tz = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        aware = datetime.datetime(2027, 1, 1, 1, 30, 0, tzinfo=datetime.timezone.utc)
        with (
            patch("src.metadata._get_video_date", return_value=aware),
            patch("mimetypes.guess_type", return_value=("video/mp4", None)),
        ):
            result = get_media_date(Path("aware.mp4"))

        assert result == datetime.datetime(2026, 12, 31, 20, 30, 0)
        assert result.tzinfo is None
    finally:
        if old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old_tz
        time.tzset()


def test_get_video_date_edge_cases():
    """Missing parser, missing metadata, and exceptions all return None."""
    with patch("src.metadata.createParser", return_value=None):
        assert _get_video_date(Path("bad.mp4")) is None

    with (
        patch("src.metadata.createParser", return_value=MagicMock()),
        patch("src.metadata.extractMetadata", return_value=None),
    ):
        assert _get_video_date(Path("nometa.mp4")) is None

    with patch("src.metadata.createParser", side_effect=RuntimeError("boom")):
        assert _get_video_date(Path("boom.mp4")) is None


def test_fallback_to_mtime():
    """Verify fallback to file system date when metadata is missing."""
    with (
        patch("src.metadata.Image.open") as mock_open,
        patch("src.metadata.Path.stat") as mock_stat,
        patch("mimetypes.guess_type", return_value=("image/jpeg", None)),
    ):
        mock_img = MagicMock()
        mock_img.getexif.return_value = None
        mock_open.return_value.__enter__.return_value = mock_img
        mock_stat.return_value.st_mtime = 1700000000.0

        result = get_media_date(Path("no_exif.jpg"))

    assert result == datetime.datetime.fromtimestamp(1700000000.0)


def test_unknown_file_type_falls_back_to_mtime():
    """Unknown extension and MIME type falls back to st_mtime."""
    with (
        patch("mimetypes.guess_type", return_value=(None, None)),
        patch("src.metadata.Path.stat") as mock_stat,
    ):
        mock_stat.return_value.st_mtime = 1700000000.0
        result = get_media_date(Path("notes.xyz"))

    assert result == datetime.datetime.fromtimestamp(1700000000.0)
