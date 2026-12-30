import datetime
import hashlib
import logging
import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from src.processor import (
    HASH_PREFIX_LENGTHS,
    SyncConfig,
    delete_source,
    move_to_duplicates,
    process_media,
    resolve_conflict,
)


@pytest.fixture
def source_dir(tmp_path: Path) -> Path:
    d = tmp_path / "source"
    d.mkdir()
    return d


@pytest.fixture
def dest_dir(tmp_path: Path) -> Path:
    d = tmp_path / "dest"
    d.mkdir()
    return d


def _set_mtime(path: Path, dt: datetime.datetime) -> None:
    ts = dt.timestamp()
    os.utime(path, (ts, ts))


def test_process_simple_copy(source_dir: Path, dest_dir: Path):
    """Test basic copy functionality."""
    src_file = source_dir / "photo.jpg"
    src_file.write_text("content")
    fixed_date = datetime.datetime(2023, 10, 25, 12, 0, 0)

    with (
        patch("src.processor.get_media_date", return_value=fixed_date),
        patch("src.processor.generate_target_filename", return_value="final.jpg"),
    ):
        config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy")
        process_media(config)

    expected_path = dest_dir / "2023" / "10" / "final.jpg"
    assert expected_path.exists()
    assert expected_path.read_text() == "content"
    assert src_file.exists()


def test_process_simple_move(source_dir: Path, dest_dir: Path):
    """Test basic move functionality."""
    src_file = source_dir / "video.mp4"
    src_file.write_text("video content")
    fixed_date = datetime.datetime(2023, 10, 25, 12, 0, 0)

    with (
        patch("src.processor.get_media_date", return_value=fixed_date),
        patch("src.processor.generate_target_filename", return_value="final.mp4"),
    ):
        config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="move")
        process_media(config)

    expected_path = dest_dir / "2023" / "10" / "final.mp4"
    assert expected_path.exists()
    assert not src_file.exists()


def test_duplicate_handling_identical(source_dir: Path, dest_dir: Path):
    """Test that identical files are skipped in copy mode."""
    src_file = source_dir / "photo.jpg"
    src_file.write_text("duplicate_content")

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    target_file = target_dir / "final.jpg"
    target_file.write_text("duplicate_content")

    fixed_date = datetime.datetime(2023, 10, 25, 12, 0, 0)

    with (
        patch("src.processor.get_media_date", return_value=fixed_date),
        patch("src.processor.generate_target_filename", return_value="final.jpg"),
    ):
        config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy")
        process_media(config)

    assert target_file.exists()
    assert src_file.exists()
    assert len(list(target_dir.glob("*"))) == 1


def test_duplicate_handling_different_content(source_dir: Path, dest_dir: Path):
    """Test that collision with different content creates a renamed copy."""
    src_file = source_dir / "photo.jpg"
    src_file.write_text("New Content")

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    target_file = target_dir / "final.jpg"
    target_file.write_text("Old Content")

    fixed_date = datetime.datetime(2023, 10, 25, 12, 0, 0)
    hash_by_path = {
        src_file: "hash_new",
        target_file: "hash_old",
    }

    with (
        patch("src.processor.get_media_date", return_value=fixed_date),
        patch("src.processor.generate_target_filename", return_value="final.jpg"),
        patch(
            "src.processor.calculate_sha256",
            side_effect=lambda p: hash_by_path[p],
        ),
    ):
        config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy")
        process_media(config)

    assert target_file.read_text() == "Old Content"
    expected_new = target_dir / "final_hash.jpg"
    assert expected_new.exists()
    assert expected_new.read_text() == "New Content"


def test_resolve_conflict_skips_hashing_target_when_sizes_differ(
    source_dir: Path, dest_dir: Path
):
    """calculate_sha256 is NOT called on target_path when file sizes differ."""
    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(b"short")
    expected_hash = hashlib.sha256(b"short").hexdigest()

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    target_file = target_dir / "final.jpg"
    target_file.write_bytes(b"much longer content")

    hashed_paths: list[Path] = []

    def tracking_hash(path: Path) -> str:
        hashed_paths.append(path)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy")
    with patch("src.processor.calculate_sha256", side_effect=tracking_hash):
        result = resolve_conflict(src_file, target_file, config)

    assert result == target_dir / f"final_{expected_hash[:4]}.jpg"
    assert hashed_paths == [src_file]


def test_duplicate_move_deletes_without_duplicates_dir(
    source_dir: Path, dest_dir: Path
):
    """In move mode without --duplicates-dir, identical duplicate source is deleted."""
    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(b"same")

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    (target_dir / "final.jpg").write_bytes(b"same")

    with (
        patch(
            "src.processor.get_media_date",
            return_value=datetime.datetime(2023, 10, 25, 12, 0, 0),
        ),
        patch("src.processor.generate_target_filename", return_value="final.jpg"),
    ):
        config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="move")
        process_media(config)

    assert not src_file.exists()
    assert (target_dir / "final.jpg").read_bytes() == b"same"


