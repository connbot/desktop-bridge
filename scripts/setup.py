#!/usr/bin/env python3
"""Owner-run local setup. Never uploads or prints the generated token."""

import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
path = ROOT / ".env"
if path.exists():
    print(".env already exists; keeping your existing configuration.")
else:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write("BRIDGE_OWNER_TOKEN=" + secrets.token_urlsafe(40) + "\n")
        stream.write("BRIDGE_PUBLIC_URL=http://localhost:8080\n")
    print("Created a private .env (readable only by you) with a new owner token.")
print()
print("Next steps:")
print("  1. Start the computer:   docker compose up -d")
print("     (to build from this checkout instead: docker compose -f compose.yaml -f compose.dev.yaml up -d --build)")
print("  2. Check it is healthy:  python3 scripts/doctor.py --running")
print("  3. Open http://localhost:8080 and sign in with the BRIDGE_OWNER_TOKEN value in .env")
print("     (open .env in an editor; never paste the token into an agent or a chat).")
print("  4. In the viewer, open 'Connect your AI' for the steps to connect your agent.")
print("  5. For hosted agents, pick a remote access option in the guide, then: python3 scripts/doctor.py --remote")
print("Do not publish the internal VNC or CDP ports.")
