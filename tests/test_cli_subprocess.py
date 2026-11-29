"""Integration tests for the installed module CLI entry point."""

import os
from pathlib import Path
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_vmget(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    source_path = str(PROJECT_ROOT / "src")
    environment["PYTHONPATH"] = os.pathsep.join(
        [source_path, environment.get("PYTHONPATH", "")]
    )
    environment["VMGET_CONFIG"] = str(PROJECT_ROOT / "missing-test-config.toml")
    return subprocess.run(
        [sys.executable, "-m", "vmget", *arguments],
        cwd=PROJECT_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def test_module_cli_shows_version_in_a_subprocess():
    result = run_vmget("--version")

    assert result.returncode == 0
    assert result.stdout.startswith("vmget ")
    assert result.stderr == ""


def test_module_cli_rejects_invalid_url_in_a_subprocess():
    result = run_vmget("not-a-url", "--quiet")

    assert result.returncode == 1
    assert result.stdout == ""
    assert "valid http:// or https://" in result.stderr
