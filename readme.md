# VMGET

A fast and simple command-line tool for downloading videos and audio from YouTube and 1000+ other sites, powered by [yt-dlp](https://github.com/yt-dlp/yt-dlp).

## Features

- Download videos in multiple formats (MP4, WebM, MKV)
- Extract audio in various formats (MP3, M4A, FLAC, WAV, AAC, Opus)
- Support for playlists with selective downloading
- Quality selection from 360p to 4K
- Colored terminal output for better readability
- Interactive mode for easy use
- Configuration file support for default settings
- Progress bar with download speed and ETA
- Thumbnail saving option
- Resumable downloads and a download archive to skip previously downloaded items
- Structured JSON diagnostic logs with verbose and quiet modes
- Audio bitrate selection, subtitle download/embedding, and embedded metadata/artwork
- Concurrent URL and fragment downloads, bandwidth limits, proxy, and browser cookies
- Download history with automatic duplicate detection
- JSON output and dry-run inspection
- Configuration initialization and yt-dlp updating commands

## Installation

### From PyPI

```bash
pip install vmget
```

### From Source

```bash
git clone https://github.com/abhinayjangde/vmget.git
cd vmget
pip install -e .
```

### Build Executable

```bash
pip install pyinstaller
pyinstaller --onefile --name vmget src/vmget/__main__.py
```

### Verifying Release Builds

After downloading the release executables and `SHA256SUMS`, verify their checksums:

```bash
sha256sum -c SHA256SUMS
```

Verify the executable's signed build provenance with GitHub CLI:

```bash
gh attestation verify vmget-linux-amd64 --repo abhinayjangde/vmget
```

## Requirements

- Python 3.11 or higher
- FFmpeg (required for audio extraction and some video conversions)

### Installing FFmpeg

- **Windows**: Download from https://ffmpeg.org/download.html and add to PATH
- **macOS**: `brew install ffmpeg`
- **Linux**: `sudo apt install ffmpeg` or `sudo dnf install ffmpeg`

## Usage

### Terminal demo

![VMGET terminal demo](docs/assets/vmget-demo.svg)

### Basic Usage

```bash
# Download video (defaults to MP4 @ 720p)
vmget "https://www.youtube.com/watch?v=VIDEO_ID"

# Download with specific format and quality
vmget "https://www.youtube.com/watch?v=VIDEO_ID" mp4 1080p

# Download audio only
vmget "https://www.youtube.com/watch?v=VIDEO_ID" mp3
```

### Interactive Mode

Run without arguments to enter interactive mode:

```bash
vmget
```

Or use the `-i` flag:

```bash
vmget -i
```

Interactive mode will prompt you for:
- Video URL
- Download type (video/audio)
- Format and quality
- Output directory
- Thumbnail option

### Using Flags

```bash
# Specify format and quality with flags
vmget "URL" -F mp4 -q 1080p

# Specify output directory
vmget "URL" mp4 720p -o ./downloads

# Save thumbnail
vmget "URL" mp4 --thumbnail

# Set audio bitrate, download/embed subtitles, and embed media metadata/artwork
vmget "URL" mp3 --audio-quality 320K
vmget "URL" mp4 --embed-subs --sub-langs "en.*,fr" --embed-metadata --embed-thumbnail

# Download several URLs concurrently, or limit bandwidth
vmget "URL1" "URL2" --concurrent-downloads 2 --concurrent-fragments 4
vmget "URL" --limit-rate 2M --proxy http://127.0.0.1:8080

# Use browser cookies for authenticated content
vmget "URL" --cookies-from-browser firefox

# Inspect without downloading, or emit a JSON result
vmget "URL" --dry-run --json
vmget "URL" --json

# Resume is enabled by default; disable it if needed
vmget "URL" mp4 --no-resume

# Skip items recorded in a download archive
vmget "URL" mp4 --download-archive ./downloaded.txt

# Disable progress bar
vmget "URL" mp4 --no-progress

# Emit structured diagnostic logs
vmget "URL" mp4 --verbose

# Suppress normal output while preserving errors
vmget "URL" mp4 --quiet

# Initialize settings, inspect download history, or update yt-dlp
vmget config init
vmget history
vmget history --json
vmget update
```

`--audio-quality` accepts a bitrate such as `128K`, `192K`, or `320K`, or a
yt-dlp VBR quality level from `0` to `10`. Use `--subtitles` to save subtitle
files; `--embed-subs` downloads and embeds them in the media. Thumbnail embedding
and subtitle embedding require FFmpeg. `--concurrent-downloads` controls
simultaneous URLs, while `--concurrent-fragments` controls parallel fragments
within a URL. Both accept values from 1 to 32. Completed downloads are recorded
in a local SQLite history and are skipped if requested again; partial playlist
selections are not treated as a completed playlist.

### Multiple URLs

```bash
# Multiple URLs on command line
vmget "URL1" "URL2" "URL3" -F mp4 -q 720p

# Read URLs from file
vmget -f urls.txt -F mp4 -q 720p
```

### Playlist Downloads

```bash
# Download entire playlist
vmget "https://www.youtube.com/playlist?list=PLAYLIST_ID" mp4 720p

# Download specific items from playlist
vmget "https://www.youtube.com/playlist?list=PLAYLIST_ID" mp4 --items 1-5,10

# Skip playlist, download only the video
vmget "https://www.youtube.com/watch?v=ID&list=PLAYLIST" mp4 --no-playlist
```

### Audio Formats

```bash
vmget "URL" mp3    # MP3 (most compatible)
vmget "URL" m4a    # M4A (AAC audio)
vmget "URL" flac   # FLAC (lossless)
vmget "URL" wav    # WAV (uncompressed)
vmget "URL" opus   # Opus (efficient)
vmget "URL" aac    # AAC
```

### Video Formats

```bash
vmget "URL" mp4    # MP4 (most compatible)
vmget "URL" webm   # WebM
vmget "URL" mkv    # MKV (Matroska)
```

### Quality Options

- `360p` - Low quality
- `480p` - Standard definition
- `720p` - HD (default)
- `1080p` - Full HD
- `1440p` - 2K
- `2160p` - 4K
- `best` - Best available quality

## Configuration File

Create a configuration file to set default options. VMGET looks for config files in these locations (in order):

1. `$VMGET_CONFIG` environment variable
2. `~/.config/vmget/config.toml` (Linux/macOS)
3. `%APPDATA%\vmget\config.toml` (Windows)
4. `~/.vmgetrc`
5. `~/vmget.toml`

### Sample Configuration

Run `vmget --show-config` to see the sample configuration:

```toml
# VMGET Configuration File

# Default output format (mp4, webm, mkv, mp3, m4a, wav, flac, aac, opus)
format = "mp4"

# Default video quality (360p, 480p, 720p, 1080p, 1440p, 2160p, best)
quality = "720p"

# Default output directory (use ~ for home directory)
# output_dir = "~/Videos/vmget"

# Show progress bar during download
show_progress = true

# Save video thumbnail as JPG file
thumbnail = false
```

### Configuration and precedence

VMGET resolves options from the highest-priority source down to its built-in
defaults. Positional format and quality values are accepted anywhere in the
argument list, but named options take priority over positional values.

| Setting | Precedence (highest to lowest) |
|---|---|
| Format | `-F` / `--format` → positional format (`mp4`, `mp3`, etc.) → config `format` → `mp4` |
| Quality | `-q` / `--quality` → positional quality (`720p`, `best`, etc.) → config `quality` → `720p` |
| Output directory | `-o` / `--output` → config `output_dir` or `output` → current directory |
| Audio quality | `--audio-quality` → config `audio_quality` → `192` |
| Concurrency | `--concurrent-downloads` / `--concurrent-fragments` → matching config keys → `1` |
| Network | `--limit-rate`, `--proxy`, or `--cookies-from-browser` → matching config key → unset |
| Subtitles | `--subtitles` or `--embed-subs` enables the corresponding behavior; config booleans provide defaults |
| Thumbnail/metadata | Feature flags enable behavior; config booleans provide defaults |
| Progress | Disabled by `--no-progress`, `--quiet`, or config `show_progress = false` |
| Resume | Disabled only by `--no-resume`; otherwise resumable downloads are enabled |
| Playlist selection | `--items` is used only when `--no-playlist` is not set |
| URLs | Command-line URLs and `--file` URLs are combined; invalid URLs are skipped |

Boolean config options are defaults, not a way to negate a positive CLI flag.
For example, `--thumbnail` stays enabled even when `thumbnail = false` in the
config. `--no-playlist`, `--no-progress`, and `--no-resume` are explicit
disable/override flags.

Only the first existing config file is loaded. Locations are checked in this
order:

1. `VMGET_CONFIG`
2. `$XDG_CONFIG_HOME/vmget/config.toml` or `~/.config/vmget/config.toml`
3. `~/.vmgetrc`
4. `~/vmget.toml`

On Windows, VMGET checks `VMGET_CONFIG`, then
`%APPDATA%\vmget\config.toml`, `~/vmget.toml`, and `~/.vmgetrc`.

Invalid config values are reported and reset individually to built-in
defaults. A malformed or unreadable config falls through to the next existing
candidate. Run `vmget --show-config` to print a complete sample.

## Command Reference

```
usage: vmget [-h] [-F FORMAT] [-q QUALITY] [-f FILE] [-o DIR] [--items RANGE]
             [--no-resume] [--download-archive FILE] [--no-playlist]
             [--no-progress] [--verbose | --quiet] [--thumbnail] [-i]
             [--show-config] [-v]
             [url ...]

positional arguments:
  url                   URL(s) to download; positional format and quality may appear anywhere

options:
  -h, --help            Show help message and exit
  -F, --format FORMAT   Output format (mp4, webm, mkv, mp3, m4a, wav, flac, aac, opus)
  -q, --quality QUALITY Video quality (360p, 480p, 720p, 1080p, 1440p, 2160p, best)
  -f, --file FILE       Read URLs from a file (one URL per line)
  -o, --output DIR      Output directory for downloaded file(s)
  --items RANGE         Playlist items to download (e.g., '1-3,5,7-10')
  --no-resume           Do not resume partially downloaded files
  --download-archive FILE
                        File recording downloaded items to skip on future runs
  --no-playlist         Download only the video, not the playlist
  --no-progress         Disable progress bar display
  --verbose             Emit structured diagnostic logs as JSON lines
  --quiet               Suppress normal output while preserving errors
  --thumbnail           Save video thumbnail as JPG file
  -i, --interactive     Run in interactive mode
  --show-config         Show sample configuration file and exit
  -v, --version         Show version number and exit
```

## Supported Sites

VMGET supports 1000+ sites through yt-dlp, including:

- YouTube (videos, playlists, channels)
- Vimeo
- Twitter/X
- TikTok
- Instagram
- Facebook
- SoundCloud
- Bandcamp
- Twitch
- Reddit
- And many more!

See the full list at: https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md

## Examples

```bash
# Download a YouTube video in 1080p
vmget "https://www.youtube.com/watch?v=dQw4w9WgXcQ" mp4 1080p

# Download audio from a video
vmget "https://www.youtube.com/watch?v=dQw4w9WgXcQ" mp3

# Download a playlist to a specific folder
vmget "https://www.youtube.com/playlist?list=PLrAXtmErZgOe..." mp4 720p -o ~/Music/Playlist

# Download first 5 videos from a playlist
vmget "https://www.youtube.com/playlist?list=PLrAXtmErZgOe..." mp4 --items 1-5

# Download from Twitter
vmget "https://twitter.com/user/status/123456789" mp4 best

# Download audio from SoundCloud
vmget "https://soundcloud.com/artist/track" mp3

# Interactive mode for guided download
vmget -i
```

## Output

VMGET provides colored output for better readability:

- **Green**: Success messages
- **Red**: Error messages  
- **Blue**: Informational messages
- **Yellow**: Warnings
- **Cyan**: Highlighted information

Before downloading, VMGET displays:
- Video title
- Channel/uploader name
- Duration
- Approximate file size

After completion, it shows:
- Success confirmation
- Output directory path
- Downloaded filename

Output filenames include the media ID to avoid collisions between different
videos with the same title. Playlist item ranges are checked for valid syntax
and, when the playlist size is available, against its item count before the
download starts. Invalid URLs are reported and skipped before downloading.

## Troubleshooting

### FFmpeg problems

FFmpeg is required for audio extraction and for subtitle, metadata, or thumbnail
embedding. If VMGET reports "FFmpeg not found in PATH":

1. Install FFmpeg with your package manager or the official installer.
2. Open a new terminal and run `ffmpeg -version`.
3. Confirm `ffmpeg` and `ffprobe` are both on `PATH`.
4. Use `vmget "URL" mp3 --dry-run` first if you only want to verify extraction
   options.

Windows users who extracted FFmpeg manually must add its `bin` directory to
the user or system `PATH`. macOS/Homebrew and Linux package installations
usually configure this automatically.

### Cookie and login problems

Use cookies only for media you are authorized to access:

```bash
vmget "URL" --cookies-from-browser firefox
vmget "URL" --cookies-from-browser chrome
```

Supported browser names depend on the installed yt-dlp and platform. Close the
browser before reading cookies if the browser reports a locked or inaccessible
cookie database. Do not commit cookie exports or share a cookies file. VMGET
does not store browser credentials itself.

If an account or browser cookie is rejected:

- Verify that the target site is available to the account in your browser.
- Update yt-dlp with `vmget update` or `pip install --upgrade yt-dlp`.
- Try a browser profile that is logged in, but remain within the site's terms.
- Fall back to `--dry-run --verbose` to confirm that authentication reaches
  metadata extraction without starting a download.

### Blocked, restricted, or unavailable sites

Use `--verbose` to retain structured yt-dlp diagnostics and `--json` for
machine-readable output:

```bash
vmget "URL" --dry-run --verbose
```

Check that the URL is public or authorized, not expired, and is not restricted
by geography or a network allowlist. VMGET is not a bypass mechanism. If a
workplace or ISP blocks the service, use an approved network or proxy. If
yt-dlp is outdated, update it; if the site changed its extractor, an upstream
yt-dlp release or extractor fix may be required.

### Quality not available

If the requested quality is unavailable, VMGET follows its format-specific
fallback chain and downloads the best allowed or compatible stream. Use
`--quality best` to request the highest available quality.

### Invalid config or slow startup

- Run `vmget --show-config` to inspect the sample.
- Run `vmget config init` to create a config in the supported location.
- Remove an invalid key or use `--show-config` for valid names and values.
- For a custom config path, set `VMGET_CONFIG=/absolute/path/config.toml`
  (PowerShell: `$env:VMGET_CONFIG="C:\path\config.toml"`).

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) for the
development setup and [the architecture guide](docs/ARCHITECTURE.md) for the
code layout and extension points.

- Run tests with `uv run pytest tests/`
- Run lint with `uv run ruff check .`
- Run type checks with `uv run --extra dev mypy`
- Keep focused changes covered by tests
- The default pytest configuration enforces at least 80% total coverage

## Versioning and Releases

VMGET follows Semantic Versioning. Release and tag policies are documented in
[RELEASING.md](RELEASING.md). A chronological summary of published changes is
available in [CHANGELOG.md](CHANGELOG.md).

## License

MIT License - see LICENSE file for details.

## Author

Created by [Abhinay Jangde](https://github.com/abhinayjangde)

## Links

- Repository: https://github.com/abhinayjangde/vmget
- Issues: https://github.com/abhinayjangde/vmget/issues
- yt-dlp: https://github.com/yt-dlp/yt-dlp

## Website

The project website is a dependency-free static site in [`docs/`](docs/). To publish it with GitHub Pages:

1. Open **Settings → Pages** in the repository.
2. Select **Deploy from a branch**, choose `main`, and select `/docs` as the folder.
3. If you have a custom domain, enter it in the Pages settings. GitHub will create the `CNAME` file for the configured domain.

The site is intentionally self-contained, so no Node.js setup or build command is required.
