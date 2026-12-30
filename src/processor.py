import datetime
import logging
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from src.metadata import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, get_media_date
from src.utils import (
    calculate_sha256,
    generate_target_filename,
    is_ignored_dir,
    is_ignored_file,
    normalize_datetime,
)

HASH_PREFIX_LENGTHS: tuple[int, ...] = (4, 8, 16, 64)


@dataclass(frozen=True)
class SyncConfig:
    """Immutable configuration for the sync process."""

    source_dir: Path
    dest_dir: Path
    mode: str = "copy"
    dry_run: bool = False
    duplicates_dir: Optional[Path] = None
    older_than_days: Optional[int] = None
    reference_time: Optional[datetime.datetime] = None

    valid_extensions: frozenset[str] = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS

    def __post_init__(self) -> None:
        if self.older_than_days is not None and (
            isinstance(self.older_than_days, bool)
            or not isinstance(self.older_than_days, int)
            or self.older_than_days < 1
        ):
            raise ValueError("older_than_days must be a positive integer (>= 1)")


def _log_walk_error(err: OSError) -> None:
    logging.error(f"Failed to scan directory {err.filename}: {err}")


def _is_same_file(
    path_a: Path, st_a: os.stat_result, path_b: Path, st_b: os.stat_result
) -> bool:
    if st_a.st_ino != 0 and st_b.st_ino != 0:
        return st_a.st_dev == st_b.st_dev and st_a.st_ino == st_b.st_ino
    return path_a.resolve() == path_b.resolve()


def process_media(config: SyncConfig) -> None:
    """Main entry point to scan and process files."""
    logging.info(f"Starting processing: {config.source_dir} -> {config.dest_dir}")
    logging.info(f"Mode: {config.mode}, Dry Run: {config.dry_run}")

    if not config.source_dir.exists() or not config.source_dir.is_dir():
        logging.error(f"Source directory not found: {config.source_dir}")
        return

    source_resolved = config.source_dir.resolve()
    dest_resolved = config.dest_dir.resolve()
    dup_resolved = config.duplicates_dir.resolve() if config.duplicates_dir else None

    if source_resolved == dest_resolved:
        logging.error("Source and destination directories must not be the same.")
        return
    if dup_resolved is not None and source_resolved == dup_resolved:
        logging.error("Source and duplicates directories must not be the same.")
        return

    cutoff_date: Optional[datetime.datetime] = None
    if config.older_than_days is not None:
        now = (
            normalize_datetime(config.reference_time)
            if config.reference_time is not None
            else datetime.datetime.now()
        )
        try:
            cutoff_date = now - datetime.timedelta(days=config.older_than_days)
        except OverflowError as e:
            raise ValueError(
                f"older_than_days={config.older_than_days} is too large"
            ) from e
        logging.info(
            f"Age cutoff: older than {config.older_than_days} day(s) "
            f"(before {cutoff_date})"
        )

    excluded_dirs = {
        d
        for d in (dest_resolved, dup_resolved)
        if d is not None and d.is_relative_to(source_resolved)
    }

    for dirpath, dirnames, filenames in config.source_dir.walk(
        follow_symlinks=False, on_error=_log_walk_error
    ):
        kept_dirs: list[str] = []
        for dirname in dirnames:
            dir_path = dirpath / dirname
            if is_ignored_dir(dirname) or dir_path.is_symlink():
                continue
            if (
                excluded_dirs
                and source_resolved / dir_path.relative_to(config.source_dir)
                in excluded_dirs
            ):
                continue
            kept_dirs.append(dirname)
        dirnames[:] = kept_dirs

        for filename in filenames:
            if is_ignored_file(filename):
                continue
            file_path = dirpath / filename
            if file_path.suffix.lower() not in config.valid_extensions:
                continue
            try:
                st = file_path.lstat()
            except OSError as e:
                logging.error(f"Failed to stat {file_path}: {e}")
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            process_single_file(
                file_path, config, cutoff_date=cutoff_date, source_stat=st
            )


