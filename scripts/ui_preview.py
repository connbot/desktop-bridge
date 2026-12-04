#!/usr/bin/env python3
"""Local UI preview server for design work. Fake backends; never for deployment.

Serves the real FastAPI viewer, login, and OAuth pages with in-memory fakes in
place of the desktop, browser, and Coding Tools. A stub noVNC module draws a
static sample desktop, so the viewer can be reviewed without Docker.

  python scripts/ui_preview.py --port 8090
  python scripts/ui_preview.py --port 8090 --starting      # desktop never becomes ready
  python scripts/ui_preview.py --port 8090 --no-stream     # stream unavailable

The owner token is printed to the terminal because it is a throwaway preview
value, not a deployment secret.
"""
from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUB = Path(__file__).resolve().parent / "ui_preview" / "novnc"
PREVIEW_TOKEN = "preview-only-owner-token-not-a-secret"


def build(args, root: Path):
    from mcp import types

    from desktop_bridge.app import Runtime, create_app
    from desktop_bridge.plugins import MCPPlugins

    class FakeDesktop:
        async def screenshot(self):
            return b""

        async def perform(self, payload):
            return {"ok": True}

    class FakeBrowser:
        async def connect(self):
            pass

        async def close(self):
            pass

        async def snapshot(self):
            return {"tab_id": "t", "tabs": [], "url": "about:blank", "snapshot": ""}

        async def tab_state(self):
            return {"tab_id": "t", "tabs": []}

        async def perform(self, payload, *, observation, guard):
            return {"ok": True}

    class FakeCoding:
        permission_mode = "safe"
        tools = [types.Tool(name="read_file", description="Read",
                            inputSchema={"type": "object", "properties": {}})]

        async def connect(self):
            pass

        async def close(self):
            pass

        async def call(self, name, arguments):
            return types.CallToolResult(content=[])

    class PreviewRuntime(Runtime):
        async def start(self):
            await super().start()
            if args.starting:
                self.ready = False

    workspace = root / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    if args.files:
        (workspace / "hello-agent-computer.txt").write_text("Hello from Agent Computer\n")
        (workspace / "research").mkdir(exist_ok=True)
        (workspace / "research" / "laptop-comparison.md").write_text("# Comparison\n" * 120)
        (workspace / "budget").mkdir(exist_ok=True)
        (workspace / "budget" / "index.html").write_text("<!doctype html>" + "x" * 5400)
    # Empty plugin set: the preview must never read BRIDGE_MCP_CONFIG or contact external servers.
    runtime = PreviewRuntime(root, desktop=FakeDesktop(), browser=FakeBrowser(), coding=FakeCoding(),
                             plugins=MCPPlugins())
    if args.files:
        for kind, detail in [("session_start", "AI session started"),
                             ("browser", "navigate"), ("coding", "coding_write_file"),
                             ("browser", "click"), ("coding", "coding_read_file")]:
            runtime.session.event(kind, detail)
    if not args.no_stream:
        os.environ["BRIDGE_NOVNC"] = str(STUB)
    else:
        os.environ["BRIDGE_NOVNC"] = str(root / "missing-novnc")
    base = args.public_url or f"http://127.0.0.1:{args.port}"
    return create_app(root, PREVIEW_TOKEN, base, runtime)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--public-url", help="simulated BRIDGE_PUBLIC_URL")
    parser.add_argument("--starting", action="store_true", help="never report ready")
    parser.add_argument("--no-stream", action="store_true", help="serve no noVNC stream")
    parser.add_argument("--files", action="store_true", help="seed sample files and activity")
    args = parser.parse_args()
    import uvicorn

    with tempfile.TemporaryDirectory() as tmp:
        app = build(args, Path(tmp))
        print(f"Agent Computer UI preview: http://127.0.0.1:{args.port}  token: {PREVIEW_TOKEN}", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
