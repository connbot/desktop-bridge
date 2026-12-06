"""Check the whole public HTTPS + OAuth chain an agent needs (doctor --remote).

Standard library only, so it runs on the host (scripts/doctor.py --remote),
inside the container (python3 -m desktop_bridge.remote_check) and from the
viewer. It sends only anonymous requests, registers nothing, and never prints
tokens, cookies or response bodies.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import socket
import ssl
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Callable
from urllib.parse import urlsplit

USER_AGENT = "agent-computer-doctor/1"
BROWSER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36"
MIN_REMOTE_TOKEN = 24


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes = b""

    def header(self, name: str) -> str:
        return self.headers.get(name.lower(), "")

    def json(self):
        try:
            return json.loads(self.body or b"null")
        except ValueError:
            return None


class FetchError(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind  # dns | tls | connect | timeout


@dataclass
class Check:
    status: str  # OK | WARN | FAIL
    name: str
    message: str


@dataclass
class Report:
    url: str
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(check.status == "FAIL" for check in self.checks)

    def add(self, status: str, name: str, message: str) -> None:
        self.checks.append(Check(status, name, message))

    def as_dict(self) -> dict:
        return {"url": self.url, "ok": self.ok, "checks": [asdict(c) for c in self.checks]}


Fetch = Callable[[str, str, dict, bytes | None], Response]
Upgrade = Callable[[str, dict], "Response | int"]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_fetch(base_url: str, timeout: float = 10) -> Fetch:
    opener = urllib.request.build_opener(_NoRedirect())

    def fetch(method: str, path: str, headers: dict, body: bytes | None = None) -> Response:
        request = urllib.request.Request(
            base_url + path, data=body, method=method,
            headers={"User-Agent": USER_AGENT, **headers},
        )
        try:
            with opener.open(request, timeout=timeout) as response:
                return Response(response.status, _lower(response.headers), response.read(65536))
        except urllib.error.HTTPError as error:
            return Response(error.code, _lower(error.headers), error.read(65536))
        except urllib.error.URLError as error:
            raise _classify(error.reason) from None
        except (OSError, ValueError) as error:
            raise _classify(error) from None

    return fetch


def socket_upgrade(base_url: str, timeout: float = 10) -> Upgrade:
    parts = urlsplit(base_url)

    def upgrade(path: str, headers: dict) -> int:
        host = parts.hostname or ""
        port = parts.port or (443 if parts.scheme == "https" else 80)
        lines = [
            f"GET {path} HTTP/1.1", f"Host: {parts.netloc}", "Upgrade: websocket",
            "Connection: Upgrade", "Sec-WebSocket-Version: 13",
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==", f"User-Agent: {USER_AGENT}",
        ] + [f"{k}: {v}" for k, v in headers.items()]
        try:
            raw = socket.create_connection((host, port), timeout=timeout)
            with raw:
                stream = (
                    ssl.create_default_context().wrap_socket(raw, server_hostname=host)
                    if parts.scheme == "https" else raw
                )
                stream.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
                return _read_http_response(stream)
        except OSError as error:
            raise _classify(error) from None

    return upgrade


def _lower(headers) -> dict[str, str]:
    return {k.lower(): v for k, v in (headers.items() if headers else [])}


def _read_http_response(stream, limit: int = 8192) -> Response:
    data = b""
    while b"\r\n\r\n" not in data and len(data) < limit:
        chunk = stream.recv(limit - len(data))
        if not chunk:
            break
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    try:
        status = int(head.split(b"\r\n", 1)[0].decode("latin-1").split()[1])
    except (IndexError, ValueError):
        return Response(0, {}, body)
    headers: dict[str, str] = {}
    for line in head.split(b"\r\n")[1:]:
        name, sep, value = line.decode("latin-1").partition(":")
        if sep:
            headers[name.lower()] = value.strip()
    return Response(status, headers, body)


def _upgrade_response(result: Response | int) -> Response:
    return result if isinstance(result, Response) else Response(int(result), {}, b"")


def from_gateway_stream(response: Response) -> bool:
    """True when the upgrade answer is the gateway's, not a proxy in front of it."""
    if response.status == 101:
        return True
    if response.status not in (401, 403):
        return False
    scheme = response.header("www-authenticate").split(" ", 1)[0].lower()
    if scheme == "session":
        return True
    payload = response.json()
    return isinstance(payload, dict) and payload.get("error") == "unauthorized"


def _classify(error) -> FetchError:
    if isinstance(error, socket.gaierror):
        return FetchError("dns")
    if isinstance(error, ssl.SSLError):
        return FetchError("tls")
    if isinstance(error, (TimeoutError, socket.timeout)):
        return FetchError("timeout")
    return FetchError("connect")


FETCH_HINTS = {
    "dns": "The hostname does not resolve. Next: check the DNS record (or that the tunnel is running and its hostname is routed), then wait a few minutes for DNS to update.",
    "tls": "The HTTPS certificate is not valid for this hostname. Next: let Caddy, Cloudflare or Tailscale issue the certificate, and use exactly the hostname it covers.",
    "connect": "Nothing accepts HTTPS connections at this address. Next: start the tunnel or reverse proxy (docker compose --profile <name> up -d) and open port 443 if this is a server.",
    "timeout": "The address did not answer in time. Next: check the tunnel or firewall; in mainland China use Cloudflare with --protocol http2 or the frp guide.",
}