def test_duplicate_move_to_duplicates_dir(
    source_dir: Path, dest_dir: Path, tmp_path: Path
):
    """In move mode with --duplicates-dir, identical duplicate is moved there."""
    dup_dir = tmp_path / "dups"
    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(b"same")

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    (target_dir / "final.jpg").write_bytes(b"same")

    with (
        patch(
            "src.processor.get_media_date",
            return_value=datetime.datetime(2023, 10, 25, 12, 0, 0),
        ),
        patch("src.processor.generate_target_filename", return_value="final.jpg"),
    ):
        config = SyncConfig(
            source_dir=source_dir,
            dest_dir=dest_dir,
            mode="move",
            duplicates_dir=dup_dir,
        )
        process_media(config)

    assert not src_file.exists()
    assert (dup_dir / "photo.jpg").read_bytes() == b"same"


def test_move_to_duplicates_collision_renames_and_dedups(
    source_dir: Path, tmp_path: Path, caplog
):
    """move_to_duplicates never overwrites distinct content and dedups identical."""
    dup_dir = tmp_path / "dups"
    dup_dir.mkdir()
    existing = dup_dir / "photo.jpg"
    existing.write_bytes(b"original dup")

    # Different content -> renamed with hash suffix, original preserved
    diff_src = source_dir / "photo.jpg"
    diff_src.write_bytes(b"different dup")
    diff_hash = hashlib.sha256(b"different dup").hexdigest()
    move_to_duplicates(diff_src, dup_dir, dry_run=False)

    assert not diff_src.exists()
    assert existing.read_bytes() == b"original dup"
    assert (dup_dir / f"photo_{diff_hash[:4]}.jpg").read_bytes() == b"different dup"

    # Identical content to existing base name -> unlinked, original preserved
    same_src = source_dir / "photo.jpg"
    same_src.write_bytes(b"original dup")
    move_to_duplicates(same_src, dup_dir, dry_run=False)

    assert not same_src.exists()
    assert existing.read_bytes() == b"original dup"

    # Identical content to existing hash-suffixed file -> unlinked
    same_suffixed = source_dir / "photo.jpg"
    same_suffixed.write_bytes(b"different dup")
    move_to_duplicates(same_suffixed, dup_dir, dry_run=False)

    assert not same_suffixed.exists()
    assert (dup_dir / f"photo_{diff_hash[:4]}.jpg").read_bytes() == b"different dup"

    # Exhausted prefixes -> error logged, source left untouched
    exhaust_src = source_dir / "photo.jpg"
    exhaust_src.write_bytes(b"exhaust content")
    exhaust_hash = hashlib.sha256(b"exhaust content").hexdigest()
    for prefix_len in HASH_PREFIX_LENGTHS:
        (dup_dir / f"photo_{exhaust_hash[:prefix_len]}.jpg").write_bytes(
            f"collide {prefix_len}".encode()
        )
    with caplog.at_level(logging.ERROR):
        move_to_duplicates(exhaust_src, dup_dir, dry_run=False)
    assert exhaust_src.exists()
    assert any(
        "Could not resolve duplicate filename collision" in rec.message
        for rec in caplog.records
    )


def test_duplicate_move_dry_run_preserves_source(
    source_dir: Path, dest_dir: Path, tmp_path: Path
):
    """Dry-run duplicate handling never deletes or moves source files."""
    dup_dir = tmp_path / "dups"
    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(b"same")

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    (target_dir / "final.jpg").write_bytes(b"same")

    config_with_dup = SyncConfig(
        source_dir=source_dir,
        dest_dir=dest_dir,
        mode="move",
        dry_run=True,
        duplicates_dir=dup_dir,
    )
    assert resolve_conflict(src_file, target_dir / "final.jpg", config_with_dup) is None
    assert src_file.exists()
    assert not dup_dir.exists()

    config_without_dup = SyncConfig(
        source_dir=source_dir,
        dest_dir=dest_dir,
        mode="move",
        dry_run=True,
    )
    assert (
        resolve_conflict(src_file, target_dir / "final.jpg", config_without_dup) is None
    )
    assert src_file.exists()

    move_to_duplicates(src_file, dup_dir, dry_run=True)
    assert src_file.exists()
    assert not dup_dir.exists()

    delete_source(src_file, dry_run=True)
    assert src_file.exists()