def process_single_file(
    source_path: Path,
    config: SyncConfig,
    cutoff_date: Optional[datetime.datetime] = None,
    source_stat: Optional[os.stat_result] = None,
) -> None:
    try:
        st = source_stat if source_stat is not None else source_path.stat()

        # 1. Short-circuit on mtime before parsing metadata when cutoff is set
        mtime_dt: Optional[datetime.datetime] = None
        if cutoff_date is not None:
            mtime_dt = datetime.datetime.fromtimestamp(st.st_mtime)
            if mtime_dt >= cutoff_date:
                logging.info(
                    f"Skipping {source_path}: mtime {mtime_dt} "
                    f"is not before {cutoff_date}"
                )
                return

        # 2. Extract Date
        date_taken = get_media_date(source_path)

        # 3. Enforce cutoff date against max(date_taken, mtime)
        if cutoff_date is not None and mtime_dt is not None:
            effective_date = max(date_taken, mtime_dt)
            if effective_date >= cutoff_date:
                logging.info(
                    f"Skipping {source_path}: effective date {effective_date} "
                    f"is not before {cutoff_date}"
                )
                return

        # 4. Determine Destination Path: Dest / YYYY / MM
        year_folder = date_taken.strftime("%Y")
        month_folder = date_taken.strftime("%m")
        target_dir = config.dest_dir / year_folder / month_folder

        # 5. Generate Filename
        target_filename = generate_target_filename(
            source_path, date_taken, file_size=st.st_size
        )
        target_path = target_dir / target_filename

        # 6. Handle Conflicts (Target already exists)
        final_target_path = resolve_conflict(
            source_path, target_path, config, source_stat=st
        )

        if not final_target_path:
            # File was determined to be a duplicate or same file
            return

        # 7. Perform Action (Copy/Move)
        perform_action(source_path, final_target_path, config)

    except Exception as e:
        logging.error(f"Failed to process {source_path}: {e}")


def resolve_conflict(
    source_path: Path,
    target_path: Path,
    config: SyncConfig,
    source_stat: Optional[os.stat_result] = None,
) -> Optional[Path]:
    """
    Checks if target exists using lstat() (never following symlinks).
    Returns None if duplicate is handled (skipped/moved) or same file.
    Returns Path where the file should be saved if content is different.
    """
    try:
        target_stat = target_path.lstat()
    except FileNotFoundError:
        return target_path

    resolved_source_stat = (
        source_stat if source_stat is not None else source_path.stat()
    )

    source_hash: Optional[str] = None
    if not stat.S_ISLNK(target_stat.st_mode):
        if _is_same_file(source_path, resolved_source_stat, target_path, target_stat):
            logging.info(
                f"Source and target are the same file, skipping: {source_path}"
            )
            return None

        # Conflict detected! Compare sizes before hashing.
        logging.info(f"Conflict detected for {target_path.name}. Checking hashes...")

        if target_stat.st_size == resolved_source_stat.st_size:
            source_hash = calculate_sha256(source_path)
            target_hash = calculate_sha256(target_path)
            if source_hash == target_hash:
                logging.info("Files are identical.")
                handle_identical_duplicate(
                    source_path,
                    config,
                    source_stat=resolved_source_stat,
                    source_hash=source_hash,
                )
                return None

    # Content is different or target is a symlink: rename source file to keep both
    logging.info("Files have same name but different content. Renaming...")
    if source_hash is None:
        source_hash = calculate_sha256(source_path)

    for prefix_len in HASH_PREFIX_LENGTHS:
        short_hash = source_hash[:prefix_len]
        candidate = (
            target_path.parent / f"{target_path.stem}_{short_hash}{target_path.suffix}"
        )
        try:
            candidate_stat = candidate.lstat()
        except FileNotFoundError:
            return candidate
        if stat.S_ISLNK(candidate_stat.st_mode):
            continue
        if _is_same_file(source_path, resolved_source_stat, candidate, candidate_stat):
            logging.info(
                f"Source and target are the same file, skipping: {source_path}"
            )
            return None
        if (
            candidate_stat.st_size == resolved_source_stat.st_size
            and calculate_sha256(candidate) == source_hash
        ):
            logging.info("Files are identical.")
            handle_identical_duplicate(
                source_path,
                config,
                source_stat=resolved_source_stat,
                source_hash=source_hash,
            )
            return None

    raise RuntimeError(f"Could not resolve filename conflict for {target_path}")


