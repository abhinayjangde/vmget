# Contributing to VMGET

Thank you for helping improve VMGET. Start with a small, focused change and
open an issue for large behavior or distribution changes before implementation.

## Development setup

Requirements:

- Python 3.11 or newer
- `uv`
- FFmpeg for testing audio and media-embedding behavior

Install the project and development dependencies:

```powershell
uv sync --locked --all-extras
```

Run the CLI directly from the checkout:

```powershell
uv run vmget --help
```

## Before submitting

Run the focused suite and then the repository-wide checks:

```powershell
uv run pytest tests/
uv run ruff check .
uv run --extra dev mypy
```

The default pytest configuration requires at least 80% overall coverage.
Contributions should add or update tests for changed behavior, especially CLI
precedence, URL validation, yt-dlp options, configuration loading, and worker
error handling.

Test networking and site-specific behavior with mocked yt-dlp or small public
fixtures. Do not include browser profiles, cookies, credentials, private URLs,
or downloaded media with sensitive content in commits or test cases.

## Pull requests

- Keep changes scoped to one issue or feature.
- Preserve existing CLI behavior unless the change is intentional and documented.
- Add changelog entries under `[Unreleased]`.
- Update the README or relevant guide when flags, precedence, setup, or behavior
  changes.
- Include a clear summary and testing evidence.
- Do not commit generated executables, caches, virtual environments, coverage
  output, or local history files.

## Documentation

The README is for end-user installation and usage. Contributor and system
design details belong in `docs/ARCHITECTURE.md`. Release procedures belong in
`RELEASING.md`. The static project website is the dependency-free `docs/`
directory.

## Reporting issues

Include the VMGET and Python versions, operating system, exact command, whether
FFmpeg is installed, and relevant sanitized output. Redact URLs, filenames,
cookies, proxy credentials, API tokens, and account identifiers.
