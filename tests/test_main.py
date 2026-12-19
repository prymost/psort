import datetime
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from src.main import main, parse_args


def test_parse_args():
    """Verify CLI arguments are parsed correctly."""
    test_args = [
        "prog",
        "--source",
        "/src",
        "--destination",
        "/dest",
        "--dry-run",
        "--mode",
        "move",
        "--duplicates-dir",
        "/dups",
        "--before-current-month",
        "--log-dir",
        "/custom/logs",
    ]
    with patch.object(sys, "argv", test_args):
        args = parse_args()
        assert args.source == Path("/src")
        assert args.destination == Path("/dest")
        assert args.dry_run is True
        assert args.mode == "move"
        assert args.duplicates_dir == Path("/dups")
        assert args.before_current_month is True
        assert args.log_dir == Path("/custom/logs")


def test_parse_args_defaults():
    """Verify default values for optional CLI arguments."""
    with patch.object(sys, "argv", ["prog", "-s", "/src", "-d", "/dest"]):
        args = parse_args()
        assert args.mode == "copy"
        assert args.dry_run is False
        assert args.duplicates_dir is None
        assert args.before_current_month is False
        assert args.log_dir == Path("psort_logs")


def create_test_image(path: Path, date_str: str) -> None:
    """Helper to create a valid JPEG with specific EXIF DateTimeOriginal."""
    img = Image.new("RGB", (100, 100), color="red")
    exif = img.getexif()
    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[0x9003] = date_str
    img.save(path, "JPEG", exif=exif.tobytes())


def test_e2e_real_files_copy(tmp_path: Path, capsys):
    """Generates a real image with EXIF sub-IFD data and runs full copy pipeline."""
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir()
    log_dir = tmp_path / "logs"

    src_file = source / "holiday.jpg"
    create_test_image(src_file, "2025:05:04 15:30:00")

    cli_args = [
        "prog",
        "-s",
        str(source),
        "-d",
        str(dest),
        "--mode",
        "copy",
        "--log-dir",
        str(log_dir),
    ]

    with patch("sys.argv", cli_args):
        main()

    captured = capsys.readouterr()
    assert "Processing complete" in captured.out
    assert list(log_dir.glob("psort_*.log"))

    target_dir = dest / "2025" / "05"
    assert target_dir.exists()
    assert len(list(target_dir.glob("04May2025_1530*.jpg"))) == 1
    assert src_file.exists()


def test_e2e_real_files_move(tmp_path: Path, capsys):
    """Verifies that the source file is moved after processing."""
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir()
    log_dir = tmp_path / "logs"

    src_file = source / "move_me.jpg"
    create_test_image(src_file, "2025:05:04 15:30:00")

    cli_args = [
        "prog",
        "-s",
        str(source),
        "-d",
        str(dest),
        "--mode",
        "move",
        "--log-dir",
        str(log_dir),
    ]

    with patch("sys.argv", cli_args):
        main()

    captured = capsys.readouterr()
    assert "Processing complete" in captured.out

    target_dir = dest / "2025" / "05"
    assert len(list(target_dir.glob("04May2025_1530*.jpg"))) == 1
    assert not src_file.exists()


def test_e2e_move_with_duplicates_dir(tmp_path: Path, capsys):
    """E2E --mode move --duplicates-dir moves duplicates instead of deleting."""
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir()
    dups = tmp_path / "dups"
    log_dir = tmp_path / "logs"

    src_file = source / "dup.jpg"
    create_test_image(src_file, "2025:05:04 15:30:00")

    # First run populates dest
    with patch(
        "sys.argv",
        [
            "prog",
            "-s",
            str(source),
            "-d",
            str(dest),
            "--mode",
            "copy",
            "--log-dir",
            str(log_dir),
        ],
    ):
        main()

    # Second run moves duplicate to --duplicates-dir
    with patch(
        "sys.argv",
        [
            "prog",
            "-s",
            str(source),
            "-d",
            str(dest),
            "--mode",
            "move",
            "--duplicates-dir",
            str(dups),
            "--log-dir",
            str(log_dir),
        ],
    ):
        main()

    captured = capsys.readouterr()
    assert "Processing complete" in captured.out
    assert not src_file.exists()
    assert (dups / "dup.jpg").exists()
    assert len(list((dest / "2025" / "05").glob("04May2025_1530*.jpg"))) == 1


def test_e2e_dry_run(tmp_path: Path, capsys):
    """True E2E dry-run verifies no destination files are created."""
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir()
    log_dir = tmp_path / "logs"

    src_file = source / "dry_run.jpg"
    create_test_image(src_file, "2025:05:04 15:30:00")

    cli_args = [
        "prog",
        "-s",
        str(source),
        "-d",
        str(dest),
        "--mode",
        "move",
        "--dry-run",
        "--log-dir",
        str(log_dir),
    ]

    with patch("sys.argv", cli_args):
        main()

    captured = capsys.readouterr()
    assert "Processing complete" in captured.out
    assert len(list(dest.rglob("*"))) == 0
    assert src_file.exists()


