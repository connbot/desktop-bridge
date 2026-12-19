#!/usr/bin/env python3
"""Capture viewer, login, OAuth and wizard screenshots from local preview servers.

  python scripts/ui_screenshots.py --output /tmp/agent-computer-shots

Uses scripts/ui_preview.py (fake backends) and the initializer in mock mode.
No external network, accounts, or real desktop is involved.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "preview-only-owner-token-not-a-secret"
DESKTOP = {"width": 1440, "height": 960}
MOBILE = {"width": 390, "height": 844}
# The main viewer after sign-in, at common laptop sizes and a phone.
MAIN_SIZES = [("1440x900", {"width": 1440, "height": 900}), ("1280x800", {"width": 1280, "height": 800}), ("mobile", MOBILE)]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(url):
    for _ in range(100):
        try:
            httpx.get(url, timeout=1)
            return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError("server did not start: " + url)


@contextmanager
def preview(*flags, public=None):
    port = free_port()
    cmd = [sys.executable, str(ROOT / "scripts/ui_preview.py"), "--port", str(port), *flags]
    if public:
        cmd += ["--public-url", public.format(port=port)]
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        wait(f"http://127.0.0.1:{port}/static/style.css")
        yield port
    finally:
        proc.terminate()
        proc.wait(10)


@contextmanager
def wizard():
    port = free_port()
    origin = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "INITIALIZER_MODE": "mock", "INITIALIZER_ORIGIN": origin,
               "INITIALIZER_DATABASE": str(Path(tmp) / "mock.sqlite3")}
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "initializer.app:app", "--host", "127.0.0.1",
                                 "--port", str(port), "--no-access-log"], cwd=ROOT, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        try:
            wait(origin + "/")
            yield origin
        finally:
            proc.terminate()
            proc.wait(10)


def connect_oauth(base):
    """Run a real DCR + PKCE approval so the viewer can show a connected client."""
    with httpx.Client(base_url=base, follow_redirects=False) as c:
        client = c.post("/register", json={"redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
                                           "client_name": "ChatGPT", "grant_types": ["authorization_code", "refresh_token"],
                                           "token_endpoint_auth_method": "none"}).json()
        csrf = c.post("/api/login", json={"token": TOKEN}).json()["csrf"]
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        params = {"client_id": client["client_id"], "redirect_uri": client["redirect_uris"][0], "response_type": "code",
                  "code_challenge": challenge, "code_challenge_method": "S256", "state": "preview", "scope": "computer"}
        r = c.post("/authorize", data={**params, "csrf": csrf})
        code = httpx.URL(r.headers["location"]).params["code"]
        c.post("/token", data={"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                               "client_id": client["client_id"], "redirect_uri": params["redirect_uri"]})
        return client, params


def authorize_url(base):
    with httpx.Client(base_url=base) as c:
        client = c.post("/register", json={"redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
                                           "client_name": "ChatGPT", "grant_types": ["authorization_code", "refresh_token"],
                                           "token_endpoint_auth_method": "none"}).json()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(b"v" * 50).digest()).rstrip(b"=").decode()
    q = httpx.QueryParams({"client_id": client["client_id"], "redirect_uri": client["redirect_uris"][0],
                           "response_type": "code", "code_challenge": challenge, "code_challenge_method": "S256",
                           "state": "preview", "scope": "computer"})
    return f"{base}/authorize?{q}"


class Shots:
    def __init__(self, browser, out: Path):
        self.browser, self.out, self.taken = browser, out, []

    def page(self, size, scheme):
        ctx = self.browser.new_context(viewport=size, color_scheme=scheme, device_scale_factor=2 if size == MOBILE else 1,
                                       reduced_motion="reduce")
        return ctx, ctx.new_page()

    def snap(self, page, name, full=False):
        page.mouse.move(0, 0)  # no stray hover states
        path = self.out / f"{name}.png"
        if full:  # a sticky header otherwise lands wherever the page was scrolled
            page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(350)
        page.screenshot(path=str(path), full_page=full)
        self.taken.append(path.name)

    def login(self, page, base, path="/"):
        page.goto(base + path)
        page.get_by_label("Owner access token").fill(TOKEN)
        page.get_by_role("button", name="Open computer").click()


def run(out: Path, only: set[str] | None):
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_EXECUTABLE_PATH"))
        s = Shots(browser, out)

        def want(group):
            return not only or group in only

        schemes = ["light", "dark"]
        if want("viewer"):
            with preview("--files") as port:
                base = f"http://127.0.0.1:{port}"
                for scheme in schemes:
                    for label, size in [("desktop", DESKTOP), ("mobile", MOBILE)]:
                        ctx, page = s.page(size, scheme)
                        page.goto(base)
                        page.wait_for_selector("#login-form")
                        s.snap(page, f"login-{label}-{scheme}", full=label == "mobile")
                        page.get_by_label("Owner access token").fill("wrong-token-for-preview")
                        page.get_by_role("button", name="Open computer").click()
                        page.wait_for_timeout(400)
                        if label == "desktop":
                            s.snap(page, f"login-error-{label}-{scheme}")
                        s.login(page, base)
                        page.wait_for_selector('#screen[data-connected="true"]', timeout=10000)
                        s.snap(page, f"viewer-{label}-{scheme}", full=label == "mobile")
                        page.locator("#connection-settings > summary").click()
                        page.wait_for_timeout(300)
                        page.locator("#connection-settings").scroll_into_view_if_needed()
                        s.snap(page, f"onboarding-{label}-{scheme}", full=True)
                        page.locator("#client-hosted").click()
                        page.locator("#remote-open").click()
                        s.snap(page, f"connector-{label}-{scheme}")
                        page.keyboard.press("Escape")
                        page.locator("#connection-settings > summary").click()
                        page.locator("#workspace-details > summary").click()
                        page.wait_for_timeout(600)
                        page.locator("#workspace-details").scroll_into_view_if_needed()
                        s.snap(page, f"files-{label}-{scheme}")
                        page.locator("#workspace-details > summary").click()
                        page.locator("#logout").click()
                        page.wait_for_timeout(300)
                        s.snap(page, f"revoke-dialog-{label}-{scheme}")
                        ctx.close()
                # Connected client: onboarding completes once OAuth is approved.
                connect_oauth(base)
                for scheme in schemes:
                    ctx, page = s.page(DESKTOP, scheme)
                    s.login(page, base)
                    page.wait_for_selector('#screen[data-connected="true"]', timeout=10000)
                    page.locator("#connection-settings > summary").click()
                    page.wait_for_timeout(300)
                    s.snap(page, f"onboarding-connected-desktop-{scheme}", full=True)
                    ctx.close()
                for scheme in schemes:
                    for label, size in [("desktop", DESKTOP), ("mobile", MOBILE)]:
                        ctx, page = s.page(size, scheme)
                        s.login(page, base)
                        page.wait_for_selector('#screen[data-connected="true"]', timeout=10000)
                        page.goto(authorize_url(base))
                        s.snap(page, f"authorize-{label}-{scheme}")
                        ctx.close()
        if want("main"):
            with preview("--files") as port:
                base = f"http://127.0.0.1:{port}"
                for phase in ["setup", "connected"]:
                    if phase == "connected":
                        connect_oauth(base)
                    for scheme in schemes:
                        for label, size in MAIN_SIZES:
                            ctx, page = s.page(size, scheme)
                            s.login(page, base)
                            page.wait_for_selector('#screen[data-connected="true"]', timeout=10000)
                            page.wait_for_timeout(600)
                            s.snap(page, f"main-{phase}-{label}-{scheme}", full=label == "mobile")
                            ctx.close()
                # The agent at work, and private mode. Status is rewritten in the browser only.
                for scheme in schemes:
                    ctx, page = s.page(MAIN_SIZES[0][1], scheme)

                    def working(route):
                        response = route.fetch()
                        if not response.ok:
                            return route.fulfill(response=response)
                        data = response.json()
                        data.update(state="AGENT", in_flight=True)
                        route.fulfill(response=response, json=data)
                    page.route("**/api/status", working)
                    s.login(page, base)
                    page.wait_for_selector('#screen[data-connected="true"]', timeout=10000)
                    page.wait_for_timeout(800)
                    s.snap(page, f"main-working-1440x900-{scheme}")
                    page.unroute("**/api/status")
                    page.get_by_role("button", name="Go private", exact=True).click()
                    page.wait_for_selector('#status:text("Private")')
                    s.snap(page, f"main-private-1440x900-{scheme}")
                    page.get_by_role("button", name="Resume AI", exact=True).click()
                    page.keyboard.press("i")
                    page.wait_for_timeout(700)
                    s.snap(page, f"main-sidebar-hidden-1440x900-{scheme}")
                    page.keyboard.press("i")
                    ctx.close()
        if want("states"):
            with preview("--starting") as port:
                base = f"http://127.0.0.1:{port}"
                for scheme in schemes:
                    ctx, page = s.page(DESKTOP, scheme)
                    s.login(page, base)
                    page.wait_for_timeout(1500)
                    s.snap(page, f"state-starting-desktop-{scheme}")
                    ctx.close()
                ctx, page = s.page(MOBILE, "dark")
                s.login(page, base)
                page.wait_for_timeout(1500)
                s.snap(page, "state-starting-mobile-dark")
                ctx.close()
            with preview("--no-stream") as port:
                base = f"http://127.0.0.1:{port}"
                for scheme in schemes:
                    ctx, page = s.page(DESKTOP, scheme)
                    s.login(page, base)
                    page.wait_for_timeout(2500)
                    s.snap(page, f"state-unreachable-desktop-{scheme}")
                    ctx.close()
            # Opened at 127.0.0.1 while BRIDGE_PUBLIC_URL says localhost.
            with preview(public="http://localhost:{port}") as port:
                ctx, page = s.page(DESKTOP, "light")
                s.login(page, f"http://127.0.0.1:{port}")
                page.wait_for_timeout(4000)
                s.snap(page, "state-loopback-alias-desktop-light")
                ctx.close()
        if want("wizard"):
            with wizard() as origin:
                for scheme in schemes:
                    for label, size in [("desktop", DESKTOP), ("mobile", MOBILE)]:
                        ctx, page = s.page(size, scheme)
                        page.goto(origin)
                        page.wait_for_timeout(500)
                        s.snap(page, f"wizard-welcome-{label}-{scheme}", full=True)
                        ctx.close()
        browser.close()
    return s.taken


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="/tmp/agent-computer-shots")
    parser.add_argument("--only", nargs="*", choices=["main", "viewer", "states", "wizard"])
    args = parser.parse_args()
    taken = run(Path(args.output), set(args.only or []))
    print("\n".join(taken))


if __name__ == "__main__":
    main()
