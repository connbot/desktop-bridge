#!/usr/bin/env python3
"""Verify an installer run (used by CI). Never prints the owner token."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    sys.exit(1)


def env_values(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        match = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)", line)
        if match:
            values[match[1]] = match[2].strip().strip("'\"")
    return values


def compose(directory: Path, *args: str) -> str:
    result = subprocess.run(["docker", "compose", *args], cwd=directory, capture_output=True, text=True, timeout=120)
    return result.stdout + result.stderr


def login(token: str) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor())
    request = urllib.request.Request(
        "http://127.0.0.1:8080/api/login", json.dumps({"token": token}).encode(), {"Content-Type": "application/json"}
    )
    with opener.open(request, timeout=10) as response:
        if response.status != 200:
            fail("owner token login was refused")
    with opener.open("http://127.0.0.1:8080/api/status", timeout=10) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mode", required=True)
    args = parser.parse_args()
    env_file = args.dir / ".env"
    if not env_file.is_file():
        fail(".env was not created")
    if os.name == "posix":
        if stat.S_IMODE(env_file.stat().st_mode) != 0o600:
            fail(".env is not private (0600)")
    values = env_values(env_file)
    token = values.get("BRIDGE_OWNER_TOKEN", "")
    if len(token) < 24:
        fail("owner token missing or too short")
    if token in args.output.read_text(errors="replace"):
        fail("installer output contains the owner token")
    if token in compose(args.dir, "logs", "--no-color"):
        fail("container logs contain the owner token")
    if values.get("BRIDGE_REMOTE_MODE") != args.mode:
        fail(f"BRIDGE_REMOTE_MODE is {values.get('BRIDGE_REMOTE_MODE')!r}, expected {args.mode!r}")
    status = login(token)
    remote = status.get("remote") or {}
    if remote.get("mode") != args.mode:
        fail(f"/api/status reports remote mode {remote.get('mode')!r}")
    services = compose(args.dir, "ps", "--format", "{{.Service}}").split()
    served = compose(args.dir, "exec", "-T", "desktop", "cat", "/data/state/public-url").strip()
    if args.mode == "local":
        if served != "http://localhost:8080" or any(s.startswith("tunnel") or s == "https" for s in services):
            fail("local mode must serve http://localhost:8080 with no tunnel running")
    elif args.mode == "cloudflare-quick":
        if not re.fullmatch(r"https://[a-z0-9-]+\.trycloudflare\.com", served):
            fail("no Quick Tunnel address was recorded")
        if f"{served}/mcp" not in args.output.read_text():
            fail("installer did not print the connector URL")
        # From outside the container, over the public internet, as an agent would.
        sys.path.insert(0, str(ROOT / "src"))
        from desktop_bridge import remote_check

        for _attempt in range(12):
            report = remote_check.run(served, owner_token=token)
            if report.ok:
                break
            time.sleep(10)
        print(remote_check.render(report))
        if not report.ok:
            fail("remote check failed through the Quick Tunnel")
    print(f"OK: {args.mode} install verified ({len(services)} service(s); token never shown)")


if __name__ == "__main__":
    main()