def handle_identical_duplicate(
    source_path: Path,
    config: SyncConfig,
    source_stat: Optional[os.stat_result] = None,
    source_hash: Optional[str] = None,
) -> None:
    """Dispatches duplicate handling logic based on mode."""
    if config.mode == "copy":
        logging.info(f"Skipping duplicate: {source_path}")
    elif config.mode == "move":
        handle_duplicate_move(
            source_path,
            config,
            source_stat=source_stat,
            source_hash=source_hash,
        )


def handle_duplicate_move(
    source_path: Path,
    config: SyncConfig,
    source_stat: Optional[os.stat_result] = None,
    source_hash: Optional[str] = None,
) -> None:
    """Decides whether to move duplicate to specific folder or delete it."""
    if config.duplicates_dir:
        move_to_duplicates(
            source_path,
            config.duplicates_dir,
            config.dry_run,
            source_stat=source_stat,
            source_hash=source_hash,
        )
    else:
        delete_source(source_path, config.dry_run)


def move_to_duplicates(
    source_path: Path,
    target_dir: Path,
    dry_run: bool,
    source_stat: Optional[os.stat_result] = None,
    source_hash: Optional[str] = None,
) -> None:
    """Moves source file to duplicates dir without overwriting or following links."""
    if dry_run:
        logging.info(f"[DRY RUN] Would move duplicate to {target_dir}")
        return

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        dest = target_dir / source_path.name
        try:
            dest_stat = dest.lstat()
        except FileNotFoundError:
            logging.info(f"Moving duplicate to {dest}")
            shutil.move(source_path, dest)
            return

        resolved_source_stat = (
            source_stat if source_stat is not None else source_path.stat()
        )
        current_hash = source_hash
        if not stat.S_ISLNK(dest_stat.st_mode):
            if _is_same_file(source_path, resolved_source_stat, dest, dest_stat):
                logging.info(
                    f"Source and duplicate target are the same file, skipping: "
                    f"{source_path}"
                )
                return

            if dest_stat.st_size == resolved_source_stat.st_size:
                if current_hash is None:
                    current_hash = calculate_sha256(source_path)
                if calculate_sha256(dest) == current_hash:
                    logging.info(
                        f"Duplicate already exists at {dest}. Removing {source_path}"
                    )
                    source_path.unlink()
                    return

        if current_hash is None:
            current_hash = calculate_sha256(source_path)

        for prefix_len in HASH_PREFIX_LENGTHS:
            candidate = (
                target_dir / f"{dest.stem}_{current_hash[:prefix_len]}{dest.suffix}"
            )
            try:
                candidate_stat = candidate.lstat()
            except FileNotFoundError:
                logging.info(f"Moving duplicate to {candidate}")
                shutil.move(source_path, candidate)
                return
            if stat.S_ISLNK(candidate_stat.st_mode):
                continue
            if _is_same_file(
                source_path, resolved_source_stat, candidate, candidate_stat
            ):
                logging.info(
                    f"Source and duplicate target are the same file, skipping: "
                    f"{source_path}"
                )
                return
            if (
                candidate_stat.st_size == resolved_source_stat.st_size
                and calculate_sha256(candidate) == current_hash
            ):
                logging.info(
                    f"Duplicate already exists at {candidate}. Removing {source_path}"
                )
                source_path.unlink()
                return

        logging.error(
            f"Could not resolve duplicate filename collision for {source_path} "
            f"in {target_dir}; leaving source untouched."
        )
    except Exception as e:
        logging.error(f"Failed to move duplicate {source_path}: {e}")


def delete_source(source_path: Path, dry_run: bool) -> None:
    """Deletes the source file (used when no duplicates dir is provided)."""
    logging.warning(
        "Duplicate detected but no duplicates_dir set. "
        f"Deleting source {source_path}"
    )
    if not dry_run:
        try:
            source_path.unlink()
        except Exception as e:
            logging.error(f"Failed to delete {source_path}: {e}")


def perform_action(source: Path, dest: Path, config: SyncConfig) -> None:
    if config.dry_run:
        logging.info(f"[DRY RUN] {config.mode.upper()} {source} -> {dest}")
        return

    # Ensure parent dir exists
    dest.parent.mkdir(parents=True, exist_ok=True)

    if config.mode == "copy":
        shutil.copy2(source, dest)
        logging.info(f"Copied to {dest}")
    elif config.mode == "move":
        shutil.move(source, dest)
        logging.info(f"Moved to {dest}")