def interference(response: Response) -> str | None:
    """Name what sits in front of the gateway, if anything recognisable does."""
    location = response.header("location")
    body = response.body[:8192].lower()
    if "cloudflareaccess.com" in location or b"cloudflare access" in body:
        return "Cloudflare Access login"
    if response.header("www-authenticate").lower().startswith("basic"):
        return "HTTP Basic Auth"
    if b"err_ngrok_6024" in body or (b"ngrok" in body and b"visit site" in body):
        return "ngrok browser warning page"
    if response.status in (502, 503, 504, 520, 521, 522, 523, 524, 530):
        return f"an unreachable origin (HTTP {response.status} from the proxy or tunnel)"
    return None


def _is_private(host: str) -> bool:
    if host in {"localhost"} or host.endswith((".local", ".localhost", ".internal", ".lan")):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def run(
    base_url: str,
    *,
    owner_token: str | None = None,
    fetch: Fetch | None = None,
    upgrade: Upgrade | None = None,
) -> Report:
    base = base_url.strip().rstrip("/")
    report = Report(base)
    parts = urlsplit(base)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.path or parts.query:
        report.add("FAIL", "Public address", f"BRIDGE_PUBLIC_URL must be an https:// origin with no path; it is {base or 'empty'}. Next: choose a remote access option in the setup guide, or set BRIDGE_PUBLIC_URL to your HTTPS address and recreate the container.")
        return report
    if _is_private(host):
        report.add("FAIL", "Public address", f"{host} is a local or private address that a hosted agent cannot reach. Agents on this same computer can use http://localhost:8080 instead. Next: set up a tunnel for hosted agents.")
        return report
    report.add("OK", "Public address", f"{base} is an HTTPS origin.")
    if host.endswith(".trycloudflare.com"):
        report.add("WARN", "Stable address", "This is a temporary Quick Tunnel address: it changes whenever the tunnel restarts, and every agent must then be reconnected. Use a named Cloudflare Tunnel or Tailscale Funnel to keep it.")
    elif host.endswith((".ngrok-free.app", ".ngrok-free.dev", ".ngrok.app")):
        report.add("WARN", "Stable address", "ngrok's free plan shows a warning page to browsers, including the approval page, and has a small monthly quota. Prefer Cloudflare Tunnel or Tailscale Funnel.")
    if owner_token is not None:
        if len(owner_token) < MIN_REMOTE_TOKEN:
            report.add("FAIL", "Owner token", f"The owner token is shorter than {MIN_REMOTE_TOKEN} characters, too weak for an internet-facing computer. Next: generate a new one with the installer or python3 scripts/setup.py, then recreate the container.")
        else:
            report.add("OK", "Owner token", "The owner token is long enough for internet exposure; its value is not displayed.")

    fetch = fetch or http_fetch(base)
    upgrade = upgrade or socket_upgrade(base)
    try:
        health = fetch("GET", "/healthz", {}, None)
    except FetchError as error:
        report.add("FAIL", "HTTPS", FETCH_HINTS[error.kind])
        return report
    blocker = interference(health)
    payload = health.json()
    if health.status == 400 and b"invalid host header" in health.body.lower():
        report.add("FAIL", "Address match", f"The gateway refuses the hostname {host}: BRIDGE_PUBLIC_URL names a different address. Next: set BRIDGE_PUBLIC_URL={base} and recreate the container (docker compose up -d).")
        return report
    if health.status == 200 and isinstance(payload, dict) and payload.get("ready") is True:
        report.add("OK", "HTTPS", "DNS, certificate and the tunnel or proxy all work; the gateway reports ready.")
    elif health.status == 503 and isinstance(payload, dict):
        report.add("WARN", "HTTPS", "HTTPS works but the gateway is still starting. Rerun in a minute.")
    else:
        report.add("FAIL", "HTTPS", f"HTTPS answers, but not from Agent Computer ({blocker or f'HTTP {health.status}'}). Next: point the tunnel or proxy at the desktop service on port 8080 and forward the whole origin.")
        return report

    try:
        _oauth_chain(report, base, fetch, upgrade)
    except _Stop:
        pass
    return report


class _Stop(Exception):
    """A check failed on the network; its FAIL line is already in the report."""


