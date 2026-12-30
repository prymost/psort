import argparse
import datetime
import sys
from pathlib import Path

from src.processor import SyncConfig, process_media
from src.utils import setup_logging


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(
            f"invalid positive int value: '{value}'"
        ) from e
    if parsed < 1:
        raise argparse.ArgumentTypeError(
            f"must be a positive integer (>= 1), got {parsed}"
        )
    try:
        datetime.datetime.now() - datetime.timedelta(days=parsed)
    except OverflowError as e:
        raise argparse.ArgumentTypeError(
            f"value {parsed} is too large for a valid date range"
        ) from e
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="psort: Organize photos and videos by date metadata."
    )

    parser.add_argument(
        "--source",
        "-s",
        type=Path,
        required=True,
        help="Source directory containing media files.",
    )

    parser.add_argument(
        "--destination",
        "-d",
        type=Path,
        required=True,
        help="Destination directory for organized media.",
    )

    parser.add_argument(
        "--mode",
        "-m",
        choices=["copy", "move"],
        default="copy",
        help="Operation mode: 'copy' (default) or 'move'.",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate the process without making changes.",
    )

    parser.add_argument(
        "--duplicates-dir",
        type=Path,
        help="Directory to move duplicates to (only used in 'move' mode).",
    )

    parser.add_argument(
        "--older-than-days",
        type=_positive_int,
        default=None,
        metavar="DAYS",
        help=(
            "Only process files whose max(metadata date, mtime) is older "
            "than DAYS days (>= 1) before the current time."
        ),
    )

    parser.add_argument(
        "--log-dir",
        type=Path,
        default=Path("psort_logs"),
        help="Directory to write log files (default: ./psort_logs).",
    )

    return parser.parse_args()


def main() -> None:
    args = parse_args()

    # 1. Setup Logging
    try:
        log_file = setup_logging(log_dir_name=args.log_dir)
    except OSError as e:
        print(f"Error: Failed to initialize logging in '{args.log_dir}': {e}")
        sys.exit(1)
    print(f"Log file created at: {log_file}")

    # 2. Validate Paths
    if not args.source.exists():
        print(f"Error: Source directory '{args.source}' does not exist.")
        sys.exit(1)
    if not args.source.is_dir():
        print(f"Error: Source path '{args.source}' is not a directory.")
        sys.exit(1)

    src_resolved = args.source.resolve()
    dest_resolved = args.destination.resolve()
    dup_resolved = args.duplicates_dir.resolve() if args.duplicates_dir else None
    if src_resolved == dest_resolved:
        print("Error: Source and destination directories must not be the same.")
        sys.exit(1)
    if dup_resolved is not None and src_resolved == dup_resolved:
        print("Error: Source and duplicates directories must not be the same.")
        sys.exit(1)

    # 3. Create Configuration
    config = SyncConfig(
        source_dir=args.source,
        dest_dir=args.destination,
        mode=args.mode,
        dry_run=args.dry_run,
        duplicates_dir=args.duplicates_dir,
        older_than_days=args.older_than_days,
    )

    # 4. Run Processor
    try:
        process_media(config)
        print("Processing complete. Check logs for details.")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
