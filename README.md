# psort (Photo Sort)

This is a personal script I wrote to help organize my photo and video collection. It's a Python migration of an [old PowerShell script](https://github.com/n2501r/spiderzebra/blob/master/PowerShell/Media_Sync.ps1) I used to use. I'm sharing it here in case anyone else finds it useful for their own library.

The code was generated with the help of AI and reviewed to ensure it works as intended.

## What it does

The script scans a source folder and organizes media into a structure like `Destination/YYYY/MM/`.

- **Sorting**: Uses EXIF data for photos (including HEIC/HEIF via `pillow-heif` and EXIF sub-IFD `0x8769`) and creation metadata for videos, falling back to file modification time.
- **Supported Extensions**:
  - Images: `.jpg`, `.jpeg`, `.png`, `.heic`, `.heif`, `.webp`, `.dng`, `.gif`
  - Videos: `.mp4`, `.mov`, `.avi`, `.mkv`
- **Built-in Ignore Filters**: Automatically skips and leaves untouched:
  - Directories: `@eaDir`, `#recycle`, `.stfolder`, `.stversions`, and any dot-prefixed directory (as well as symlinks and nested `--destination` / `--duplicates-dir` directories).
  - Files: `.DS_Store`, `Thumbs.db`, `desktop.ini`, `.stfolder`, `.stignore`, `.syncthing.*.tmp`, `~syncthing~*`, and any dot-prefixed file (such as `._*` AppleDouble files) or symlink.
- **Age Cutoff (`--before-current-month`)**: Only processes files where `max(sort_date, mtime)` is strictly before `YYYY-MM-01 00:00:00` of the current month (in January, this rolls over cleanly to include through December 31 `23:59:59` of the previous year). Using `max(sort_date, mtime)` prevents recently modified or transferred files with old EXIF dates from being moved prematurely.
- **Duplicates**: If two files are identical (checked via file size then SHA-256), it skips them in `copy` mode, or moves them to `--duplicates-dir` (renaming with a SHA-256 suffix on name collisions so nothing is overwritten) / deletes the source in `move` mode. Running with `--source` equal to `--destination` or `--duplicates-dir` is refused to prevent self-overwrite or self-deletion.
- **Collisions**: If two different files have the same generated name, it appends a short SHA-256 prefix (4 chars, escalating to 8, 16, or 64 if needed) so nothing is overwritten. Re-running against an already-suffixed identical file deduplicates idempotently.
- **Safety**: Includes a `--dry-run` flag to see what would happen before any files are actually touched.
- **Logging (`--log-dir`)**: Writes timestamped log files to `--log-dir` (defaults to `./psort_logs`).

**Note on OS Support:** I personally use and test this on Linux and inside a Linux-based Dev Container. While it is designed to be cross-platform and is built for Windows and macOS via GitHub Actions, I have not personally tested those binaries.

## CLI Contract

Intended to remain stable across future implementations (including a drop-in Rust replacement).

### Flags & Defaults

| Flag | Short | Type | Default | Description |
| --- | --- | --- | --- | --- |
| `--source` | `-s` | Path | *(required)* | Source directory containing media files (must exist and be a directory). |
| `--destination` | `-d` | Path | *(required)* | Destination root directory for organized media. |
| `--mode` | `-m` | `copy` \| `move` | `copy` | Operation mode: copy files or move them out of source. |
| `--dry-run` | | Flag | `false` | Simulate operations without modifying files or creating destination folders. |
| `--duplicates-dir` | | Path | `None` | Move identical duplicates here (used only in `move` mode; otherwise deleted). |
| `--before-current-month` | | Flag | `false` | Process only files where `max(sort_date, mtime) < first_day_of_current_month 00:00:00`. |
| `--log-dir` | | Path | `./psort_logs` | Directory where timestamped `psort_MM-DD-YYYY_HHMMSS.log` files are written. |

### Exit Codes

- `0`: Processing completed successfully (individual per-file errors are logged without aborting the batch).
- `1`: Validation or fatal runtime error (e.g., missing `--source`, `--source` is not a directory, unexpected error).
- `2`: Invalid CLI arguments (standard `argparse` usage error).

### Date Priority & Timezone Handling

CLI directory traversal filters strictly to the listed 8 image + 4 video extensions (case-insensitive). MIME-type detection applies only when calling `get_media_date()` directly.

