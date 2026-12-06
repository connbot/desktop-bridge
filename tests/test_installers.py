"""Run the installers without a real Docker daemon (a stub on PATH is enough)."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL_SH = ROOT / "install.sh"
INSTALL_PS1 = ROOT / "install.ps1"
COMPOSE = ROOT / "compose.yaml"
TOKEN = "existing-owner-token-not-for-deployment"
PUBLIC = "https://agent.example"

DOCKER_STUB = """#!/bin/sh
case "$1" in
  compose)
    if [ "$2" = version ]; then
      [ "$3" = --short ] && { printf '%s\\n' 2.26.0; exit 0; }
      printf '%s\\n' "Docker Compose version v2.26.0"
      exit 0
    fi
    exit 0
    ;;
  info) exit 0 ;;
  version) printf '%s\\n' 26.1.0; exit 0 ;;
  *) exit 0 ;;
esac
"""


@pytest.fixture
def docker_path(tmp_path: Path) -> str:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    docker = bindir / "docker"
    docker.write_text(DOCKER_STUB)
    docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
    return f"{bindir}{os.pathsep}{os.environ['PATH']}"


def env_values(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        match = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)", line)
        if match:
            values[match[1]] = match[2].strip().strip("'\"")
    return values


def write_manual_env(directory: Path, url: str = PUBLIC) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    env = directory / ".env"
    env.write_text(f"BRIDGE_OWNER_TOKEN={TOKEN}\nBRIDGE_PUBLIC_URL={url}\n")
    env.chmod(0o600)
    return env


def run_sh(docker_path: str, directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(INSTALL_SH), "--dir", str(directory), "--compose-file", str(COMPOSE),
         "--image", "desktop-bridge:ci", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
        env={**os.environ, "PATH": docker_path},
    )


@pytest.mark.skipif(os.name != "posix", reason="install.sh is for Unix")
def test_rerun_preserves_manual_https_url(tmp_path: Path, docker_path: str) -> None:
    directory = tmp_path / "manual"
    write_manual_env(directory)
    result = run_sh(docker_path, directory, "--no-start")
    assert result.returncode == 0, result.stderr + result.stdout
    values = env_values(directory / ".env")
    assert values["BRIDGE_PUBLIC_URL"] == PUBLIC
    assert values["BRIDGE_OWNER_TOKEN"] == TOKEN
    # A later rerun after the installer recorded BRIDGE_REMOTE_MODE=local
    # must still keep the public address unless the user asks to change it.
    assert values.get("BRIDGE_REMOTE_MODE") == "local"
    again = run_sh(docker_path, directory, "--no-start")
    assert again.returncode == 0, again.stderr + again.stdout
    assert env_values(directory / ".env")["BRIDGE_PUBLIC_URL"] == PUBLIC


@pytest.mark.skipif(os.name != "posix", reason="install.sh is for Unix")
def test_explicit_local_mode_resets_the_public_url(tmp_path: Path, docker_path: str) -> None:
    directory = tmp_path / "manual"
    write_manual_env(directory)
    result = run_sh(docker_path, directory, "--no-start", "--remote", "local")
    assert result.returncode == 0, result.stderr + result.stdout
    assert env_values(directory / ".env")["BRIDGE_PUBLIC_URL"] == "http://localhost:8080"


@pytest.mark.skipif(os.name != "posix", reason="install.sh is for Unix")
def test_dry_run_into_a_new_directory_writes_nothing(tmp_path: Path, docker_path: str) -> None:
    directory = tmp_path / "new-install"
    result = run_sh(docker_path, directory, "--dry-run")
    assert result.returncode == 0, result.stderr + result.stdout
    assert not directory.exists()
    assert not (tmp_path / ".pull-errors.txt").exists()
    leftover = [path for path in tmp_path.rglob("*") if path.is_file() and path.name != "docker"]
    assert leftover == []


@pytest.mark.skipif(os.name != "posix", reason="install.sh is for Unix")
def test_dry_run_does_not_touch_an_existing_directory(tmp_path: Path, docker_path: str) -> None:
    directory = tmp_path / "existing"
    write_manual_env(directory)
    before = (directory / ".env").read_bytes()
    names = {path.name for path in directory.iterdir()}
    result = run_sh(docker_path, directory, "--dry-run")
    assert result.returncode == 0, result.stderr + result.stdout
    assert (directory / ".env").read_bytes() == before
    assert {path.name for path in directory.iterdir()} == names
    assert not (directory / ".pull-errors.txt").exists()


def _pwsh() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def run_ps1(pwsh: str, docker_path: str, directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [pwsh, "-NoProfile", "-File", str(INSTALL_PS1), "-Dir", str(directory),
         "-ComposeFile", str(COMPOSE), "-Image", "desktop-bridge:ci", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
        env={**os.environ, "PATH": docker_path},
    )


@pytest.mark.skipif(not _pwsh(), reason="PowerShell is not installed")
def test_ps1_rerun_preserves_manual_https_url(tmp_path: Path, docker_path: str) -> None:
    directory = tmp_path / "manual-ps"
    write_manual_env(directory)
    result = run_ps1(_pwsh(), docker_path, directory, "-NoStart")
    assert result.returncode == 0, result.stderr + result.stdout
    assert env_values(directory / ".env")["BRIDGE_PUBLIC_URL"] == PUBLIC
    again = run_ps1(_pwsh(), docker_path, directory, "-NoStart")
    assert again.returncode == 0, again.stderr + again.stdout
    assert env_values(directory / ".env")["BRIDGE_PUBLIC_URL"] == PUBLIC


@pytest.mark.skipif(not _pwsh(), reason="PowerShell is not installed")
def test_ps1_explicit_local_mode_resets_the_public_url(tmp_path: Path, docker_path: str) -> None:
    directory = tmp_path / "manual-ps"
    write_manual_env(directory)
    result = run_ps1(_pwsh(), docker_path, directory, "-NoStart", "-Remote", "local")
    assert result.returncode == 0, result.stderr + result.stdout
    assert env_values(directory / ".env")["BRIDGE_PUBLIC_URL"] == "http://localhost:8080"


@pytest.mark.skipif(not _pwsh(), reason="PowerShell is not installed")
def test_ps1_dry_run_into_a_new_directory_writes_nothing(tmp_path: Path, docker_path: str) -> None:
    directory = tmp_path / "new-install-ps"
    result = run_ps1(_pwsh(), docker_path, directory, "-DryRun")
    assert result.returncode == 0, result.stderr + result.stdout
    assert not directory.exists()
