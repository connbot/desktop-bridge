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
if [ -n "$DOCKER_LOG" ]; then printf '%s\\n' "$*" >> "$DOCKER_LOG"; fi
case "$*" in
  *"pull --policy missing "*) [ "$FAIL_CONNECTOR" != 1 ] || exit 1 ;;
  *"/healthz"*) echo '{"ready":true}'; exit 0 ;;
  *"cat /data/state/public-url"*) echo "$SERVED_URL"; exit 0 ;;
esac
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


@pytest.fixture(params=[
    pytest.param("sh", marks=pytest.mark.skipif(os.name != "posix", reason="shell installer")),
    pytest.param("pwsh", marks=pytest.mark.skipif(not _pwsh(), reason="PowerShell is not installed")),
])
def connector_setup(request, docker_path, tmp_path, monkeypatch):
    """All Docker commands go through the local stub, never a daemon or a tunnel."""
    folder = tmp_path / "my desktop"
    write_manual_env(folder)
    log = tmp_path / "calls"
    monkeypatch.setenv("DOCKER_LOG", str(log))
    monkeypatch.setenv("SERVED_URL", PUBLIC)

    def run(mode, *args):
        if request.param == "sh":
            return run_sh(docker_path, folder, "--remote", mode, *args)
        options = {"--domain": "-Domain", "--no-start": "-NoStart", "--dry-run": "-DryRun"}
        return run_ps1(_pwsh(), docker_path, folder, "-Remote", mode,
                       *(options.get(arg, arg) for arg in args))

    return folder, log, run


@pytest.mark.parametrize("mode,service", [
    ("cloudflare-quick", "tunnel-quick"), ("cloudflare", "tunnel-cloudflare"),
    ("tailscale", "tunnel-tailscale"), ("https", "https"), ("frp", "tunnel-frp"),
])
def test_installer_pulls_only_the_chosen_connector(connector_setup, monkeypatch, mode, service):
    folder, log, run = connector_setup
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_TOKEN", "fixture-cloudflare-key")
    if mode == "tailscale":
        write_manual_env(folder, "https://agent.demo.ts.net")
    if mode == "frp":
        (folder / "frpc.toml").write_text("# stub")
    result = run(mode, *(["--domain", "agent.example"] if mode == "https" else []))
    assert result.returncode == 0, result.stderr + result.stdout
    commands = log.read_text()
    assert commands.count("pull --policy missing") == 1
    prepare = f"-f compose.yaml.new --profile {mode} pull --policy missing {service}"
    assert commands.index(prepare) < commands.index("pull --quiet desktop") < commands.index("up -d")
    assert f"Open in your browser:   {PUBLIC}" in result.stdout
    for secret in [TOKEN, "fixture-cloudflare-key"]:
        assert secret not in commands + result.stdout + result.stderr


def test_failed_connector_download_preserves_running_install(connector_setup, monkeypatch):
    folder, log, run = connector_setup
    original = (folder / ".env").read_bytes()
    (folder / "compose.yaml").write_text("services: {}")
    monkeypatch.setenv("FAIL_CONNECTOR", "1")
    result = run("cloudflare-quick")
    assert result.returncode != 0
    assert "Could not download" in result.stderr + result.stdout
    assert (folder / ".env").read_bytes() == original
    assert (folder / "compose.yaml").read_text() == "services: {}"
    assert not any(x in log.read_text() for x in ("up -d", "rm --stop", "pull --quiet desktop"))


@pytest.mark.parametrize("flag", ["--no-start", "--dry-run"])
def test_connector_preview_does_not_download_or_run(connector_setup, flag):
    _, log, run = connector_setup
    result = run("cloudflare-quick", flag)
    assert result.returncode == 0, result.stderr + result.stdout
    assert not any(x in log.read_text() for x in ("pull", "up -d", "rm --stop"))