def test_self_overwrite_and_self_delete_guards(tmp_path: Path):
    """source == dest, source == duplicates_dir, and source inside dest never delete."""
    same_dir = tmp_path / "same"
    same_dir.mkdir()
    photo = same_dir / "photo.jpg"
    photo.write_bytes(b"precious")

    # source_dir == dest_dir
    process_media(SyncConfig(source_dir=same_dir, dest_dir=same_dir, mode="move"))
    assert photo.exists()

    # source_dir == duplicates_dir
    other_dest = tmp_path / "other_dest"
    process_media(
        SyncConfig(
            source_dir=same_dir,
            dest_dir=other_dest,
            duplicates_dir=same_dir,
            mode="move",
        )
    )
    assert photo.exists()

    # source_dir nested inside dest_dir with target resolving to same file
    nested_src = other_dest / "2023" / "10"
    nested_src.mkdir(parents=True)
    in_place = nested_src / "final.jpg"
    in_place.write_bytes(b"precious")

    with (
        patch(
            "src.processor.get_media_date",
            return_value=datetime.datetime(2023, 10, 25, 12, 0, 0),
        ),
        patch("src.processor.generate_target_filename", return_value="final.jpg"),
    ):
        process_media(
            SyncConfig(source_dir=nested_src, dest_dir=other_dest, mode="move")
        )

    assert in_place.exists()
    assert in_place.read_bytes() == b"precious"


def test_resolve_conflict_idempotent_with_existing_hash_suffix(
    source_dir: Path, dest_dir: Path
):
    """If {stem}_{hash[:4]}{suffix} already exists with identical content, dedup."""
    content = b"second version"
    src_hash = hashlib.sha256(content).hexdigest()
    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(content)

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    target_file = target_dir / "final.jpg"
    target_file.write_bytes(b"first version")
    suffixed = target_dir / f"final_{src_hash[:4]}.jpg"
    suffixed.write_bytes(content)

    config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="move")
    result = resolve_conflict(src_file, target_file, config)

    assert result is None
    assert not src_file.exists()
    assert suffixed.read_bytes() == content


def test_resolve_conflict_escalates_hash_prefix_length(
    source_dir: Path, dest_dir: Path
):
    """When short hash suffix collides with different content, try 8/16/64 chars."""
    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(b"new content")
    src_hash = hashlib.sha256(b"new content").hexdigest()

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    target_file = target_dir / "final.jpg"
    target_file.write_bytes(b"existing 0")
    (target_dir / f"final_{src_hash[:4]}.jpg").write_bytes(b"existing 4")
    (target_dir / f"final_{src_hash[:8]}.jpg").write_bytes(b"existing 8")

    config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy")
    result = resolve_conflict(src_file, target_file, config)

    assert result == target_dir / f"final_{src_hash[:16]}.jpg"


def test_resolve_conflict_exhausted_prefixes_raises(source_dir: Path, dest_dir: Path):
    """If every hash prefix candidate exists with different content, raise error."""
    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(b"new content")
    src_hash = hashlib.sha256(b"new content").hexdigest()

    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    target_file = target_dir / "final.jpg"
    target_file.write_bytes(b"existing 0")
    for prefix_len in HASH_PREFIX_LENGTHS:
        (target_dir / f"final_{src_hash[:prefix_len]}.jpg").write_bytes(
            f"other {prefix_len}".encode()
        )

    config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy")
    with pytest.raises(RuntimeError, match="Could not resolve filename conflict"):
        resolve_conflict(src_file, target_file, config)


def test_ignore_filters_skip_junk_and_preserve_stfolder(
    source_dir: Path, dest_dir: Path
):
    """Ignored dirs/files are never processed or deleted; normal media is processed."""
    junk_paths = [
        source_dir / "@eaDir" / "SYNOPHOTO_THUMB_M.jpg",
        source_dir / "#recycle" / "x.jpg",
        source_dir / ".stfolder" / "keep.jpg",
        source_dir / ".stversions" / "old.jpg",
        source_dir / ".syncthing.IMG.jpg.tmp",
        source_dir / "~syncthing~IMG.jpg.tmp",
        source_dir / "._IMG.jpg",
        source_dir / ".DS_Store",
        source_dir / "Thumbs.db",
        source_dir / "desktop.ini",
    ]
    for p in junk_paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"junk")

    good_file = source_dir / "sub" / "real.jpg"
    good_file.parent.mkdir(parents=True)
    good_file.write_bytes(b"real")

    with (
        patch(
            "src.processor.get_media_date",
            return_value=datetime.datetime(2024, 2, 10, 12, 0, 0),
        ),
        patch("src.processor.generate_target_filename", return_value="real_out.jpg"),
    ):
        config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="move")
        process_media(config)

    assert (dest_dir / "2024" / "02" / "real_out.jpg").exists()
    assert not good_file.exists()
    for p in junk_paths:
        assert p.exists(), f"Ignored path should remain untouched: {p}"


