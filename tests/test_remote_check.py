"""doctor --remote against the real gateway app, with simulated proxies in front."""

import pytest
from fastapi.testclient import TestClient
from test_app import TOKEN, FakeBrowser, FakeCoding, FakeDesktop

from desktop_bridge import remote_check
from desktop_bridge.app import Runtime, create_app
from desktop_bridge.remote_check import FetchError, Response

BASE = "https://agent.example"


def make_app(tmp_path, base=BASE):
    runtime = Runtime(tmp_path, desktop=FakeDesktop(), browser=FakeBrowser(), coding=FakeCoding())
    return create_app(tmp_path, TOKEN, base, runtime)


@pytest.fixture
def client(tmp_path):
    with TestClient(make_app(tmp_path), base_url=BASE) as test_client:
        yield test_client


def adapter(client, override=None):
    def fetch(method, path, headers, body=None):
        if override:
            replaced = override(method, path, headers)
            if replaced is not None:
                return replaced
        r = client.request(method, path, headers=headers, content=body, follow_redirects=False)
        return Response(r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content)
    return fetch


def statuses(report):
    return {check.name: check.status for check in report.checks}


def denied_upgrade(path, headers):
    assert path == "/desktop/view" and headers == {"Origin": BASE}
    return Response(401, {"www-authenticate": "Session"}, b'{"error":"unauthorized"}')


def test_healthy_chain_passes_everything(client):
    report = remote_check.run(BASE, owner_token=TOKEN, fetch=adapter(client), upgrade=denied_upgrade)
    assert report.ok, remote_check.render(report)
    assert set(statuses(report).values()) == {"OK"}
    assert {"HTTPS", "Address match", "OAuth metadata", "MCP endpoint", "Client registration",
            "Approval page", "Desktop stream"} <= set(statuses(report))
    rendered = remote_check.render(report)
    assert TOKEN not in rendered and f"{BASE}/mcp" in rendered


def test_check_registers_no_client(client):
    remote_check.run(BASE, fetch=adapter(client), upgrade=denied_upgrade)
    assert not client.app.state.auth.clients


def test_wrong_public_url_is_named(tmp_path):
    app = make_app(tmp_path, base="https://configured.example")
    with TestClient(app, base_url=BASE) as test_client:
        report = remote_check.run(BASE, fetch=adapter(test_client), upgrade=denied_upgrade)
    assert statuses(report)["Address match"] == "FAIL"
    assert "BRIDGE_PUBLIC_URL=https://agent.example" in remote_check.render(report)


def test_cloudflare_access_in_front_of_oauth_routes_fails(client):
    def access(method, path, headers):
        if path in {"/mcp", "/register", "/authorize"}:
            return Response(302, {"location": "https://team.cloudflareaccess.com/cdn-cgi/access/login"})
        return None
    report = remote_check.run(BASE, fetch=adapter(client, access), upgrade=denied_upgrade)
    result = statuses(report)
    assert result["MCP endpoint"] == result["Client registration"] == result["Approval page"] == "FAIL"
    assert "Cloudflare Access" in remote_check.render(report)


def test_basic_auth_everywhere_fails_at_https(client):
    def basic(method, path, headers):
        return Response(401, {"www-authenticate": 'Basic realm="x"'}, b"")
    report = remote_check.run(BASE, fetch=adapter(client, basic), upgrade=denied_upgrade)
    assert statuses(report) == {"Public address": "OK", "HTTPS": "FAIL"}
    assert "Basic Auth" in remote_check.render(report)


def test_only_mcp_forwarded_is_explained(client):
    def only_mcp(method, path, headers):
        if path.startswith("/.well-known"):
            return Response(404, {"content-type": "text/html"}, b"<h1>Not found</h1>")
        return None
    report = remote_check.run(BASE, fetch=adapter(client, only_mcp), upgrade=denied_upgrade)
    assert statuses(report)["OAuth metadata"] == "FAIL"
    assert "whole origin" in remote_check.render(report)


def test_ngrok_browser_warning_is_a_warning(client):
    def interstitial(method, path, headers):
        if path == "/authorize" and "Mozilla" in headers.get("User-Agent", ""):
            return Response(200, {"content-type": "text/html"}, b"ERR_NGROK_6024 Visit Site")
        return None
    report = remote_check.run(BASE, fetch=adapter(client, interstitial), upgrade=denied_upgrade)
    assert statuses(report)["Approval page"] == "WARN" and report.ok


def test_websocket_not_forwarded_fails(client):
    report = remote_check.run(BASE, fetch=adapter(client), upgrade=lambda p, h: 400)
    assert statuses(report)["Desktop stream"] == "FAIL"


def test_proxy_forbidden_on_desktop_stream_fails(client):
    report = remote_check.run(
        BASE, fetch=adapter(client),
        upgrade=lambda p, h: Response(403, {"server": "cloudflare"}, b"<html>error 1020</html>"),
    )
    assert statuses(report)["Desktop stream"] == "FAIL"
    assert "proxy" in remote_check.render(report).lower()
    assert "login wall" in remote_check.render(report).lower()


def test_bare_unauthorized_status_is_not_enough_for_the_stream(client):
    report = remote_check.run(BASE, fetch=adapter(client), upgrade=lambda p, h: 401)
    assert statuses(report)["Desktop stream"] == "FAIL"


