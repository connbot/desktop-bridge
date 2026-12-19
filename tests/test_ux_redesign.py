"""Server behavior added with the Agent Computer UX redesign."""
import base64
import hashlib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError, field_validator
from test_app import TOKEN, FakeBrowser, FakeCoding, FakeDesktop, login

from desktop_bridge.app import Runtime, create_app, origin_allowed, readable_validation

STATIC = Path(__file__).parents[1] / "src" / "desktop_bridge" / "static"


def make_app(tmp_path, base_url="http://testserver"):
    runtime = Runtime(tmp_path, desktop=FakeDesktop(), browser=FakeBrowser(), coding=FakeCoding())
    return create_app(tmp_path, TOKEN, base_url, runtime)


@pytest.mark.parametrize("origin,base,allowed", [
    ("http://localhost:8080", "http://localhost:8080", True),
    ("http://127.0.0.1:8080", "http://localhost:8080", True),
    ("http://localhost:8080", "http://127.0.0.1:8080", True),
    ("http://[::1]:8080", "http://localhost:8080", True),
    # Different port, scheme or a non-loopback host is a different site.
    ("http://127.0.0.1:9090", "http://localhost:8080", False),
    ("https://127.0.0.1:8080", "http://localhost:8080", False),
    ("http://evil.test:8080", "http://localhost:8080", False),
    ("http://localhost.evil.test:8080", "http://localhost:8080", False),
    ("http://user@127.0.0.1:8080", "http://localhost:8080", False),
    # A public base URL stays exact-match: loopback aliases never qualify.
    ("https://bridge.example", "https://bridge.example", True),
    ("http://localhost:8080", "https://bridge.example", False),
    ("http://127.0.0.1", "http://bridge.example", False),
    ("", "http://localhost:8080", False),
    (None, "http://localhost:8080", False),
    ("http://127.0.0.1:notaport", "http://localhost:8080", False),
])
def test_origin_allowed(origin, base, allowed):
    assert origin_allowed(origin, base) is allowed


def test_loopback_alias_can_use_owner_controls(tmp_path):
    app = make_app(tmp_path, "http://localhost:8080")
    with TestClient(app, base_url="http://localhost:8080") as c:
        headers = login(c)
        alias = {**headers, "Origin": "http://127.0.0.1:8080"}
        assert c.post("/api/control/human", headers=alias).status_code == 200
        foreign = {**headers, "Origin": "http://127.0.0.1:9999"}
        assert c.post("/api/control/human", headers=foreign).status_code == 401


def test_public_origin_still_rejects_loopback_alias(tmp_path):
    app = make_app(tmp_path, "https://bridge.example")
    with TestClient(app, base_url="https://bridge.example") as c:
        headers = login(c)
        r = c.post("/api/control/human", headers={**headers, "Origin": "http://localhost"})
        assert r.status_code == 401


def test_websocket_rejects_non_loopback_origin_for_loopback_base(tmp_path):
    from starlette.websockets import WebSocketDisconnect

    app = make_app(tmp_path, "http://localhost:8080")
    with TestClient(app, base_url="http://localhost:8080") as c:
        login(c)
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/desktop/view", headers={"Origin": "http://evil.test:8080"}):
                pytest.fail("Foreign-origin websocket accepted")


def oauth_params(c):
    client = c.post("/register", json={"redirect_uris": ["http://127.0.0.1:9999/cb"]}).json()
    verifier = "v" * 43
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return client, verifier, {
        "client_id": client["client_id"], "redirect_uri": client["redirect_uris"][0],
        "response_type": "code", "code_challenge_method": "S256",
        "code_challenge": challenge, "state": "s-123",
    }