def test_non_media_skipped_and_uppercase_extensions_processed(
    source_dir: Path, dest_dir: Path
):
    """notes.txt is skipped while uppercase .HEIC and .MKV are processed."""
    notes = source_dir / "notes.txt"
    notes.write_text("hello")
    heic = source_dir / "PHOTO.HEIC"
    heic.write_bytes(b"heic")
    mkv = source_dir / "CLIP.MKV"
    mkv.write_bytes(b"mkv")

    seen: list[Path] = []

    def fake_date(path: Path) -> datetime.datetime:
        seen.append(path)
        return datetime.datetime(2024, 8, 1, 10, 0, 0)

    with patch("src.processor.get_media_date", side_effect=fake_date):
        process_media(SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy"))

    assert set(seen) == {heic, mkv}
    assert notes not in seen


def test_stfolder_as_file_is_preserved(source_dir: Path, dest_dir: Path):
    """When .stfolder is a marker file instead of a directory, it is untouched."""
    stfolder_file = source_dir / ".stfolder"
    stfolder_file.write_text("marker")

    config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="move")
    process_media(config)

    assert stfolder_file.exists()
    assert list(dest_dir.rglob("*")) == []


def test_source_inside_dot_prefixed_parent_still_processes(
    tmp_path: Path, dest_dir: Path
):
    """source_dir nested inside a hidden parent directory must still process media."""
    hidden_source = tmp_path / ".dotparent" / "source"
    hidden_source.mkdir(parents=True)
    src_file = hidden_source / "pic.jpg"
    src_file.write_bytes(b"data")

    with (
        patch(
            "src.processor.get_media_date",
            return_value=datetime.datetime(2024, 3, 5, 9, 0, 0),
        ),
        patch("src.processor.generate_target_filename", return_value="pic.jpg"),
    ):
        config = SyncConfig(source_dir=hidden_source, dest_dir=dest_dir, mode="copy")
        process_media(config)

    assert (dest_dir / "2024" / "03" / "pic.jpg").exists()


def test_nested_dest_and_duplicates_dir_are_pruned(source_dir: Path):
    """dest_dir and duplicates_dir located inside source_dir are not re-scanned."""
    nested_dest = source_dir / "organized"
    nested_dup = source_dir / "dups"
    (nested_dest / "2024" / "01").mkdir(parents=True)
    nested_dup.mkdir(parents=True)
    existing_dest = nested_dest / "2024" / "01" / "already.jpg"
    existing_dest.write_bytes(b"already")
    existing_dup = nested_dup / "dup.jpg"
    existing_dup.write_bytes(b"dup")

    src_file = source_dir / "fresh.jpg"
    src_file.write_bytes(b"fresh")

    seen: list[Path] = []

    def fake_date(path: Path) -> datetime.datetime:
        seen.append(path)
        return datetime.datetime(2024, 5, 1, 10, 0, 0)

    with patch("src.processor.get_media_date", side_effect=fake_date):
        config = SyncConfig(
            source_dir=source_dir,
            dest_dir=nested_dest,
            duplicates_dir=nested_dup,
            mode="copy",
        )
        process_media(config)

    assert seen == [src_file]


def test_symlinks_are_skipped(source_dir: Path, dest_dir: Path, tmp_path: Path):
    """Symlinked files and directories inside source_dir are skipped."""
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_img = outside / "ext.jpg"
    outside_img.write_bytes(b"external")

    link_file = source_dir / "link.jpg"
    link_file.symlink_to(outside_img)
    link_dir = source_dir / "linkdir"
    link_dir.symlink_to(outside)

    real_file = source_dir / "real.jpg"
    real_file.write_bytes(b"real")

    seen: list[Path] = []

    def fake_date(path: Path) -> datetime.datetime:
        seen.append(path)
        return datetime.datetime(2024, 5, 1, 10, 0, 0)

    with patch("src.processor.get_media_date", side_effect=fake_date):
        config = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy")
        process_media(config)

    assert seen == [real_file]