def test_accepted_websocket_counts_as_reaching_the_gateway(client):
    report = remote_check.run(BASE, fetch=adapter(client), upgrade=lambda p, h: 101)
    assert statuses(report)["Desktop stream"] == "OK"


def test_anonymous_desktop_socket_carries_the_gateway_challenge(tmp_path):
    from starlette.testclient import WebSocketDenialResponse

    # TestClient websocket_connect always uses Host: testserver.
    with TestClient(make_app(tmp_path, base="http://testserver")) as test_client:
        with pytest.raises(WebSocketDenialResponse) as rejected:
            with test_client.websocket_connect("/desktop/view", headers={"Origin": "http://testserver"}):
                pytest.fail("Unauthenticated websocket accepted")
    assert rejected.value.status_code == 401
    assert rejected.value.headers["www-authenticate"] == "Session"
    assert rejected.value.json() == {"error": "unauthorized"}


def test_tunnel_down_is_named(client):
    def down(method, path, headers):
        return Response(530, {"content-type": "text/html"}, b"error 1033")
    report = remote_check.run(BASE, fetch=adapter(client, down), upgrade=denied_upgrade)
    assert statuses(report)["HTTPS"] == "FAIL"
    assert "HTTP 530" in remote_check.render(report)


@pytest.mark.parametrize("url", ["http://agent.example", "https://localhost:8080",
                                 "https://192.168.1.20", "https://agent.example/sub", ""])
def test_unusable_addresses_stop_early(url):
    def never(*args):
        raise AssertionError("no request expected")
    report = remote_check.run(url, fetch=never, upgrade=never)
    assert [c.status for c in report.checks] == ["FAIL"]


@pytest.mark.parametrize("kind", ["dns", "tls", "connect", "timeout"])
def test_network_errors_have_next_steps(kind):
    def fail(*args):
        raise FetchError(kind)
    report = remote_check.run(BASE, fetch=fail, upgrade=fail)
    assert statuses(report)["HTTPS"] == "FAIL"
    assert "Next:" in report.checks[-1].message


def test_temporary_address_and_weak_token(client):
    report = remote_check.run("https://abc-def.trycloudflare.com", owner_token="short-token",
                              fetch=lambda *a: (_ for _ in ()).throw(FetchError("dns")),
                              upgrade=denied_upgrade)
    result = statuses(report)
    assert result["Stable address"] == "WARN" and result["Owner token"] == "FAIL"
    assert "short-token" not in remote_check.render(report)


def test_remote_check_api_is_owner_only_and_csrf_protected(client, monkeypatch):
    seen = []

    def fake_run(url, owner_token=None):
        seen.append((url, owner_token == TOKEN))
        report = remote_check.Report(url)
        report.add("OK", "HTTPS", "fine")
        return report

    monkeypatch.setattr(remote_check, "run", fake_run)
    assert client.post("/api/remote-check").status_code == 401
    csrf = client.post("/api/login", json={"token": TOKEN}).json()["csrf"]
    assert client.post("/api/remote-check").status_code == 401
    response = client.post("/api/remote-check", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] and body["url"] == BASE and TOKEN not in response.text
    assert seen == [(BASE, True)]


def test_status_reports_remote_mode_without_secrets(client, monkeypatch):
    monkeypatch.setenv("BRIDGE_REMOTE_MODE", "tailscale")
    client.post("/api/login", json={"token": TOKEN})
    remote = client.get("/api/status").json()["remote"]
    assert remote == {"mode": "tailscale", "public_url": BASE, "https": True,
                      "temporary": False, "persistent_approvals": True, "install_dir": ""}
    monkeypatch.setenv("BRIDGE_REMOTE_MODE", "<script>")
    assert client.get("/api/status").json()["remote"]["mode"] == "custom"


@pytest.mark.parametrize("value,shown", [
    ("/home/tom/agent-computer", "/home/tom/agent-computer"),
    ("C:\\Users\\tom\\agent-computer", "C:\\Users\\tom\\agent-computer"),
    ("/tmp/x'; rm -rf ~; '", ""),
    ("/tmp/$(id)", ""),
    ("/tmp/a\nb", ""),
])
def test_install_dir_is_shown_only_when_safe_to_quote(client, monkeypatch, value, shown):
    monkeypatch.setenv("BRIDGE_INSTALL_DIR", value)
    client.post("/api/login", json={"token": TOKEN})
    assert client.get("/api/status").json()["remote"]["install_dir"] == shown


@pytest.mark.parametrize("broken_path,check", [
    ("/.well-known/oauth-protected-resource", "Address match"),
    ("/.well-known/oauth-authorization-server", "OAuth metadata"),
    ("/mcp", "MCP endpoint"),
    ("/register", "Client registration"),
    ("/authorize", "Approval page"),
])
def test_network_failure_mid_chain_is_a_named_failure_not_a_crash(client, broken_path, check):
    def drop(method, path, headers):
        if path == broken_path:
            raise FetchError("timeout")
        return None
    report = remote_check.run(BASE, fetch=adapter(client, drop), upgrade=denied_upgrade)
    assert not report.ok
    assert statuses(report)[check] == "FAIL"
    assert "connection broke during this check" in remote_check.render(report)