def test_status_reports_setup_signals_without_secrets(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as c:
        headers = login(c)
        status = c.get("/api/status").json()
        assert status["oauth_connected"] is False
        assert status["config"] == {"command_policy": "safe", "optional_mcp_servers": 0}

        client, verifier, params = oauth_params(c)
        code = parse_qs(urlsplit(c.post(
            "/authorize", data={**params, "csrf": headers["X-CSRF-Token"]}, follow_redirects=False,
        ).headers["location"]).query)["code"][0]
        # An unredeemed code is not a connection yet.
        assert c.get("/api/status").json()["oauth_connected"] is False
        token = c.post("/token", data={
            "grant_type": "authorization_code", "code": code, "client_id": client["client_id"],
            "redirect_uri": params["redirect_uri"], "code_verifier": verifier,
        }).json()["access_token"]
        status = c.get("/api/status").json()
        assert status["oauth_connected"] is True
        assert token not in str(status) and client["client_id"] not in str(status)


def test_consent_page_is_branded_and_offers_deny(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as c:
        login(c)
        _, _, params = oauth_params(c)
        page = c.get("/authorize", params=params).text
        assert "Agent Computer" in page and "/static/tokens.css" in page
        assert 'name="decision" value="deny"' in page
        assert "Approve renewable access" in page or "Approve for one hour" in page
        # Deny is first so Enter never approves by accident.
        assert page.index('value="deny"') < page.index("btn-primary")
        assert 'style="' not in page  # CSP forbids inline styles


def test_deny_redirects_with_access_denied(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as c:
        headers = login(c)
        _, _, params = oauth_params(c)
        r = c.post("/authorize", data={**params, "decision": "deny", "csrf": headers["X-CSRF-Token"]},
                   follow_redirects=False)
        assert r.status_code == 303
        target = urlsplit(r.headers["location"])
        assert f"{target.scheme}://{target.netloc}{target.path}" == params["redirect_uri"]
        assert parse_qs(target.query) == {"error": ["access_denied"], "state": ["s-123"]}
        assert app.state.auth.codes == {}


def test_deny_still_requires_csrf_and_registered_redirect(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as c:
        headers = login(c)
        _, _, params = oauth_params(c)
        r = c.post("/authorize", data={**params, "decision": "deny", "csrf": "wrong"},
                   follow_redirects=False)
        assert r.status_code in {400, 401, 403} and "location" not in r.headers
        evil = {**params, "redirect_uri": "https://evil.test/cb"}
        r = c.post("/authorize", data={**evil, "decision": "deny", "csrf": headers["X-CSRF-Token"]},
                   follow_redirects=False)
        assert r.status_code >= 400 and "evil.test" not in r.headers.get("location", "")


def test_oversized_body_has_readable_message(tmp_path):
    with TestClient(make_app(tmp_path)) as c:
        r = c.post("/register", content=b"x" * (4 * 1024 * 1024 + 1))
        assert r.status_code == 413
        assert "4 MiB" in r.json()["message"]


def test_readable_validation_message():
    class Model(BaseModel):
        name: str

        @field_validator("name")
        @classmethod
        def not_blank(cls, value):
            if not value.strip():
                raise ValueError("must not be blank")
            return value

    with pytest.raises(ValidationError) as exc:
        Model(name=" ")
    assert readable_validation(exc.value) == "name: must not be blank"
    with pytest.raises(ValidationError) as exc:
        Model()
    assert readable_validation(exc.value) == "name: Field required"


def test_viewer_ships_self_hosted_assets(tmp_path):
    with TestClient(make_app(tmp_path)) as c:
        login(c)
        html = c.get("/").text
        for asset in ("/static/tokens.css", "/static/theme.js", "/static/favicon.svg"):
            assert asset in html
            assert c.get(asset).status_code == 200
        assert "fonts.googleapis" not in html and "cdn" not in html.lower()
        font = c.get("/static/fonts/inter-latin-wght-normal.woff2")
        assert font.status_code == 200 and font.content[:4] == b"wOF2"
        assert 'style="' not in html


# ——— Setup wizard: shared design assets ———

@pytest.fixture
def wizard():
    import importlib
    import os
    from unittest.mock import patch

    with patch.dict(os.environ, {"INITIALIZER_MODE": "mock", "INITIALIZER_DATABASE": ":memory:",
                                 "INITIALIZER_ORIGIN": "http://127.0.0.1:8765"}):
        module = importlib.import_module("initializer.app")
        from initializer.config import Config
        from initializer.mock import MockProviders
    app = module.create_app(Config(mode="mock", database=":memory:"), providers=MockProviders())
    return TestClient(app, base_url="http://127.0.0.1:8765")


@pytest.mark.parametrize("asset,kind", [
    ("tokens.css", "text/css"), ("theme.js", "text/javascript"),
    ("favicon.svg", "image/svg+xml"), ("fonts/inter-latin-wght-normal.woff2", "font/woff2"),
])
def test_wizard_serves_shared_design_assets(wizard, asset, kind):
    r = wizard.get("/static/shared/" + asset)
    assert r.status_code == 200 and r.headers["content-type"].startswith(kind)


@pytest.mark.parametrize("asset", [
    "app.js", "index.html", "style.css", "../app.py", "..%2fapp.py", "fonts/../app.js",
    "fonts/Inter-OFL.txt", "",
])
def test_wizard_shared_route_is_allow_listed(wizard, asset):
    r = wizard.get("/static/shared/" + asset)
    assert r.status_code == 404
    assert b"create_app" not in r.content and b"loadRFB" not in r.content


def test_wizard_page_uses_shared_tokens_and_session_theme(wizard):
    html = wizard.get("/").text
    assert "/static/shared/tokens.css" in html and "/static/shared/theme.js" in html
    assert 'data-theme-store="session"' in html
    assert 'color-scheme" content="light dark"' in html


# ——— doctor: actionable next steps ———

def load_doctor():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "doctor_ux", Path(__file__).parents[1] / "scripts/doctor.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def doctor_project(tmp_path, monkeypatch):
    doctor = load_doctor()
    (tmp_path / "compose.yaml").write_text("services: {}\n")
    monkeypatch.setattr(doctor.shutil, "which", lambda _: "/usr/bin/docker")
    monkeypatch.setattr(doctor, "command_ok", lambda args, root: True)
    return doctor, tmp_path


@pytest.mark.parametrize("content,status", [
    ("BRIDGE_OWNER_TOKEN=private-value-never-shown\n", "OK"),
    ("export BRIDGE_OWNER_TOKEN='private-value-never-shown'\n", "OK"),
    ("BRIDGE_OWNER_TOKEN=\n", "WARN"),
    ("BRIDGE_PUBLIC_URL=http://localhost:8080\n", "WARN"),
])
def test_doctor_checks_token_presence_without_printing(doctor_project, content, status):
    doctor, root = doctor_project
    (root / ".env").write_text(content)
    rows = doctor.checks(root)
    config = next(row for row in rows if row[1] == "Configuration")
    assert config[0] == status
    assert "private-value-never-shown" not in str(rows)
    if status == "WARN":
        assert "Next:" in config[2]


def test_doctor_failures_name_a_next_step(doctor_project, monkeypatch):
    doctor, root = doctor_project
    monkeypatch.setattr(doctor, "command_ok", lambda args, root: "info" not in args)
    rows = doctor.checks(root)
    assert all("Next:" in message for status, _, message in rows if status != "OK")
    monkeypatch.setattr(doctor.shutil, "which", lambda _: None)
    assert "Next:" in doctor.checks(root)[-1][2]


@pytest.mark.parametrize("reason,needle", [
    ("refused", "docker compose up -d"),
    ("starting", "docker compose logs"),
    ("invalid", "Something else answers"),
])
def test_doctor_explains_why_the_service_is_not_ready(doctor_project, monkeypatch, reason, needle):
    doctor, root = doctor_project

    def health():
        doctor.last_health = reason
        return False

    monkeypatch.setattr(doctor, "health_ok", health)
    status, name, message = doctor.checks(root, running=True)[-1]
    assert (status, name) == ("FAIL", "Local service") and needle in message


def test_doctor_health_records_connection_refused(monkeypatch):
    doctor = load_doctor()

    def build(*args):
        def open_url(url, timeout):
            raise ConnectionRefusedError("refused")
        from types import SimpleNamespace
        return SimpleNamespace(open=open_url)

    monkeypatch.setattr(doctor.urllib.request, "build_opener", build)
    assert doctor.health_ok() is False and doctor.last_health == "refused"


def test_consent_page_ignores_injected_decision_fields(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as c:
        login(c)
        _, _, params = oauth_params(c)
        page = c.get("/authorize", params={**params, "decision": "approve", "csrf": "x"}).text
        assert page.count('name="decision"') == 1
        assert page.count('name="csrf"') == 1


def test_doctor_malformed_health_json_is_invalid_not_refused(monkeypatch):
    import io
    from types import SimpleNamespace

    doctor = load_doctor()
    response = io.BytesIO(b"not json")
    response.status = 200
    monkeypatch.setattr(doctor.urllib.request, "build_opener",
                        lambda *a: SimpleNamespace(open=lambda url, timeout: response))
    assert doctor.health_ok() is False and doctor.last_health == "invalid"


def test_copy_is_agent_agnostic_in_viewer_and_wizard(tmp_path, wizard):
    from pathlib import Path

    with TestClient(make_app(tmp_path)) as c:
        html = c.get("/").text
    assert "Sign in to your desktop" in html and "Give ChatGPT" not in html
    assert "On this host" in html and "In the cloud" in html
    assert "Only enter this token here" in html
    # ChatGPT may appear only as an example, never as the assumed client.
    assert "Connect ChatGPT" not in html and "Add Agent Computer in ChatGPT" not in html
    assert "Example: ChatGPT" in html and "We have only verified ChatGPT" in html
    assert "Streamable HTTP" in html and "remote MCP server" in html
    assert "设置预览电脑" in wizard.get("/").text
    readme = (Path(__file__).parents[1] / "README.md").read_text()
    assert "A self-hosted Linux desktop for MCP clients" in readme and "Give ChatGPT a computer" not in readme


def test_viewer_layout_puts_the_desktop_first_with_a_collapsible_sidebar(tmp_path):
    with TestClient(make_app(tmp_path)) as c:
        html = c.get("/").text
        css = c.get("/static/style.css").text
    # Title bar, desktop stage and sidebar, in that order; the desktop comes before any panel.
    assert html.index('class="titlebar"') < html.index('id="screen-shell"') < html.index('id="inspector"')
    assert 'aria-controls="inspector"' in html and 'aria-keyshortcuts="I"' in html
    # Sidebar sections are an exclusive accordion and start closed.
    for section in ("connection-settings", "workspace-details", "personal-settings"):
        assert f'<details id="{section}" class="group" name="inspector">' in html
    # Materials degrade to solid surfaces, and motion honors reduced-motion (tokens.css).
    assert "@supports not ((backdrop-filter" in css
    assert "container-type:size" in css and "aspect-ratio:16/10" in css


def test_remote_picker_is_csp_safe_and_covers_every_mode():
    html = (STATIC / "index.html").read_text()
    script = (STATIC / "app.js").read_text()
    for mode in ["cloudflare-quick", "tailscale", "cloudflare", "https", "frp"]:
        assert f'data-remote="{mode}"' in html
        assert f"'{mode}'" in script or f"{mode}:" in script
    picker = html[html.index('id="remote-dialog"'):html.index('id="revoke-dialog"')]
    assert "style=" not in picker and "onclick" not in picker
    assert 'role="radiogroup"' in picker and 'id="remote-check"' in html
    # Secrets are never part of the suggested command.
    assert "TUNNEL_TOKEN=" not in script and "TS_AUTHKEY=" not in script