def test_older_than_days_cutoff_and_mtime_guard(source_dir: Path, dest_dir: Path):
    """
    With reference_time=2027-01-15 14:00:00 and older_than_days=14
    (cutoff 2027-01-01 14:00:00):
    - 2027-01-01 13:59:59 (EXIF and mtime) -> moved to 2027/01
    - 2026-12-20 10:00:00 (cross-year rollover) -> moved to 2026/12
    - 2027-01-01 14:00:00 (exact cutoff) -> skipped (mtime short-circuit)
    - 2026-06-01 EXIF with 2027-01-05 mtime -> skipped (mtime short-circuit)
    - 2027-01-05 EXIF with 2026-06-01 mtime -> skipped (effective date guard)
    """
    just_old = source_dir / "just_old.jpg"
    prev_year = source_dir / "prev_year.jpg"
    exact_cutoff = source_dir / "exact_cutoff.jpg"
    old_exif_new_mtime = source_dir / "touched.jpg"
    new_exif_old_mtime = source_dir / "future_exif.jpg"
    for f in (
        just_old,
        prev_year,
        exact_cutoff,
        old_exif_new_mtime,
        new_exif_old_mtime,
    ):
        f.write_bytes(b"x")

    dates = {
        just_old: datetime.datetime(2027, 1, 1, 13, 59, 59),
        prev_year: datetime.datetime(2026, 12, 20, 10, 0, 0),
        exact_cutoff: datetime.datetime(2027, 1, 1, 14, 0, 0),
        old_exif_new_mtime: datetime.datetime(2026, 6, 1, 12, 0, 0),
        new_exif_old_mtime: datetime.datetime(2027, 1, 5, 8, 0, 0),
    }
    _set_mtime(just_old, datetime.datetime(2027, 1, 1, 13, 59, 59))
    _set_mtime(prev_year, datetime.datetime(2026, 12, 20, 10, 0, 0))
    _set_mtime(exact_cutoff, datetime.datetime(2027, 1, 1, 14, 0, 0))
    _set_mtime(old_exif_new_mtime, datetime.datetime(2027, 1, 5, 8, 0, 0))
    _set_mtime(new_exif_old_mtime, datetime.datetime(2026, 6, 1, 12, 0, 0))

    queried: list[Path] = []

    def tracking_date(path: Path) -> datetime.datetime:
        queried.append(path)
        return dates[path]

    with patch("src.processor.get_media_date", side_effect=tracking_date):
        config = SyncConfig(
            source_dir=source_dir,
            dest_dir=dest_dir,
            mode="move",
            older_than_days=14,
            reference_time=datetime.datetime(2027, 1, 15, 14, 0, 0),
        )
        process_media(config)

    assert not just_old.exists()
    assert len(list((dest_dir / "2027" / "01").glob("01Jan2027_1359*.jpg"))) == 1
    assert not prev_year.exists()
    assert len(list((dest_dir / "2026" / "12").glob("20Dec2026_1000*.jpg"))) == 1
    assert exact_cutoff.exists()
    assert old_exif_new_mtime.exists()
    assert new_exif_old_mtime.exists()
    # mtime >= cutoff_date short-circuits before calling get_media_date
    assert exact_cutoff not in queried
    assert old_exif_new_mtime not in queried
    assert just_old in queried
    assert prev_year in queried
    assert new_exif_old_mtime in queried


def test_older_than_days_aware_reference_time_tz_conversion(
    source_dir: Path, dest_dir: Path, monkeypatch
):
    """Aware UTC reference_time converts to local TZ before subtracting days."""
    old_tz = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        # 2027-01-15 01:30:00 UTC == 2027-01-14 20:30:00 EST
        # -> cutoff 2026-12-31 20:30:00 EST
        before_file = source_dir / "before.jpg"
        exact_file = source_dir / "exact.jpg"
        before_file.write_bytes(b"b")
        exact_file.write_bytes(b"e")
        _set_mtime(before_file, datetime.datetime(2026, 12, 31, 20, 29, 59))
        _set_mtime(exact_file, datetime.datetime(2026, 12, 31, 20, 30, 0))

        dates = {
            before_file: datetime.datetime(2026, 12, 31, 20, 29, 59),
            exact_file: datetime.datetime(2026, 12, 31, 20, 30, 0),
        }
        aware_ref = datetime.datetime(
            2027, 1, 15, 1, 30, 0, tzinfo=datetime.timezone.utc
        )
        with patch("src.processor.get_media_date", side_effect=lambda p: dates[p]):
            process_media(
                SyncConfig(
                    source_dir=source_dir,
                    dest_dir=dest_dir,
                    mode="move",
                    older_than_days=14,
                    reference_time=aware_ref,
                )
            )

        assert not before_file.exists()
        assert len(list((dest_dir / "2026" / "12").glob("31Dec2026_2029*.jpg"))) == 1
        assert exact_file.exists()
    finally:
        if old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old_tz
        time.tzset()


