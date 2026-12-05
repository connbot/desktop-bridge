"""Work out the gateway's public origin, including a temporary Quick Tunnel.

A Cloudflare Quick Tunnel gets a random trycloudflare.com hostname each time
cloudflared starts. BRIDGE_PUBLIC_URL must match the origin agents use exactly
(OAuth metadata, cookies and WebSocket origin checks), so with
BRIDGE_PUBLIC_URL_FROM pointing at cloudflared's metrics endpoint the gateway
waits for that hostname at start-up and restarts itself if it ever changes.
OAuth state is bound to the origin, so a new hostname also clears approvals.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_URL = "http://localhost:8080"
QUICK_HOST = re.compile(r"^[a-z0-9-]{1,63}\.trycloudflare\.com$")
RESTART_EXIT_CODE = 75


def _quick_hostname(source: str, timeout: float = 5) -> str | None:
    try:
        with urllib.request.urlopen(source, timeout=timeout) as response:  # noqa: S310
            data = json.loads(response.read(4096) or b"{}")
    except (OSError, ValueError):
        return None
    hostname = str(data.get("hostname") or "").strip().lower().rstrip(".")
    return hostname if QUICK_HOST.fullmatch(hostname) else None


def wait_for_quick_tunnel(source: str, deadline_seconds: float | None = None, interval: float = 2) -> str:
    """Wait for the hostname. By default wait indefinitely (logging every minute)
    so supervisord never gives up on the gateway while cloudflared retries."""
    started = time.monotonic()
    next_note = started + 60
    while True:
        hostname = _quick_hostname(source)
        if hostname:
            return hostname
        now = time.monotonic()
        if deadline_seconds is not None and now - started >= deadline_seconds:
            raise SystemExit(
                "Quick Tunnel did not report a trycloudflare.com address in time. "
                "Check the tunnel container logs (docker compose logs tunnel-quick)."
            )
        if now >= next_note:
            print(
                "Still waiting for the Quick Tunnel address; check docker compose logs tunnel-quick "
                "(outbound HTTPS to api.trycloudflare.com and port 7844 to Cloudflare must be allowed).",
                flush=True,
            )
            next_note = now + 60
        time.sleep(interval)


def resolve(env: dict[str, str] | None = None) -> tuple[str, str | None]:
    """Return (public_url, quick_tunnel_source_or_None)."""
    env = dict(os.environ if env is None else env)
    source = env.get("BRIDGE_PUBLIC_URL_FROM", "").strip()
    if not source:
        return env.get("BRIDGE_PUBLIC_URL", DEFAULT_URL).strip().rstrip("/") or DEFAULT_URL, None
    if not source.startswith("http://"):
        raise SystemExit("BRIDGE_PUBLIC_URL_FROM must be the cloudflared metrics URL (http://…)")
    return "https://" + wait_for_quick_tunnel(source), source


def record(root: Path, url: str) -> None:
    """Write the active public address for install scripts; it is not a secret."""
    try:
        path = root / "state" / "public-url"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(url + "\n")
    except OSError:
        log.warning("Could not record the public address under %s", root)


def watch_quick_tunnel(source: str, current: str, interval: float = 20, exit=os._exit) -> threading.Thread:
    """Restart the gateway (supervisor brings it back) if the hostname changes."""
    expected = current.removeprefix("https://")

    def run():
        while True:
            time.sleep(interval)
            hostname = _quick_hostname(source)
            if hostname and hostname != expected:
                print(
                    "Quick Tunnel address changed; restarting the gateway to use it. "
                    "Agents must be reconnected to the new address.",
                    flush=True,
                )
                exit(RESTART_EXIT_CODE)
                return

    thread = threading.Thread(target=run, name="quick-tunnel-watch", daemon=True)
    thread.start()
    return thread
