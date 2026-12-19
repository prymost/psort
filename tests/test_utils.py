import datetime
import hashlib
import logging
import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from src.utils import (
    IGNORED_DIR_NAMES,
    IGNORED_FILE_NAMES,
    calculate_sha256,
    generate_target_filename,
    is_ignored_dir,
    is_ignored_file,
    normalize_datetime,
    setup_logging,
)


@pytest.fixture(autouse=True)
def reset_logging():
    """
    Reset logging configuration before and after each test.
    """
    root = logging.getLogger()
    for handler in root.handlers[:]:
        root.removeHandler(handler)
        handler.close()
    yield
    # Cleanup
    for handler in root.handlers[:]:
        root.removeHandler(handler)
        handler.close()


def test_setup_logging_defaults():
    """
    Test setup_logging with default arguments.
    """
    fixed_date = datetime.datetime(2023, 10, 27, 10, 30, 0)

    with (
        patch("src.utils.datetime") as mock_datetime,
        patch("src.utils.Path.mkdir") as mock_mkdir,
        patch("logging.FileHandler") as mock_file_handler,
    ):
        mock_datetime.datetime.now.return_value = fixed_date
        mock_instance = mock_file_handler.return_value
        mock_instance.level = logging.NOTSET

        # Execute
        log_file = setup_logging()

        # Assertions
        mock_mkdir.assert_called_once_with(parents=True, exist_ok=True)

        expected_name = "psort_10-27-2023_103000.log"
        assert log_file.name == expected_name
        assert str(log_file.parent) == "/tmp/logs"

        root_logger = logging.getLogger()
        assert len(root_logger.handlers) == 2
        assert any(h == mock_instance for h in root_logger.handlers)


def test_setup_logging_custom_paths(tmp_path):
    """
    Test setup_logging with custom string arguments using a temporary directory.
    """
    custom_dir = tmp_path / "custom_logs"
    custom_prefix = "test_run"
    fixed_date = datetime.datetime(2025, 1, 1, 12, 0, 0)

    with patch("src.utils.datetime") as mock_datetime:
        mock_datetime.datetime.now.return_value = fixed_date

        # Execute
        log_file = setup_logging(
            log_dir_name=str(custom_dir), log_file_name_prefix=custom_prefix
        )

        # Assertions
        assert custom_dir.exists()
        assert log_file.exists()

        # Check content
        content = log_file.read_text()
        assert "Logging initialized" in content


def test_setup_logging_accepts_path(tmp_path):
    """Test setup_logging accepts a pathlib.Path directly."""
    custom_dir = tmp_path / "path_logs"
    log_file = setup_logging(log_dir_name=Path(custom_dir))

    assert custom_dir.exists()
    assert log_file.parent == custom_dir
    assert log_file.exists()


def test_logging_formatter_config(tmp_path):
    """
    Verify that the formatter is correctly configured on the handlers.
    """
    log_dir = tmp_path / "logs"

    # Execute
    setup_logging(log_dir_name=str(log_dir))

    # Get the handlers attached to the root logger
    root_logger = logging.getLogger()
    handlers = root_logger.handlers

    # Verify we have handlers
    assert len(handlers) > 0

    # Check the formatter on the first handler (FileHandler or StreamHandler)
    formatter = handlers[0].formatter
    assert formatter is not None
    assert formatter._fmt is not None
    assert "%(asctime)s" in formatter._fmt
    assert "%(levelname)s" in formatter._fmt
    assert "%(message)s" in formatter._fmt


def test_calculate_sha256(tmp_path):
    """Test SHA256 calculation with small and multi-chunk (> 4096 bytes) files."""
    for content in (b"hello world", b"abcdefgh" * 1024):
        assert len(content) == 11 or len(content) > 4096
        test_file = tmp_path / "test_hash.bin"
        test_file.write_bytes(content)

        expected_hash = hashlib.sha256(content).hexdigest()
        assert calculate_sha256(test_file) == expected_hash


