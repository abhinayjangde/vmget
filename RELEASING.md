# Versioning and Release Policy

## Version format

VMGET follows [Semantic Versioning](https://semver.org/): `MAJOR.MINOR.PATCH`.

- `MAJOR`: incompatible CLI or public Python API changes.
- `MINOR`: backward-compatible features and new options.
- `PATCH`: backward-compatible fixes, documentation corrections, and metadata.

Pre-releases use a SemVer suffix, such as `1.1.0-rc.1`. Release branches or
tags must use the `v` prefix, for example `v1.1.0`.

## Source of truth

The package version must agree in:

- `pyproject.toml` (`[project].version`)
- `src/vmget/__init__.py` (`__version__`)
- `uv.lock`
- the Git tag (`vX.Y.Z`)

The release tag is authoritative. CI verifies that `vX.Y.Z` matches
`pyproject.toml` before PyPI publication.

## Release checklist

1. Merge the completed changes into `main`.
2. Update `CHANGELOG.md` by moving relevant `[Unreleased]` entries into a dated
   release section.
3. Update both version source files and run `uv lock`.
4. Run tests, lint, type checks, and a package build:

   ```powershell
   uv run pytest tests/
   uv run ruff check .
   uv run --extra dev mypy
   uv build
   ```

5. Commit the release changes.
6. Create and push an annotated tag:

   ```powershell
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin vX.Y.Z
   ```

Tag pushes trigger test matrix, lint, executable builds, security scanning,
GitHub Release creation, checksum generation, provenance attestations, and
Trusted Publishing to PyPI.

## Assets and verification

Every GitHub Release must include platform executables with unique names and
`SHA256SUMS`. Published executable builds must have GitHub attestation.
Consumers verify downloaded binaries with:

```powershell
gh attestation verify vmget-windows-amd64.exe --repo abhinayjangde/vmget
```

Release managers must confirm:

- the PyPI version is published;
- `vmget --version` reports the new version;
- package and release asset checksums are present;
- the CI release job is green;
- the changelog and README installation instructions match the release.

## Releasing fixes

Security or critical stability fixes may bypass a planned minor release and
receive a patch release after tests and security review. Do not rewrite or
force-move published tags. If a broken release was published, release the next
patch version and document the affected versions in the changelog.
