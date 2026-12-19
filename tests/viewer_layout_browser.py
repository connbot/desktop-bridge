"""Offline browser check of the viewer layout: desktop hero, sidebar, shortcuts and stacking.

Run: .venv/bin/python tests/viewer_layout_browser.py
Uses scripts/ui_preview.py (fake backends, static desktop image). The Docker e2e in CI covers
the real noVNC stream; this covers layout and keyboard behavior that the fake DOM can't.
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "preview-only-owner-token-not-a-secret"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def screen_box(page):
    return page.evaluate("""() => {
        const r = document.querySelector('#screen-shell').getBoundingClientRect();
        return {w: r.width, h: r.height, top: r.top, bottom: r.bottom, left: r.left, right: r.right};
    }""")


def main():
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen([sys.executable, str(ROOT / "scripts/ui_preview.py"), "--port", str(port), "--files"],
                              cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            try:
                httpx.get(base + "/static/style.css", timeout=1)
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_EXECUTABLE_PATH"))
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(base)
            page.get_by_label("Owner access token").fill(TOKEN)
            page.get_by_role("button", name="Show token").click()
            page.get_by_role("button", name="Open computer").click()
            expect(page.locator("#token-visibility")).to_have_attribute("aria-pressed", "false")
            page.wait_for_selector('#screen[data-connected="true"]', timeout=10000)

            # The desktop is the hero: no page scroll, 16:10, most of the width beside the sidebar.
            assert page.evaluate("document.scrollingElement.scrollHeight <= innerHeight + 1"), "page scrolls at 1440x900"
            box = screen_box(page)
            assert abs(box["w"] / box["h"] - 1.6) < 0.02, box
            assert box["w"] > 1000 and box["bottom"] <= 900, box
            assert page.locator("details[open]").count() == 0
            expect(page.locator("#inspector")).to_be_visible()
            expect(page.get_by_role("button", name="Pause AI")).to_be_visible()
            # The file count loads without opening the list.
            expect(page.locator("#file-count")).not_to_have_text("0")

            # Sections are an exclusive accordion in the sidebar.
            page.locator("#workspace-details > summary").click()
            page.get_by_role("button", name="Refresh", exact=True).click()
            expect(page.get_by_role("link", name="hello-agent-computer.txt")).to_be_visible()
            page.locator("#file-search").fill("does-not-exist")
            expect(page.locator("#files")).to_contain_text("No matches")
            page.locator("#file-search").fill("HELLO")
            expect(page.get_by_role("link", name="hello-agent-computer.txt")).to_be_visible()
            page.locator("#connection-settings > summary").click()
            expect(page.get_by_role("button", name="Copy endpoint")).to_be_visible()
            page.locator("#client-hosted").click()
            expect(page.locator("#copy-url")).to_be_hidden()
            page.locator("#remote-open").click()
            page.keyboard.press("ArrowDown")
            expect(page.locator('[data-remote="tailscale"]')).to_be_focused()
            page.keyboard.press("ArrowDown")
            expect(page.locator("#copy-remote")).to_be_disabled()
            page.locator("#remote-domain").fill("agent.acme.org")
            expect(page.locator("#remote-command")).to_contain_text("--public-url https://agent.acme.org")
            page.locator("#remote-download").click()
            expect(page.locator("#remote-command")).to_contain_text("pull tunnel-cloudflare")
            page.keyboard.press("Escape")
            expect(page.locator("#remote-open")).to_be_focused()
            page.locator("#client-local").click()
            assert page.locator("#workspace-details").evaluate("d => d.open") is False
            page.locator("#connection-settings > summary").click()

            # I hides the sidebar, and the desktop grows into the space.
            page.locator("body").click(position={"x": 5, "y": 300})
            page.keyboard.press("i")
            expect(page.locator("#workspace")).to_have_attribute("data-inspector", "closed")
            expect(page.locator("#inspector-toggle")).to_have_attribute("aria-expanded", "false")
            assert page.locator("#inspector").evaluate("e => e.inert") is True
            page.wait_for_timeout(600)
            assert screen_box(page)["w"] > box["w"] + 100
            # Hidden stays hidden after reload (the viewer session cookie survives it).
            page.reload()
            page.wait_for_selector('#screen[data-connected="true"]', timeout=10000)
            expect(page.locator("#workspace")).to_have_attribute("data-inspector", "closed")
            # A number opens the sidebar on that section.
            page.locator("body").click(position={"x": 5, "y": 300})
            page.keyboard.press("2")
            expect(page.locator("#workspace")).to_have_attribute("data-inspector", "open")
            assert page.locator("#workspace-details").evaluate("d => d.open") is True
            # Keys typed into the desktop belong to the remote computer.
            page.locator("#screen-shell").focus()
            page.keyboard.press("i")
            expect(page.locator("#workspace")).to_have_attribute("data-inspector", "open")
            # The toolbar button toggles too.
            page.locator("#inspector-toggle").click()
            expect(page.locator("#workspace")).to_have_attribute("data-inspector", "closed")
            page.locator("#inspector-toggle").click()
            expect(page.locator("#workspace")).to_have_attribute("data-inspector", "open")

            page.locator("#personal-settings > summary").click()
            expect(page.locator("#memory-guide")).to_be_visible()
            expect(page.locator("#edit-profile")).to_be_hidden()
            expect(page.locator("#new-task")).to_be_hidden()
            expect(page.locator("#personal-task-list")).to_be_hidden()
            page.locator("#personal-settings > summary").click()

            # AI controls stay reachable.
            page.get_by_role("button", name="Go private", exact=True).click()
            expect(page.locator("#status")).to_have_text("Private")
            page.get_by_role("button", name="Resume AI", exact=True).click()
            expect(page.get_by_role("button", name="Pause AI", exact=True)).to_be_visible()

            # Narrow screens stack: no sideways scroll, nothing hidden, controls visible.
            for width in (1280, 1024, 768, 390, 320):
                page.set_viewport_size({"width": width, "height": 844})
                page.wait_for_timeout(400)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"overflow at {width}"
                b = screen_box(page)
                assert b["left"] >= 0 and b["right"] <= width and abs(b["w"] / b["h"] - 1.6) < 0.02, (width, b)
                expect(page.get_by_role("button", name="Pause AI")).to_be_visible()
                expect(page.locator("#connection-settings > summary")).to_be_visible()
                # Sidebar headings fit: nothing in a summary row runs past its edge.
                clipped = page.evaluate("""() => [...document.querySelectorAll('.group > summary')].filter(row => {
                    const edge = row.getBoundingClientRect().right;
                    return [...row.children].some(child => child.getBoundingClientRect().right > edge + 0.5);
                }).length""")
                assert clipped == 0, (width, clipped)
                if width < 1024:
                    expect(page.locator("#inspector-toggle")).to_be_hidden()
                    assert page.locator("#inspector").evaluate("e => e.inert") is False
            assert not errors, errors
            browser.close()
    finally:
        server.terminate()
        server.wait(10)
    print("viewer layout browser checks passed")


if __name__ == "__main__":
    main()
