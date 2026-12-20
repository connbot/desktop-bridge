# Changelog

## 0.2.0 - 2026-12-20

### Setup and recovery
- Start locally, then choose how to connect an agent. **Download only** caches the connector image without starting a tunnel. The installer now checks that it can pull the connector before switching profiles.
- The viewer now distinguishes opening the desktop from approving an agent. After a temporary save failure, personal settings and tasks become editable again. A late save response no longer clears a reopened draft.

### Added (easy install and remote access)
- **One-line installers.** Use `install.sh` on Linux and macOS, or `install.ps1` on Windows. On Windows it uses Docker Desktop, or it runs the Linux installer inside a WSL2 distro that has Docker.
  - The installers check Docker, Compose, the daemon and the CPU, and give a specific fix when something is missing. They create a 54-character owner token in a private `.env`, start the desktop and print the agent address.
  - Running them again is safe: the token, settings and files are kept.
  - The token is printed only with `--show-token`. Secrets are refused as command-line arguments, and remote modes are refused while the token is weak.
- **Prebuilt multi-arch images** (amd64 and arm64) published to `ghcr.io/connbot/desktop-bridge` from `main` and version tags. Each architecture is smoke-tested before it is published.
- **Remote access profiles in Compose.** The profiles are `cloudflare-quick` (temporary trycloudflare.com address, no account), `cloudflare` (named tunnel), `tailscale` (Funnel), `https` (Caddy with automatic certificates) and `frp` (your own VPS). Pick one with `--remote` in the installer. The desktop stays on `127.0.0.1` in every mode.
  - A Quick Tunnel's random address is detected automatically, and the gateway restarts if it changes.
- **Remote access check.** It tests HTTPS, address match, OAuth discovery, the `/mcp` challenge, client registration, the approval page and the desktop stream, the way a hosted agent sees them. It also recognizes login walls, Basic Auth and interstitial pages.
  - Run it with `python3 scripts/doctor.py --remote` or `docker compose exec desktop python3 -m desktop_bridge.remote_check`, or use **Check remote access** in the viewer. It registers nothing and never sends your owner token.
- **Remote access choices in the setup guide.** The HTTPS step lets you pick an option, copy its exact command for macOS/Linux or Windows, and check the result live.
- [`docs/frp-china.zh-CN.md`](docs/frp-china.zh-CN.md): a Chinese guide for mainland China without a public IP. It covers frp through a Hong Kong or overseas VPS with Caddy, the ICP filing note, and an image mirror.

### Changed (easy install)
- Approved agents stay connected across restarts and updates. OAuth clients and grants are stored as token digests in `/data/state/oauth.sqlite3` (mode 0600). Changing the owner token or the public address still revokes every approval. Set `BRIDGE_OAUTH_STATE=memory` for the old behavior.
- `compose.yaml` runs the prebuilt image. `compose.dev.yaml` builds from source: `docker compose -f compose.yaml -f compose.dev.yaml up -d --build`.
- The gateway warns at startup when a public address is used with a short owner token or without HTTPS.

### Fixed
- Chromium no longer refuses to start after the container is recreated, for example after an update. Before, a stale profile lock on the data volume still named the old container.

### Changed (layout and finish)
- The viewer is now an app window, not a scrolling page. A unified translucent title bar holds the product, the connection state and the tools. The live desktop is the hero, sized as the largest 16:10 frame that fits, with one glass control bar beneath it for AI access. Setup, files and activity, preferences, and a "This computer" summary live in a collapsible sidebar, so you can follow setup or open files without the desktop scrolling away.
- The desktop frame shows the session at a glance: an accent glow while the agent is working, a blue ring in private mode and an amber ring while paused.
- Keyboard shortcuts work while focus is outside the desktop and form fields: **I** toggles the sidebar, **F** goes full screen, and **1–3** open the sidebar sections. The sidebar choice is remembered.
- The file count in the sidebar refreshes in the background (every 30 seconds while the list is closed), so it no longer reads 0 before you open it.
- Refined materials across the viewer, sign-in, consent page, dialogs and setup wizard: hairline borders, layered soft shadows, concentric corner radii, translucent materials with a solid fallback, spring transitions that respect reduced motion, consistent line icons, and a more legible dark mode. Below 1024px everything stacks; nothing is hidden.