1. Images (`.jpg`, `.jpeg`, `.png`, `.heic`, `.heif`, `.webp`, `.dng`, `.gif`):
   1. EXIF sub-IFD `0x8769` -> `0x9003` (`DateTimeOriginal`)
   2. Top-level EXIF `0x9003` (`DateTimeOriginal`)
   3. EXIF sub-IFD `0x8769` -> `0x9004` (`DateTimeDigitized`)
   Trailing NUL bytes (`\x00`) and surrounding whitespace are stripped before parsing `%Y:%m:%d %H:%M:%S`; invalid or blank tags fall through to the next candidate. Byte values are decoded as ASCII.
   - **Format caveat (`.dng`)**: `.dng` uses Pillow's TIFF/EXIF reader and falls back to `st_mtime` for compressed or ProRAW DNGs unsupported by Pillow.
2. Videos (`.mp4`, `.mov`, `.avi`, `.mkv`): creation date metadata via Hachoir.
3. Fallback: filesystem modification time (`st_mtime`).

Any timezone-aware metadata timestamp (including timezone-aware video timestamps) is converted to naive local time before comparison and formatting. Hachoir's naive video timestamps are treated as local wall-clock time.

### Output Layout & Naming

- Folder layout: `<destination>/YYYY/MM/`
- Filename format: `DDMonYYYY_HHMM[SizeLast5].ext`
  - Example: `02Sep2024_122339737.png` (extension always lowercased; last 5 digits of byte size without zero-padding).
- Hash-collision suffix: `<stem>_<sha256[:N]>.<ext>` where `N` tries `4`, `8`, `16`, `64`.

## Setup

### Option A: Dev Container (Recommended)
This project includes a `.devcontainer` configuration. If you use VS Code, you can simply open the folder and click **"Reopen in Container"**. This will automatically set up Python, Poetry, and all dependencies for you in an isolated environment.

### Option B: Manual Setup
If you prefer to run it locally without containers:

1.  **Install Poetry:** Follow the instructions at [python-poetry.org](https://python-poetry.org/).
2.  **Clone the repository:**
    ```bash
    git clone https://github.com/prymost/psort.git
    cd psort
    ```
3.  **Install Dependencies:**
    ```bash
    poetry install
    ```

## 🏗️ Building as a standalone binary

If you want to run this tool on a machine without Python or Poetry installed, you can build it as a single executable file.

### Download Pre-built Binaries
The easiest way is to download the latest binary for your operating system (Windows, Linux, or macOS) from the **[Releases](../../releases)** page on GitHub. These are automatically built on every release.

#### Quick Install (Linux)
You can download and install the latest release with a single command:
```bash
sudo curl -L -o /usr/local/bin/psort https://github.com/prymost/psort/releases/latest/download/psort-linux && sudo chmod +x /usr/local/bin/psort
```

### Manual Build
**Note:** PyInstaller builds a binary for the OS it is running on. Building in the Dev Container produces a Linux binary.

1.  **Build the binary:**
    ```bash
    ./scripts/build.sh
    ```
2.  **Run the binary:**
    ```bash
    ./dist/psort --help
    ```

## 🛠️ Usage

### Basic examples

**Test without making changes (Dry Run):**
Always a good idea to run this first!
```bash
psort -s ./my_camera_dump -d ./my_photos --dry-run
```

**Copy and sort files:**
Safely copies files from source to destination, organizing them by date.
```bash
psort -s ./input_folder -d ./organized_photos
```

**Move files and separate duplicates:**
Moves files instead of copying. If a duplicate is found, it's moved to a separate folder instead of being deleted or skipped.
```bash
psort -s ./input_folder -d ./organized_photos --mode move --duplicates-dir ./duplicates
```

**Monthly batch run (only prior months, custom log dir):**
```bash
psort -s ./inbox -d ./library --mode move --before-current-month --log-dir /var/log/psort
```

### Running from Source
If you are developing or haven't installed the binary, you can run the script directly using Poetry:
```bash
poetry run python src/main.py -s ./source -d ./dest --dry-run
```

## 🧪 Development

**CI/CD:** Every push to `main` or Pull Request triggers a GitHub Action that runs the full test suite and checks for linting/formatting errors.

```bash
# Run tests
poetry run pytest tests

# Check formatting
poetry run black .
poetry run flake8
```

## Structure

- `src/main.py`: Entry point and CLI arguments.
- `src/processor.py`: The logic for scanning and sorting.
- `src/metadata.py`: Reading dates from images and videos.
- `src/utils.py`: Hashing, naming, ignore filters, datetime normalization, and logging helpers.
