"""Real-container check: an approved MCP client survives a gateway restart.

Approves a refresh-capable client, restarts the container, then confirms the
access token still works, the refresh token rotates, and replaying the consumed
refresh token is refused. Uses the fixed CI owner token only; never prints a
token. Run against a disposable test container, e.g.:

    python scripts/oauth_restart_check.py --container bridge
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import secrets
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

import httpx

OWNER = "test-only-owner-token-not-for-deployment-123"
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "restart-check", "version": "1"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def wait_ready(url: str, seconds: int = 180) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(url + "/healthz", timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise SystemExit("gateway did not become ready after restart")


def approve(http: httpx.Client, url: str) -> tuple[str, dict]:
    csrf = http.post("/api/login", json={"token": OWNER}).raise_for_status().json()["csrf"]
    client = http.post(
        "/register",
        json={
            "client_name": "Restart check",
            "redirect_uris": ["http://127.0.0.1:43112/callback"],
            "grant_types": ["authorization_code", "refresh_token"],
        },
    ).raise_for_status().json()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode()
    params = {
        "client_id": client["client_id"],
        "redirect_uri": client["redirect_uris"][0],
        "response_type": "code",
        "code_challenge_method": "S256",
        "code_challenge": challenge.rstrip("="),
        "resource": url + "/mcp",
        "state": "restart",
    }
    response = http.post("/authorize", data={**params, "csrf": csrf})
    assert response.status_code == 303, response.status_code
    code = parse_qs(urlsplit(response.headers["location"]).query)["code"][0]
    tokens = http.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client["client_id"],
            "redirect_uri": params["redirect_uri"],
            "code": code,
            "code_verifier": verifier,
            "resource": url + "/mcp",
        },
    ).raise_for_status().json()
    assert "refresh_token" in tokens
    return client["client_id"], tokens


def mcp_status(url: str, access: str) -> int:
    headers = {**MCP_HEADERS, "Authorization": "Bearer " + access}
    return httpx.post(url + "/mcp", json=INIT, headers=headers, timeout=20).status_code


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--container", default="bridge")
    args = parser.parse_args()
    url = args.url.rstrip("/")
    with httpx.Client(base_url=url, timeout=20) as http:
        client_id, tokens = approve(http, url)
    assert mcp_status(url, tokens["access_token"]) == 200, "token rejected before restart"
    subprocess.run(["docker", "restart", args.container], check=True, capture_output=True)
    wait_ready(url)
    assert mcp_status(url, tokens["access_token"]) == 200, "access token lost on restart"
    refresh = {
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": tokens["refresh_token"],
        "resource": url + "/mcp",
    }
    renewed = httpx.post(url + "/token", data=refresh, timeout=20)
    assert renewed.status_code == 200, f"refresh after restart failed: {renewed.status_code}"
    replay = httpx.post(url + "/token", data=refresh, timeout=20)
    assert replay.status_code == 400, f"refresh replay accepted: {replay.status_code}"
    renewed_access = renewed.json()["access_token"]
    assert mcp_status(url, renewed_access) == 401, "replay must revoke the whole grant"
    print("PASS approved client, access token and refresh rotation survive a restart")
    print("PASS consumed refresh token is still refused after restart and revokes the grant")
    return 0


if __name__ == "__main__":
    sys.exit(main())