def test_older_than_days_exact_cutoff_date_with_old_mtime_skipped(
    source_dir: Path, dest_dir: Path
):
    """date_taken == cutoff_date with mtime < cutoff_date is skipped."""
    boundary = source_dir / "boundary.jpg"
    boundary.write_bytes(b"b")
    _set_mtime(boundary, datetime.datetime(2026, 12, 15, 10, 0, 0))

    with patch(
        "src.processor.get_media_date",
        return_value=datetime.datetime(2027, 1, 1, 12, 0, 0),
    ):
        process_media(
            SyncConfig(
                source_dir=source_dir,
                dest_dir=dest_dir,
                mode="move",
                older_than_days=14,
                reference_time=datetime.datetime(2027, 1, 15, 12, 0, 0),
            )
        )

    assert boundary.exists()
    assert list(dest_dir.rglob("*")) == []


@pytest.mark.parametrize("bad_days", [0, -1, True, False, "14"])
def test_sync_config_rejects_invalid_older_than_days(
    source_dir: Path, dest_dir: Path, bad_days
):
    """SyncConfig validates older_than_days is a positive non-bool int."""
    with pytest.raises(ValueError, match="older_than_days must be a positive integer"):
        SyncConfig(source_dir=source_dir, dest_dir=dest_dir, older_than_days=bad_days)


def test_older_than_days_minimum_valid_boundary_and_cutoff_log(
    source_dir: Path, dest_dir: Path, caplog
):
    """older_than_days=1 is accepted, enforces 1-day cutoff, and logs run cutoff."""
    ref = datetime.datetime(2027, 1, 15, 12, 0, 0)
    expected_cutoff = datetime.datetime(2027, 1, 14, 12, 0, 0)

    older = source_dir / "older.jpg"
    exact = source_dir / "exact.jpg"
    older.write_bytes(b"o")
    exact.write_bytes(b"e")
    older_dt = datetime.datetime(2027, 1, 14, 11, 59, 59)
    exact_dt = datetime.datetime(2027, 1, 14, 12, 0, 0)
    _set_mtime(older, older_dt)
    _set_mtime(exact, exact_dt)

    dates = {older: older_dt, exact: exact_dt}
    with (
        caplog.at_level(logging.INFO),
        patch("src.processor.get_media_date", side_effect=lambda p: dates[p]),
    ):
        process_media(
            SyncConfig(
                source_dir=source_dir,
                dest_dir=dest_dir,
                mode="move",
                older_than_days=1,
                reference_time=ref,
            )
        )

    assert not older.exists()
    assert len(list((dest_dir / "2027" / "01").glob("14Jan2027_1159*.jpg"))) == 1
    assert exact.exists()
    assert any(
        f"Age cutoff: older than 1 day(s) (before {expected_cutoff})" in rec.message
        for rec in caplog.records
    )


def test_older_than_days_overflow_raises_value_error(source_dir: Path, dest_dir: Path):
    """Excessively large older_than_days raises ValueError in process_media."""
    with pytest.raises(ValueError, match="too large"):
        process_media(
            SyncConfig(
                source_dir=source_dir,
                dest_dir=dest_dir,
                older_than_days=10**9,
                reference_time=datetime.datetime(2027, 1, 15, 12, 0, 0),
            )
        )


def test_process_media_logs_walk_error(source_dir: Path, dest_dir: Path, caplog):
    """Unreadable directory error during Path.walk is passed to on_error and logged."""
    captured_follow: list[bool] = []

    def fake_walk(self, follow_symlinks=False, on_error=None):
        captured_follow.append(follow_symlinks)
        if on_error is not None:
            on_error(PermissionError(13, "Permission denied", str(source_dir / "sec")))
        return iter([])

    with (
        caplog.at_level(logging.ERROR),
        patch.object(Path, "walk", new=fake_walk),
    ):
        process_media(SyncConfig(source_dir=source_dir, dest_dir=dest_dir))

    assert any("Failed to scan directory" in rec.message for rec in caplog.records)
    assert any(
        "Permission denied" in rec.message and "sec" in rec.message
        for rec in caplog.records
    )
    assert captured_follow == [False]


def test_process_media_missing_or_file_source(tmp_path: Path, dest_dir: Path, caplog):
    """Missing source directory or file path logs error and returns cleanly."""
    missing = tmp_path / "nope"
    with caplog.at_level(logging.ERROR):
        process_media(SyncConfig(source_dir=missing, dest_dir=dest_dir))
    assert list(dest_dir.rglob("*")) == []
    assert any("Source directory not found" in rec.message for rec in caplog.records)

    caplog.clear()
    not_a_dir = tmp_path / "file.jpg"
    not_a_dir.write_bytes(b"abc")
    with caplog.at_level(logging.ERROR):
        process_media(SyncConfig(source_dir=not_a_dir, dest_dir=dest_dir))
    assert list(dest_dir.rglob("*")) == []
    assert any("Source directory not found" in rec.message for rec in caplog.records)


