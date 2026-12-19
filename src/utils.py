import datetime
import hashlib
import logging
from pathlib import Path
from typing import Optional

IGNORED_DIR_NAMES: frozenset[str] = frozenset(
    {"@eadir", "#recycle", ".stfolder", ".stversions"}
)

IGNORED_FILE_NAMES: frozenset[str] = frozenset(
    {".ds_store", "thumbs.db", "desktop.ini", ".stfolder", ".stignore"}
)


def setup_logging(
    log_dir_name: str | Path = "/tmp/logs", log_file_name_prefix: str = "psort"
) -> Path:
    log_dir = Path(log_dir_name)
    log_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%m-%d-%Y_%H%M%S")
    log_file = log_dir / f"{log_file_name_prefix}_{timestamp}.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        force=True,
        handlers=[logging.FileHandler(log_file), logging.StreamHandler()],
    )
    logging.info(f"Logging initialized. Log file: {log_file}")
    return log_file


def normalize_datetime(dt: datetime.datetime) -> datetime.datetime:
    """Convert timezone-aware datetimes to naive local time."""
    if dt.tzinfo is not None:
        return dt.astimezone().replace(tzinfo=None)
    return dt


def is_ignored_dir(name: str) -> bool:
    """Return True if a directory name should be skipped during traversal."""
    return name.lower() in IGNORED_DIR_NAMES or name.startswith(".")


def is_ignored_file(name: str) -> bool:
    """Return True if a file name should be skipped during traversal."""
    lower = name.lower()
    return (
        lower in IGNORED_FILE_NAMES
        or name.startswith(".")
        or lower.startswith("~syncthing~")
    )


def calculate_sha256(file_path: Path) -> str:
    """Calculate the SHA256 hash of a file."""
    with open(file_path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def generate_target_filename(
    file_path: Path,
    date_taken: datetime.datetime,
    file_size: Optional[int] = None,
) -> str:
    """
    Generates filename: DDMonYYYY_HHMM[SizeLast5].ext
    Example: 02Sep2024_122339737.png
    """
    # Format the date: 02Sep2024_1223
    date_part = date_taken.strftime("%d%b%Y_%H%M")

    # Get last 5 digits of file size
    resolved_size = file_size if file_size is not None else file_path.stat().st_size
    size_part = str(resolved_size)[-5:]

    # Combine with original extension (converted to lowercase)
    return f"{date_part}{size_part}{file_path.suffix.lower()}"