def test_e2e_before_current_month_and_custom_log_dir(
    tmp_path: Path, monkeypatch, capsys
):
    """E2E test for --before-current-month and --log-dir not writing ./psort_logs."""
    workdir = tmp_path / "cwd"
    workdir.mkdir()
    monkeypatch.chdir(workdir)

    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    dest.mkdir()
    log_dir = tmp_path / "custom_logs"

    old_file = source / "old.jpg"
    create_test_image(old_file, "2020:03:10 11:22:00")
    old_ts = datetime.datetime(2020, 3, 10, 11, 22, 0).timestamp()
    os.utime(old_file, (old_ts, old_ts))

    now = datetime.datetime.now()
    curr_str = now.strftime("%Y:%m:01 00:00:00")
    curr_file = source / "current.jpg"
    create_test_image(curr_file, curr_str)

    cli_args = [
        "prog",
        "-s",
        str(source),
        "-d",
        str(dest),
        "--mode",
        "move",
        "--before-current-month",
        "--log-dir",
        str(log_dir),
    ]

    with patch("sys.argv", cli_args):
        main()

    captured = capsys.readouterr()
    assert "Processing complete" in captured.out
    assert not old_file.exists()
    assert len(list((dest / "2020" / "03").glob("10Mar2020_1122*.jpg"))) == 1
    assert curr_file.exists()
    assert list(log_dir.glob("psort_*.log"))
    assert not (workdir / "psort_logs").exists()


def test_main_missing_source(tmp_path: Path, capsys):
    """Verify main exits with code 1 if source doesn't exist."""
    bad_source = tmp_path / "non_existent"
    dest = tmp_path / "dest"
    log_dir = tmp_path / "logs"

    with patch(
        "sys.argv",
        ["prog", "-s", str(bad_source), "-d", str(dest), "--log-dir", str(log_dir)],
    ):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1

    captured = capsys.readouterr()
    assert "does not exist" in captured.out


def test_main_source_is_file(tmp_path: Path, capsys):
    """Verify main exits with code 1 if source is a file rather than directory."""
    file_source = tmp_path / "not_a_dir.jpg"
    file_source.write_bytes(b"abc")
    dest = tmp_path / "dest"
    log_dir = tmp_path / "logs"

    with patch(
        "sys.argv",
        ["prog", "-s", str(file_source), "-d", str(dest), "--log-dir", str(log_dir)],
    ):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1

    captured = capsys.readouterr()
    assert "not a directory" in captured.out


def test_main_log_dir_is_file_exits_cleanly(tmp_path: Path, capsys):
    """Passing an existing regular file as --log-dir exits with code 1 cleanly."""
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    bad_log_dir = tmp_path / "log_file"
    bad_log_dir.write_text("not a dir")

    with patch(
        "sys.argv",
        ["prog", "-s", str(source), "-d", str(dest), "--log-dir", str(bad_log_dir)],
    ):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1

    captured = capsys.readouterr()
    assert "Failed to initialize logging" in captured.out


def test_main_unexpected_processor_error(tmp_path: Path, capsys):
    """Unexpected RuntimeError in process_media prints error and exits with code 1."""
    source = tmp_path / "source"
    source.mkdir()
    dest = tmp_path / "dest"
    log_dir = tmp_path / "logs"

    with (
        patch(
            "sys.argv",
            ["prog", "-s", str(source), "-d", str(dest), "--log-dir", str(log_dir)],
        ),
        patch("src.main.process_media", side_effect=RuntimeError("boom")),
    ):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1

    captured = capsys.readouterr()
    assert "An unexpected error occurred: boom" in captured.out


def test_main_same_source_and_destination_exits(tmp_path: Path, capsys):
    """--source == --destination exits with code 1 and prints an error."""
    same = tmp_path / "same"
    same.mkdir()
    log_dir = tmp_path / "logs"

    with patch(
        "sys.argv",
        ["prog", "-s", str(same), "-d", str(same), "--log-dir", str(log_dir)],
    ):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1

    captured = capsys.readouterr()
    assert "must not be the same" in captured.out


def test_main_same_source_and_duplicates_dir_exits(tmp_path: Path, capsys):
    """--source == --duplicates-dir exits with code 1 and prints an error."""
    same = tmp_path / "same"
    same.mkdir()
    dest = tmp_path / "dest"
    log_dir = tmp_path / "logs"

    with patch(
        "sys.argv",
        [
            "prog",
            "-s",
            str(same),
            "-d",
            str(dest),
            "--duplicates-dir",
            str(same),
            "--log-dir",
            str(log_dir),
        ],
    ):
        with pytest.raises(SystemExit) as excinfo:
            main()
        assert excinfo.value.code == 1

    captured = capsys.readouterr()
    assert "must not be the same" in captured.out