def test_bad_file_does_not_crash_batch(source_dir: Path, dest_dir: Path):
    """A single failing file is logged and the remaining files still process."""
    bad = source_dir / "a_bad.jpg"
    good = source_dir / "b_good.jpg"
    bad.write_bytes(b"bad")
    good.write_bytes(b"good")

    def flaky_date(path: Path) -> datetime.datetime:
        if path == bad:
            raise OSError("unreadable")
        return datetime.datetime(2024, 7, 4, 12, 0, 0)

    with patch("src.processor.get_media_date", side_effect=flaky_date):
        process_media(SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy"))

    assert len(list((dest_dir / "2024" / "07").glob("04Jul2024_1200*.jpg"))) == 1


def test_file_lstat_oserror_skips_file_and_continues(
    source_dir: Path, dest_dir: Path, caplog
):
    """OSError from file_path.lstat() logs error, skips file, and continues batch."""
    bad = source_dir / "a_bad.jpg"
    good = source_dir / "b_good.jpg"
    bad.write_bytes(b"bad")
    good.write_bytes(b"good")

    orig_lstat = Path.lstat

    def flaky_lstat(self: Path):
        if self == bad:
            raise OSError("lstat boom")
        return orig_lstat(self)

    with (
        caplog.at_level(logging.ERROR),
        patch.object(Path, "lstat", new=flaky_lstat),
        patch(
            "src.processor.get_media_date",
            return_value=datetime.datetime(2024, 9, 1, 10, 0, 0),
        ),
    ):
        process_media(SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy"))

    assert any("Failed to stat" in rec.message for rec in caplog.records)
    assert len(list((dest_dir / "2024" / "09").glob("01Sep2024_1000*.jpg"))) == 1


def test_move_and_delete_error_handling(source_dir: Path, tmp_path: Path, caplog):
    """Exceptions in move_to_duplicates and delete_source are caught and logged."""
    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(b"data")

    with (
        caplog.at_level(logging.ERROR),
        patch("src.processor.shutil.move", side_effect=OSError("disk full")),
    ):
        move_to_duplicates(src_file, tmp_path / "dups", dry_run=False)
    assert any("Failed to move duplicate" in rec.message for rec in caplog.records)

    caplog.clear()
    with (
        caplog.at_level(logging.ERROR),
        patch("src.processor.Path.unlink", side_effect=OSError("permission denied")),
    ):
        delete_source(src_file, dry_run=False)
    assert any("Failed to delete" in rec.message for rec in caplog.records)

    assert src_file.exists()


def test_hardlink_same_stat_guards(source_dir: Path, dest_dir: Path, tmp_path: Path):
    """Hardlink / same-inode guards prevent self-deletion across all candidate paths."""
    # 1. Hash-suffixed candidate in resolve_conflict
    src_1 = source_dir / "photo1.jpg"
    content_1 = b"hardlink content 1"
    src_1.write_bytes(content_1)
    h1 = hashlib.sha256(content_1).hexdigest()
    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    target_1 = target_dir / "final1.jpg"
    target_1.write_bytes(b"different base")
    os.link(src_1, target_dir / f"final1_{h1[:4]}.jpg")
    cfg_1 = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="move")
    assert resolve_conflict(src_1, target_1, cfg_1) is None
    assert src_1.exists()

    # 2. dest in move_to_duplicates
    dup_dir = tmp_path / "dups"
    dup_dir.mkdir()
    src_2 = source_dir / "photo2.jpg"
    src_2.write_bytes(b"hardlink dup base")
    os.link(src_2, dup_dir / "photo2.jpg")
    move_to_duplicates(src_2, dup_dir, dry_run=False)
    assert src_2.exists()

    # 3. Hash-suffixed candidate in move_to_duplicates
    src_3 = source_dir / "photo3.jpg"
    content_3 = b"hardlink dup suffix"
    src_3.write_bytes(content_3)
    h3 = hashlib.sha256(content_3).hexdigest()
    (dup_dir / "photo3.jpg").write_bytes(b"distinct base")
    os.link(src_3, dup_dir / f"photo3_{h3[:4]}.jpg")
    move_to_duplicates(src_3, dup_dir, dry_run=False)
    assert src_3.exists()


def test_source_hashed_at_most_once_across_resolve_and_move_to_duplicates(
    source_dir: Path, dest_dir: Path, tmp_path: Path
):
    """calculate_sha256(source) runs at most once when delegating to move_to_dups."""
    content = b"duplicate payload"
    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    target_file = target_dir / "final.jpg"
    target_file.write_bytes(content)

    dup_dir = tmp_path / "dups"
    dup_dir.mkdir()

    for existing_dup_bytes in (content, b"different size dup"):
        src_file = source_dir / "photo.jpg"
        src_file.write_bytes(content)
        existing_dup = dup_dir / "photo.jpg"
        existing_dup.write_bytes(existing_dup_bytes)

        calls: list[Path] = []

        def tracking_hash(path: Path) -> str:
            calls.append(path)
            return hashlib.sha256(path.read_bytes()).hexdigest()

        config = SyncConfig(
            source_dir=source_dir,
            dest_dir=dest_dir,
            mode="move",
            duplicates_dir=dup_dir,
        )
        with patch("src.processor.calculate_sha256", side_effect=tracking_hash):
            assert resolve_conflict(src_file, target_file, config) is None

        assert calls.count(src_file) == 1
        assert not src_file.exists()


def test_move_to_duplicates_size_mismatch_skips_hashing_dest(
    source_dir: Path, tmp_path: Path
):
    """move_to_duplicates skips hashing dest when st_size differs."""
    dup_dir = tmp_path / "dups"
    dup_dir.mkdir()
    dest_file = dup_dir / "photo.jpg"
    dest_file.write_bytes(b"much longer existing file")

    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(b"short")
    calls: list[Path] = []

    def tracking_hash(path: Path) -> str:
        calls.append(path)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    with patch("src.processor.calculate_sha256", side_effect=tracking_hash):
        move_to_duplicates(src_file, dup_dir, dry_run=False)

    assert dest_file not in calls
    assert calls == [src_file]


def test_move_to_duplicates_prefix_escalation_preserves_bytes(
    source_dir: Path, tmp_path: Path
):
    """4-char prefix collision in move_to_duplicates escalates to 8 chars safely."""
    dup_dir = tmp_path / "dups"
    dup_dir.mkdir()
    base = dup_dir / "photo.jpg"
    base.write_bytes(b"base bytes")

    content = b"incoming bytes"
    h = hashlib.sha256(content).hexdigest()
    collide_4 = dup_dir / f"photo_{h[:4]}.jpg"
    collide_4.write_bytes(b"prefix 4 bytes")

    src_file = source_dir / "photo.jpg"
    src_file.write_bytes(content)
    move_to_duplicates(src_file, dup_dir, dry_run=False)

    assert not src_file.exists()
    assert base.read_bytes() == b"base bytes"
    assert collide_4.read_bytes() == b"prefix 4 bytes"
    assert (dup_dir / f"photo_{h[:8]}.jpg").read_bytes() == content


def test_broken_symlink_not_followed_at_target_or_dup_dest(
    source_dir: Path, dest_dir: Path, tmp_path: Path
):
    """Broken symlinks at target_path / dup dest are never followed and get suffixed."""
    missing_outside = tmp_path / "does_not_exist.jpg"

    # 1. resolve_conflict
    src_1 = source_dir / "photo1.jpg"
    content_1 = b"real photo 1"
    src_1.write_bytes(content_1)
    h1 = hashlib.sha256(content_1).hexdigest()
    target_dir = dest_dir / "2023" / "10"
    target_dir.mkdir(parents=True)
    broken_target = target_dir / "final.jpg"
    broken_target.symlink_to(missing_outside)

    cfg = SyncConfig(source_dir=source_dir, dest_dir=dest_dir, mode="copy")
    assert resolve_conflict(src_1, broken_target, cfg) == (
        target_dir / f"final_{h1[:4]}.jpg"
    )
    assert broken_target.is_symlink()

    # 2. move_to_duplicates
    dup_dir = tmp_path / "dups"
    dup_dir.mkdir()
    broken_dup = dup_dir / "photo2.jpg"
    broken_dup.symlink_to(missing_outside)
    src_2 = source_dir / "photo2.jpg"
    content_2 = b"real photo 2"
    src_2.write_bytes(content_2)
    h2 = hashlib.sha256(content_2).hexdigest()

    move_to_duplicates(src_2, dup_dir, dry_run=False)
    assert broken_dup.is_symlink()
    assert not src_2.exists()
    assert (dup_dir / f"photo2_{h2[:4]}.jpg").read_bytes() == content_2


def test_is_same_file_zero_inode_falls_back_to_resolved_path(tmp_path: Path):
    """When st_ino is 0 (e.g. virtual/SMB FS), fall back to resolved path equality."""
    from types import SimpleNamespace
    from src.processor import _is_same_file

    file_a = tmp_path / "a.jpg"
    file_b = tmp_path / "b.jpg"
    file_a.write_bytes(b"same")
    file_b.write_bytes(b"same")
    zero_stat = SimpleNamespace(st_ino=0, st_dev=1)

    alias_a = tmp_path / "." / "a.jpg"
    assert _is_same_file(file_a, zero_stat, alias_a, zero_stat) is True
    assert _is_same_file(file_a, zero_stat, file_b, zero_stat) is False