def test_generate_target_filename(tmp_path):
    """Test filename generation logic."""
    test_file = tmp_path / "original.JPG"
    test_file.touch()

    date_taken = datetime.datetime(2024, 9, 2, 12, 30, 0)

    with patch("src.utils.Path.stat") as mock_stat:
        mock_stat.return_value.st_size = 123456789

        filename = generate_target_filename(test_file, date_taken)

        assert filename == "02Sep2024_123056789.jpg"


def test_generate_target_filename_with_explicit_size(tmp_path):
    """Passing file_size skips calling Path.stat."""
    test_file = tmp_path / "original.JPG"
    date_taken = datetime.datetime(2024, 9, 2, 12, 30, 0)

    with patch("src.utils.Path.stat") as mock_stat:
        filename = generate_target_filename(test_file, date_taken, file_size=123456789)

    assert filename == "02Sep2024_123056789.jpg"
    mock_stat.assert_not_called()


def test_generate_target_filename_small_size(tmp_path):
    """Test filename generation with small file size."""
    test_file = tmp_path / "tiny.PNG"
    test_file.touch()

    date_taken = datetime.datetime(2024, 1, 1, 9, 5, 0)

    with patch("src.utils.Path.stat") as mock_stat:
        mock_stat.return_value.st_size = 42

        filename = generate_target_filename(test_file, date_taken)

        assert filename == "01Jan2024_090542.png"


def test_normalize_datetime_naive():
    """Naive datetime is returned unchanged."""
    dt = datetime.datetime(2025, 3, 15, 10, 20, 30)
    result = normalize_datetime(dt)
    assert result == dt
    assert result.tzinfo is None


def test_normalize_datetime_aware(monkeypatch):
    """Timezone-aware datetime converts to naive local time (America/New_York EST)."""
    old_tz = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        aware = datetime.datetime(2027, 1, 1, 1, 30, 0, tzinfo=datetime.timezone.utc)
        result = normalize_datetime(aware)
        assert result == datetime.datetime(2026, 12, 31, 20, 30, 0)
        assert result.tzinfo is None
    finally:
        if old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old_tz
        time.tzset()


@pytest.mark.parametrize(
    "name,expected",
    [
        ("@eaDir", True),
        ("@eadir", True),
        ("#recycle", True),
        ("#RECYCLE", True),
        (".stfolder", True),
        (".STFOLDER", True),
        (".stversions", True),
        (".hidden", True),
        ("2025", False),
        ("Vacation", False),
        ("photos_eaDir", False),
    ],
)
def test_is_ignored_dir(name: str, expected: bool):
    assert is_ignored_dir(name) is expected


def test_ignored_dir_names_constant():
    assert IGNORED_DIR_NAMES == frozenset(
        {"@eadir", "#recycle", ".stfolder", ".stversions"}
    )


@pytest.mark.parametrize(
    "name,expected",
    [
        (".DS_Store", True),
        (".ds_store", True),
        ("Thumbs.db", True),
        ("THUMBS.DB", True),
        ("desktop.ini", True),
        ("Desktop.INI", True),
        (".stfolder", True),
        (".stignore", True),
        (".syncthing.IMG_0001.jpg.tmp", True),
        ("~syncthing~IMG_0001.jpg.tmp", True),
        ("~SYNCTHING~photo.heic.tmp", True),
        ("._IMG_0001.jpg", True),
        (".hidden.jpg", True),
        ("IMG_0001.jpg", False),
        ("syncthing_photo.jpg", False),
        ("desktop_photo.png", False),
    ],
)
def test_is_ignored_file(name: str, expected: bool):
    assert is_ignored_file(name) is expected


def test_ignored_file_names_constant():
    assert IGNORED_FILE_NAMES == frozenset(
        {".ds_store", "thumbs.db", "desktop.ini", ".stfolder", ".stignore"}
    )
