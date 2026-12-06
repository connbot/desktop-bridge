#!/usr/bin/env python3
"""Read-only local setup checks. Never print config, tokens, or command stderr."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEALTH_URL = "http://127.0.0.1:8080/healthz"
# Why the last health check failed: "refused", "starting" or "invalid". Never a body or error text.
last_health = "unknown"


def command_ok(args: list[str], root: Path) -> bool:
    try:
        result = subprocess.run(
            args, cwd=root, capture_output=True, timeout=15, check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def health_ok() -> bool:
    global last_health
    # Do not follow redirects or use an environment proxy for a local check.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(HEALTH_URL, timeout=5) as response:
            data = response.read(4097)
            if response.status != 200 or len(data) > 4096:
                last_health = "starting" if response.status == 503 else "invalid"
                return False
            try:
                payload = json.loads(data)
            except ValueError:
                last_health = "invalid"
                return False
            ready = isinstance(payload, dict) and payload.get("ready") is True
            last_health = "ok" if ready else "starting" if isinstance(payload, dict) else "invalid"
            return ready
    except urllib.error.HTTPError as exc:
        last_health = "starting" if exc.code == 503 else "invalid"
        return False
    except (OSError, ValueError, urllib.error.URLError):
        last_health = "refused"
        return False


def env_value(path: Path, name: str) -> str:
    """One value from .env, for in-process use only. Never printed."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    found = ""
    for line in lines:
        key, sep, value = line.strip().partition("=")
        if sep and key.strip().removeprefix("export ").strip() == name:
            found = value.strip().strip("'\"")
    return found


def env_has_token(path: Path) -> bool:
    """Whether .env sets a non-empty BRIDGE_OWNER_TOKEN. The value is never returned."""
    return bool(env_value(path, "BRIDGE_OWNER_TOKEN"))


def served_url(root: Path) -> str:
    """The address the running gateway recorded (covers a Quick Tunnel's random hostname)."""
    docker = shutil.which("docker")
    if not docker:
        return ""
    try:
        result = subprocess.run(
            [docker, "compose", "--project-directory", str(root), "exec", "-T", "desktop",
             "cat", "/data/state/public-url"],
            cwd=root, capture_output=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    value = result.stdout.decode("utf-8", "replace").strip() if result.returncode == 0 else ""
    return value if value.startswith(("http://", "https://")) and len(value) < 300 else ""


def remote_checks(root: Path, url: str | None = None) -> list[tuple[str, str, str]]:
    """Check the public HTTPS, OAuth and MCP chain from this computer, as an agent would see it."""
    sys.path.insert(0, str(root / "src"))
    try:
        from desktop_bridge import remote_check
    finally:
        sys.path.pop(0)
    env = root / ".env"
    target = url or served_url(root) or env_value(env, "BRIDGE_PUBLIC_URL") or "http://localhost:8080"
    token = env_value(env, "BRIDGE_OWNER_TOKEN") or None
    report = remote_check.run(target, owner_token=token)
    return [(c.status, c.name, c.message) for c in report.checks]


SERVICE_HINTS = {
    "refused": "Nothing is answering on 127.0.0.1:8080. Next: docker compose up -d, then docker compose ps to confirm the desktop service is running.",
    "starting": "The gateway answers but is not ready yet. Next: wait a minute (the first start downloads and starts Chromium), then rerun. If it stays this way: docker compose logs --tail=100 desktop",
    "invalid": "Something else answers on 127.0.0.1:8080. Next: stop that program so port 8080 is free, then rerun. (This check only looks at 127.0.0.1:8080.)",
}


def checks(root: Path, running: bool = False) -> list[tuple[str, str, str]]:
    results = []

    def add(status: str, name: str, message: str) -> None:
        results.append((status, name, message))

    if not (root / "compose.yaml").is_file():
        add("FAIL", "Project", "Keep this script in the repository's scripts directory.")
        return results
    env = root / ".env"
    if env.is_file() and env_has_token(env):
        add("OK", "Configuration", ".env sets BRIDGE_OWNER_TOKEN; its value is not displayed.")
    elif env.is_file():
        add("WARN", "Configuration", ".env has no BRIDGE_OWNER_TOKEN. Next: move .env aside and run python3 scripts/setup.py, or add the variable to your environment.")
    else:
        add("WARN", "Configuration", "No .env file. Next: python3 scripts/setup.py creates one with a private owner token (or export BRIDGE_OWNER_TOKEN yourself).")
    docker = shutil.which("docker")
    if not docker:
        add("FAIL", "Docker", "Docker isn't installed. Next: install Docker Desktop (macOS, Windows) or Docker Engine with the Compose plugin (Linux): https://docs.docker.com/get-docker/ then rerun.")
        return results
    add("OK", "Docker", "Docker CLI found.")
    compose = [docker, "compose", "--project-directory", str(root)]
    if not command_ok([docker, "compose", "version"], root):
        add("FAIL", "Compose", "Docker Compose v2 is unavailable. Next: update Docker Desktop, or install the docker-compose-plugin package, so docker compose version works.")
        return results
    add("OK", "Compose", "Docker Compose v2 is available.")
    if command_ok([docker, "info"], root):
        add("OK", "Daemon", "The Docker daemon is reachable.")
    else:
        add("FAIL", "Daemon", "Docker isn't running or you can't reach it. Next: start Docker Desktop (or sudo systemctl start docker); on Linux add yourself to the docker group and sign in again. Do not make the Docker socket world-writable.")
    if command_ok([*compose, "config", "--quiet"], root):
        add("OK", "Compose config", "Compose accepts the configuration. This does not validate remote access or secrets.")
    else:
        add("FAIL", "Compose config", "Compose rejected the configuration. Next: make sure .env sets BRIDGE_OWNER_TOKEN, then run docker compose config --quiet yourself to see the error (it may print secrets, so don't share it). Output is hidden here.")
    if running:
        if health_ok():
            add("OK", "Local service", "The local gateway reports ready on port 8080.")
        else:
            add("FAIL", "Local service", SERVICE_HINTS.get(
                last_health,
                "The local gateway is not ready. Next: docker compose up -d, wait for startup, then rerun. This check targets 127.0.0.1:8080 only.",
            ))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--running", action="store_true", help="also check the local gateway after startup")
    parser.add_argument(
        "--remote", nargs="?", const="", metavar="URL",
        help="also check public HTTPS, OAuth and MCP as your agent sees them (default: the served address)",
    )
    args = parser.parse_args(argv)
    print("Agent Computer setup check (read-only)")
    results = checks(ROOT, args.running or args.remote is not None)
    if args.remote is not None and not any(status == "FAIL" for status, _, _ in results):
        results += remote_checks(ROOT, args.remote or None)
    for status, name, message in results:
        print(f"[{status}] {name}: {message}")
    failed = any(status == "FAIL" for status, _, _ in results)
    if args.remote is not None:
        if not failed:
            print("Your agent can reach this computer. Add the address ending in /mcp as a connector and approve it.")
        print("Remote checks register nothing and never send your owner token over the network.")
        return 1 if failed else 0
    if not failed and not args.running:
        print("Next: docker compose up -d, then python3 scripts/doctor.py --running")
    elif not failed:
        print("Next: open http://localhost:8080 and sign in with BRIDGE_OWNER_TOKEN from .env.")
    print("These checks do not prove public HTTPS or OAuth. For that, run python3 scripts/doctor.py --remote")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