### Changed (positioning)
- The product is now "Give your agent a computer" (给你的 Agent 一台电脑) in the README, viewer, consent page, setup wizard and docs. Any agent or MCP client that supports Streamable HTTP and OAuth with dynamic client registration can connect; ChatGPT remains the worked example and the only client verified so far. The **Connect your AI** guide is client-agnostic, with ChatGPT, Claude and Cursor mentioned only as examples.

### Added
- A guided **Connect your AI** setup in the viewer: five steps (running, HTTPS, add in ChatGPT, approve, first task) that check themselves off from live status, a progress banner, and a copyable first task.
- Clear connection states on the desktop: starting, unreachable (with `docker compose` next steps) and wrong-address, instead of an endless “Reconnecting…”.
- Dark mode that follows the system setting, with a toggle that remembers your choice, across the viewer, consent page and setup wizard.
- A **Deny** button on the OAuth consent page. Denial still requires the CSRF token and only redirects to a registered callback, with `error=access_denied`.
- `docs/actions-preview.md`, an English guide for the GitHub Actions preview.
- `scripts/ui_preview.py` and `scripts/ui_screenshots.py` for reviewing the UI without Docker.

### Changed
- One design system (`static/tokens.css`) for the viewer, consent page, demo page and setup wizard: a 12px minimum type size, WCAG AA contrast, a self-hosted Inter font (no CDN), and responsive layouts that stack instead of hiding content.
- “Disconnect & revoke” is now **Sign out & revoke** and asks for confirmation, listing exactly what ends and what is kept.
- Errors are written for people: wrong token, expired session, rate limits, oversized uploads, and Pydantic validation messages now say what happened and what to do.
- The file list refreshes itself while **Files & activity** is open.
- `scripts/doctor.py` and `scripts/setup.py` end each problem with a **Next:** step, check that `.env` sets an owner token (without printing it), and tell a stopped service from one that is still starting.
- The README is reorganized around the shortest path to a first result.
- Context exports download as `agent-computer-context.json`.

### Fixed
- Opening the viewer at `127.0.0.1` when `BRIDGE_PUBLIC_URL` uses `localhost` (or the reverse) signed in but never connected the desktop. Loopback aliases of a loopback public URL are now one origin; public origins remain exact-match.

## 0.1.0 - 2026-10-06

### Added
- An on-demand GitHub Actions development/testing preview, with a guided first file task and explicit session expiry/data-loss limits.
- A read-only setup doctor for Docker, Compose, configuration, and optional local readiness checks.
- First-success walkthroughs, deployment checkpoints, and troubleshooting guidance.
- Contribution and security guidance, bug/feature forms, and a pull-request checklist.
- Regression tests for delayed viewer status responses across logout and re-login.

### Changed
- Public product branding is now **Agent Computer**, with Muse-style computer use inside ChatGPT as the introduction.
- Documentation separates the execution environment from the AI client's reasoning, and distinguishes supported setup from unverified integrations.
- Docker Compose forwards the owner's explicit `BRIDGE_CODING_PERMISSION_MODE` setting. The default remains `safe`.

### Fixed
- Private takeover no longer prevents the authenticated owner from refreshing their file list; AI observations remain blocked.
- The sample app sidebar now uses the Agent Computer brand consistently with the viewer.
- A delayed status response could reopen the viewer after logout, or an old authentication failure could hide a newer logged-in session. Obsolete status responses are now ignored.

### Compatibility
- Existing `BRIDGE_*` configuration, `desktop_bridge` package, MCP tool names, API routes, and persistent data formats remain unchanged.
- This is still a single-owner self-hosted preview. No always-on model loop or scheduler is included.

## Initial preview

The initial implementation combined a Linux desktop, Chromium, Coding Tools MCP, OAuth, owner controls, persistent files, and optional context/MCP integrations. Earlier validation evidence is retained in [the verification record](docs/validation.md).