def _oauth_chain(report: Report, base: str, raw_fetch: Fetch, upgrade: Upgrade) -> None:
    def fetch_for(name: str):
        def fetch(method: str, path: str, headers: dict, body: bytes | None) -> Response:
            try:
                return raw_fetch(method, path, headers, body)
            except FetchError as error:
                report.add("FAIL", name, f"The connection broke during this check: {FETCH_HINTS[error.kind]}")
                raise _Stop from error
        return fetch

    fetch = fetch_for("Address match")
    resource = fetch("GET", "/.well-known/oauth-protected-resource", {}, None).json() or {}
    if not isinstance(resource, dict) or "resource" not in resource:
        report.add("FAIL", "OAuth metadata", "/.well-known/oauth-protected-resource is not served by the gateway. Next: forward the whole origin, not only /mcp.")
        return
    served = str(resource.get("resource", "")).removesuffix("/mcp")
    if served != base:
        report.add("FAIL", "Address match", f"The gateway believes its address is {served}, but you reached it at {base}. OAuth and the viewer will fail. Next: set BRIDGE_PUBLIC_URL={base} and recreate the container (docker compose up -d).")
        return
    report.add("OK", "Address match", "BRIDGE_PUBLIC_URL matches the address agents use.")
    server = fetch_for("OAuth metadata")("GET", "/.well-known/oauth-authorization-server", {}, None).json() or {}
    endpoints = [server.get(k, "") for k in ("authorization_endpoint", "token_endpoint", "registration_endpoint")] if isinstance(server, dict) else []
    if isinstance(server, dict) and server.get("issuer") == base and all(str(e).startswith(base + "/") for e in endpoints):
        report.add("OK", "OAuth metadata", "Discovery documents are public and point at this origin.")
    else:
        report.add("FAIL", "OAuth metadata", "The authorization server metadata is missing or points elsewhere. Next: forward /.well-known/* unchanged.")

    mcp = fetch_for("MCP endpoint")("POST", "/mcp", {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}, b"{}")
    challenge = mcp.header("www-authenticate")
    if mcp.status == 401 and "resource_metadata=" in challenge and "Bearer" in challenge:
        report.add("OK", "MCP endpoint", "/mcp requires OAuth and tells clients where to sign in.")
    else:
        report.add("FAIL", "MCP endpoint", f"/mcp did not answer with the gateway's OAuth challenge ({interference(mcp) or f'HTTP {mcp.status}'}). Next: remove any login wall or Basic Auth in front of /mcp; the gateway already requires OAuth.")

    registration = fetch_for("Client registration")("POST", "/register", {"Content-Type": "application/json"}, b"{}")
    error = registration.json()
    if registration.status == 400 and isinstance(error, dict) and error.get("error") == "invalid_client":
        report.add("OK", "Client registration", "Agents can register themselves (checked with an invalid request; nothing was registered).")
    elif registration.status == 400 and isinstance(error, dict) and error.get("error") == "rate_limited":
        report.add("WARN", "Client registration", "Registration is reachable but rate limited right now; rerun in a minute.")
    else:
        report.add("FAIL", "Client registration", f"/register is blocked ({interference(registration) or f'HTTP {registration.status}'}). Next: let /register through without a login wall.")

    page = fetch_for("Approval page")("GET", "/authorize", {"User-Agent": BROWSER_AGENT, "Accept": "text/html"}, None)
    blocker = interference(page)
    if page.status == 400 and isinstance(page.json(), dict):
        report.add("OK", "Approval page", "Browsers reach the gateway's approval route directly.")
    elif blocker:
        status = "WARN" if "ngrok" in blocker else "FAIL"
        report.add(status, "Approval page", f"Browsers hit {blocker} before the approval page. Next: remove it for this hostname; owner sign-in on the approval page is the access control.")
    else:
        report.add("WARN", "Approval page", f"The approval route answered unexpectedly (HTTP {page.status}).")

    try:
        stream = _upgrade_response(upgrade("/desktop/view", {"Origin": base}))
    except FetchError:
        stream = Response(0, {}, b"")
    if from_gateway_stream(stream):
        report.add("OK", "Desktop stream", "WebSocket upgrades reach the gateway (it refused this anonymous viewer, as it should).")
    elif stream.status in (401, 403):
        report.add("FAIL", "Desktop stream", f"A proxy or login wall blocked /desktop/ (HTTP {stream.status}) before the gateway could answer. Next: forward /desktop/ and enable WebSocket upgrades; do not put a login wall in front of the desktop stream.")
    else:
        report.add("FAIL", "Desktop stream", f"WebSocket upgrades to /desktop/ do not reach the gateway (HTTP {stream.status or 'no answer'}). Next: enable WebSocket forwarding in the proxy or tunnel.")


def render(report: Report) -> str:
    lines = [f"Remote access check for {report.url}"]
    lines += [f"[{c.status}] {c.name}: {c.message}" for c in report.checks]
    if report.ok:
        lines.append(f"Add this server in your agent: {report.url}/mcp")
    return "\n".join(lines)


def _recorded_url() -> str:
    # The running gateway records the address it actually serves (this covers a
    # Quick Tunnel, whose hostname is not in the environment).
    state = os.path.join(os.environ.get("BRIDGE_DATA", "/data"), "state", "public-url")
    try:
        with open(state) as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _env_token() -> str | None:
    value = os.environ.get("BRIDGE_OWNER_TOKEN")
    return value if value else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default=None, help="defaults to BRIDGE_PUBLIC_URL")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    url = args.url or _recorded_url() or os.environ.get("BRIDGE_PUBLIC_URL", "")
    report = run(url, owner_token=_env_token())
    print(json.dumps(report.as_dict(), indent=2) if args.json else render(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
