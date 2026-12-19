import datetime
import logging
import mimetypes
from pathlib import Path
from typing import Optional

import pillow_heif
from hachoir.metadata import extractMetadata
from hachoir.parser import createParser
from PIL import Image

from src.utils import normalize_datetime

pillow_heif.register_heif_opener()

IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".dng", ".gif"}
)
VIDEO_EXTENSIONS: frozenset[str] = frozenset({".mp4", ".mov", ".avi", ".mkv"})


def get_media_date(file_path: Path) -> datetime.datetime:
    """
    Attempts to retrieve the original creation date of a media file.
    Priority:
    1. EXIF 'DateTimeOriginal' (Images; sub-IFD 0x8769 -> top-level -> 0x9004)
    2. Metadata 'Creation Date' (Videos)
    3. File System 'st_mtime' (Fallback)
    """
    suffix = file_path.suffix.lower()
    mime_type, _ = mimetypes.guess_type(file_path)

    date_taken: Optional[datetime.datetime] = None

    if suffix in IMAGE_EXTENSIONS or (mime_type and mime_type.startswith("image")):
        date_taken = _get_image_date(file_path)
    elif suffix in VIDEO_EXTENSIONS or (mime_type and mime_type.startswith("video")):
        date_taken = _get_video_date(file_path)

    if date_taken is not None:
        return normalize_datetime(date_taken)

    logging.debug(f"Metadata missing for {file_path}, using filesystem date.")
    timestamp = file_path.stat().st_mtime
    return datetime.datetime.fromtimestamp(timestamp)


def _get_image_date(file_path: Path) -> Optional[datetime.datetime]:
    """Extracts EXIF date using the public getexif() API."""
    try:
        with Image.open(file_path) as img:
            exif = img.getexif()
            if not exif:
                return None

            exif_ifd = exif.get_ifd(0x8769) if hasattr(exif, "get_ifd") else None
            # 0x9003 = DateTimeOriginal, 0x9004 = DateTimeDigitized
            candidates = (
                exif_ifd.get(0x9003) if exif_ifd else None,
                exif.get(0x9003),
                exif_ifd.get(0x9004) if exif_ifd else None,
            )

            for raw in candidates:
                if isinstance(raw, bytes):
                    raw = raw.decode("ascii", errors="ignore")
                if not isinstance(raw, str):
                    continue
                cleaned = raw.strip(" \t\r\n\x00")
                try:
                    return datetime.datetime.strptime(cleaned, "%Y:%m:%d %H:%M:%S")
                except ValueError:
                    continue
    except Exception as e:
        logging.warning(f"Error reading image metadata for {file_path}: {e}")
        return None

    return None


def _get_video_date(file_path: Path) -> Optional[datetime.datetime]:
    """Extracts Creation Date using Hachoir."""
    try:
        parser = createParser(str(file_path))
        if not parser:
            return None

        with parser:
            metadata = extractMetadata(parser)
            if not metadata:
                return None

            return metadata.get("creation_date")
    except Exception as e:
        logging.warning(f"Error reading video metadata for {file_path}: {e}")
        return None
