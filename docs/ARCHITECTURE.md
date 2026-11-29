# VMGET Architecture

## System overview

VMGET is a Python command-line application built around yt-dlp. The CLI resolves
user, configuration, and positional options into a typed download request. Core
download execution runs yt-dlp in an isolated worker process and translates
structured progress/error events back to the parent process.

```text
CLI/parser
  -> request and option precedence
  -> history/config validation
  -> downloader
  -> isolated yt-dlp worker
  -> filesystem + SQLite history
```

## Source layout

- `src/vmget/__main__.py`: module entry point and frozen-worker dispatch.
- `src/vmget/cli.py`: argparse setup, commands, precedence, validation, and output.
- `src/vmget/config.py`: format, quality, and shared defaults/constants.
- `src/vmget/user_config.py`: config discovery, TOML loading, validation, and samples.
- `src/vmget/models.py`: typed request and media/result models.
- `src/vmget/downloader.py`: download planning, yt-dlp options, progress, and concurrency.
- `src/vmget/ytdlp_worker.py`: isolated yt-dlp process and structured event protocol.
- `src/vmget/history.py`: local SQLite duplicate/history storage.
- `src/vmget/utils.py`: URL expansion/validation, filenames, and playlist parsing.
- `src/vmget/logging_utils.py`: structured JSON line logging configuration.
- `src/vmget/interactive.py`: interactive prompts.
- `tests/`: unit and subprocess coverage.

## Request flow

1. `cli.main()` parses arguments and dispatches `config`, `history`, `update`,
   interactive, or download modes.
2. `load_config()` chooses the first existing config from `VMGET_CONFIG` and
   platform-specific paths.
3. `_build_download_request()` combines URLs and resolves CLI, positional,
   config, and built-in values in documented precedence order.
4. `_run_download_request()` performs dry-run metadata extraction or executes
   one or multiple downloads.
5. Downloader code constructs yt-dlp options and sends a JSON request to the
   isolated worker.
6. Worker events are consumed for progress, warnings, rejection, and errors.
   Successful items are recorded in SQLite history.

## yt-dlp isolation

The parent process starts `vmget.ytdlp_worker` as a separate process. Frozen
PyInstaller builds use the executable's worker mode. Communication is newline-
delimited JSON over stdin/stdout, and worker stderr is suppressed to keep output
structured.

Keep the worker protocol backward-compatible when changing event or request
fields: the parent and worker are packaged together, but tests and independent
subprocess behavior make protocol changes especially important.

## Output and safety

Names from remote metadata are sanitized before filesystem use or terminal
display. URL diagnostics redact query credentials and tokens. Worker processes
are terminated on interruption, and subprocess groups are cleaned up on Windows
and POSIX.

## Testing boundaries

- Test pure parsing and validation in `tests/test_cli.py`,
  `tests/test_user_config.py`, and `tests/test_utils.py`.
- Test yt-dlp option construction and download planning in
  `tests/test_downloader.py`.
- Test the worker protocol and subprocess behavior in
  `tests/test_ytdlp_worker.py`.
- Mock network/download operations unless a test explicitly validates a public
  integration fixture.
