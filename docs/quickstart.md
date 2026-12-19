# Your first task with Agent Computer

[English](quickstart.md) · [简体中文](quickstart.zh-CN.md) · [Project overview](../README.md)

This guide gets you from a fresh checkout to a file you can download. Agent
Computer supplies a Linux desktop, browser and file tools. Your MCP client supplies
the model and decides what to do next; there is no autonomous model loop here.

## First release: try a temporary preview

Start with the [GitHub Actions development/testing guide](actions-preview.md)
([English](actions-preview.md) and Chinese) to run a disposable session from your own fork. No local Docker or
Cloudflare account is needed for its Quick Tunnel route. The default session lasts
60 minutes after readiness; download results before it ends. Files and browser
sessions are deleted when the run ends or is cancelled. GitHub account quotas and
Actions terms apply. Your agent or MCP client still needs to allow custom MCP write tools.

The guide includes connection steps. Once connected, try [the first task below](#4-make-one-small-verifiable-result).
The remaining setup steps are for optional persistent Docker self-hosting.

## Before you start

- **A suitable host:** Linux x86-64 is the most tested target; prebuilt images
  also cover ARM64 (including Apple silicon) and Docker Desktop on macOS/Windows. Allow
  3 GB of memory for the container, additional room for the host, and disk space for a
  browser image plus your files.
- **Installed tools:** Git, Python 3.11+ and [Docker with the Compose plugin](https://docs.docker.com/compose/install/).
  Start Docker before continuing. The commands below use a POSIX shell, such as
  Bash; Windows users need an equivalent shell and a working Linux-container setup.
- **A compatible AI client:** the local MCP endpoint requires Streamable HTTP and
  OAuth authorization-code flow with S256 PKCE and dynamic client registration.
  An arbitrary stdio-only client configuration will not work.
- **Example, ChatGPT:** check [current custom-MCP access requirements](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt)
  before paying for hosting. Computer use requires write tools, not only read/fetch.
- **For the remote connection below:** a host/domain you control with trusted HTTPS.
  Your local viewer working does not make your laptop reachable from a hosted agent.

No model API key is needed on the server for this direct connection. You still
need a suitable client account and must cover any hosting costs yourself. Optional
context storage and external MCP services are separate, disabled-by-default features.

## 1. Start and check the computer

> **Fastest path:** the one-line installer in the [README](../README.md#install) does
> this whole step (and remote access) without Git or Python:
> `curl -fsSL https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.sh | sh`.
> The steps below run from a checkout, which is what you want for development.

Run on the machine that will host Agent Computer:

```sh
git clone https://github.com/connbot/desktop-bridge.git
cd desktop-bridge
python3 scripts/setup.py
python3 scripts/doctor.py
docker compose -f compose.yaml -f compose.dev.yaml up --build -d
```

(`docker compose up -d` alone runs the prebuilt image instead of building.) The directory, Python package and command still use `desktop-bridge`; the product
name is Agent Computer. First build downloads the browser and system packages, so
allow it to finish before checking readiness.

```sh
docker compose ps
python3 scripts/doctor.py --running
```

`doctor.py` is a read-only preflight. It does not install Docker, change your
configuration, create a connection, or prove that the public endpoint works.
For startup failures, inspect `docker compose logs --tail=100 desktop` locally.
Review and redact logs before sharing them.

**Checkpoint:** visit **http://localhost:8080** on the hosting machine. Open `.env`
in your own editor and copy the value of `BRIDGE_OWNER_TOKEN` into the viewer's
owner login. Never paste it into chat, a GitHub issue, or an MCP bearer-token field.
The setup script creates a private `.env` and preserves it on reruns.

The Linux desktop with Chromium opens first. Click or type directly; there is no
control handoff, and watching does not pause the AI. Setup, files/activity and optional
preferences/tasks are in the sidebar, or below the screen on a phone.

Owner input waits for the current AI action to finish, then runs between actions.
Held keys or mouse buttons block new AI actions until released. The client must take
a fresh screenshot or browser snapshot after your input, then continue; you do not
need to resume it manually. Ordinary input does not cancel running commands or
isolate you from background apps that can still change the desktop.

Use **Pause AI** to explicitly block AI actions and attempt to stop tracked managed shell work.
Use **Go private** to also block AI observations and tool access; it stays private
until you choose **Resume AI**. Inspect running apps before entering secrets.
Neither option can undo external effects or guarantee termination of unmanaged processes.

## 2. Give the remote client a reachable endpoint

Open **Agent connection**. If your client runs on the Docker host, copy the local
endpoint and skip HTTPS. Otherwise choose **In the cloud → Set up HTTPS**. Docker
downloads the selected connector on the host. **Download only** caches its image
without changing settings or starting a service.

There are three different addresses to keep straight:

| Address | Who uses it? |
| --- | --- |
| `http://localhost:8080` | You, in a browser on the Docker host, before HTTPS setup |
| `https://computer.example.com/mcp` | Your remote MCP client, after HTTPS setup |
| `http://127.0.0.1:8080/static/demo.html` | Chromium **inside** Agent Computer, for the sample task |

`localhost` always means the machine making the request. A hosted agent such as
ChatGPT cannot directly reach the loopback address on your laptop. Follow the [HTTPS deployment walkthrough](deployment.md)
for a domain, reverse proxy, origin configuration and checks. Keep Docker's 8080
port on loopback; publish only the HTTPS gateway.

For a short disposable test, the repository also has a [GitHub Actions preview](actions-preview.md).
Its files and browser sessions disappear when the run ends; it is not permanent hosting.
OpenAI also documents a [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
for private servers. That route has separate permissions and OAuth reachability
requirements and has not been verified with this project. This guide uses direct HTTPS.

**Checkpoint:** the public viewer loads with a valid certificate, and the deployment
checks show your actual HTTPS origin in OAuth discovery. Once configured for HTTPS,
use that exact origin for the viewer too, rather than switching back to HTTP localhost.

## 3. Connect your agent

Any agent or MCP client that supports Streamable HTTP and OAuth (authorization code,
S256 PKCE, dynamic client registration) can connect. The steps below use ChatGPT as
the worked example, because it is the client this project has verified. For other
clients, such as Claude or Cursor, use the same values wherever the client adds a
remote MCP server, and check that client's documentation for support; they have not
been tested here.

### Example: ChatGPT

Availability checked **October 5, 2026**: OpenAI lists full MCP write access for
Business, Enterprise and Edu on the web; Pro custom MCP access is read/fetch-only.
Workspace permission is also required. Follow the [plan-specific setup instructions](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt)
for the current UI. This project cannot enable those permissions for your account.

Create a custom app (in other clients, a remote MCP server) with these values:

| Field | Value |
| --- | --- |
| Name | `Agent Computer` |
| Transport | Streamable HTTP |
| MCP endpoint | `https://YOUR_HOST/mcp` |
| Authentication | OAuth |
| Client registration, if asked | Dynamic client registration; no static client secret |

Enable developer mode where your workspace allows it, create the app, and scan
its tools. Complete the owner login on **your Agent Computer domain**, review the
client and callback address, then approve. Return to your client to finish adding
and enabling the server. Keep the viewer open beside it.

In ChatGPT, use a regular chat with the custom app selected; OpenAI's separate agent mode
does not use custom apps. You may need to select or mention the app again for
follow-up actions. Confirm actions when the client asks.

**Checkpoint:** ask “Use Agent Computer to report the session state and take a
screenshot. Do not sign in to any website.” You should see an actual tool call and
the same desktop as the viewer. A successful tool scan alone is not this check.

Access tokens still expire after one hour. Clients that register both
`authorization_code` and `refresh_token` receive a rotating refresh token after
owner approval and can renew access without hourly consent. Approval lasts at most
30 days from the original authorization, with a 7-day refresh inactivity limit;
renewing does not extend the 30-day limit. The consent page shows these limits.
Code-only clients keep one-hour authorization and must reauthorize on expiry.

**Upgrading an existing connection:** recreate the app connection (or use a client
flow that re-registers), then approve once so it fetches the new OAuth metadata,
registers refresh support and obtains its first refresh token. Reauthorizing the
same existing code-only client ID does not enable refresh support. Existing access-only tokens cannot be upgraded or refreshed,
including after expiry. A tools-list refresh alone does not issue a refresh token.

**To end access, choose Sign out & revoke** and confirm. This invalidates all
access and refresh tokens, pending codes and viewer sessions. Restarting is
**not** a substitute for revoking access.

By default, Docker Compose keeps client registrations and unexpired grants on
the data volume. They survive a restart with the same volume, owner token and
public URL. Changing the owner token or public URL clears both when you recreate
the container with `docker compose up -d`. With `BRIDGE_OAUTH_STATE=memory`, a
restart clears both as well. Viewer sessions last up to 8 hours. A restart always
ends them and clears pending codes.

Reconnecting the screen does not renew access or extend a temporary GitHub
Actions run (default 60 minutes). A Quick Tunnel may get a new URL on restart.

Refresh tokens are single-use: clients must save the replacement returned by every
refresh and serialize refresh requests. Reusing an older refresh token, including
a retry after a lost response, revokes that entire authorization and requires
reconnection. This deliberately detects stolen-token replay.

The offline regression uses the official MCP Python OAuth client to test discovery,
registration, PKCE and two automatic refreshes after simulated one-hour expiries.
It does not establish a live ChatGPT account's behavior or production availability.
See [OpenAI's refresh-token setup guidance](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt)
and [MCP refresh-token guidance](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization#refresh-tokens).

## 4. Make one small, verifiable result

Send this in a chat with Agent Computer selected:

> Use Agent Computer. Check the session state and start agent control if it is
> READY; if I explicitly paused it or went private, ask me to choose Resume AI.
> After my ordinary input, wait until it finishes and take a fresh observation. Open
> http://127.0.0.1:8080/static/demo.html in the computer's browser. Fill Project note
> with “Hello from Agent Computer”, click Save note, and verify the saved message
> on the page. Create hello-agent-computer.txt in the workspace containing the same
> sentence, then read the file back. Tell me the filename. Use only this local
> sample page and do not sign in to any external account.

**Success looks like:**

1. The shared Chromium shows the acceptance lab and `Saved: Hello from Agent Computer`.
2. Your agent reads back the actual saved file.
3. Expand **Files & activity**. In **Your files**, click **Refresh**, download `hello-agent-computer.txt`, and open it.

The sample page's **Save note** button only updates that page. The separate file
creation is what produces the downloadable result. This small task checks browser
interaction, coding tools and download without relying on an external website.
A screenshot or a model saying “done” is not enough on its own.

### Next: build a small tool and revise it

This optional exercise starts a local server. The default `safe` command policy
may deny that command with `PERMISSION_REQUIRED`. If so, keep the generated file
and stop that step; do not have the model change permission modes or disguise the
command. An owner can separately review [command permissions](deployment.md#command-permissions).
The first task above does not need a shell server.

> Create a single-file HTML budget calculator at budget/index.html in the workspace.
> It should have Transport, Food and Tickets number inputs, initially 20, 40 and 30,
> with a live total. Start a managed local web server from the workspace using
> `python3 -m http.server 8765 --bind 127.0.0.1 --directory budget`. Open
> http://127.0.0.1:8765 in the computer's Chromium. Verify the total is 90, change
> Tickets to 50, and verify it becomes 110. Read back the saved file and tell me
> where to download it. Use sample data only and do not install packages.

Then ask it to add a Miscellaneous input starting at 10 and check that the total
becomes 120 with the other inputs set to 20, 40 and 50. Browser navigation accepts
HTTP(S), so a local web server is needed instead of a `file://` URL. The server
must remain a managed command; do not daemonize it or expose another public port.
Ordinary typing or clicking leaves that managed server running. Explicit **Pause AI**
or **Go private** can stop it; after resuming, restart it from the client if needed.

These prompts are examples, not a promised model success rate. See the
[verification record](validation.md) for the integration tests actually run.

## When something does not work

| Symptom | Check or next step |
| --- | --- |
| Docker command is missing or daemon unreachable | Install/start Docker and rerun `python3 scripts/doctor.py`. Do not weaken socket permissions to silence an error. |
| Build or startup fails | Check free RAM/disk and the local `docker compose logs --tail=100 desktop`. The host must reach the dependency registries during build. |
| Viewer loads but the screen is blank | The screen retries automatically. If it stays disconnected, verify `/healthz` readiness, the hosting lifetime, and proxy WebSocket forwarding; sign in again if authorization expired. |
| OAuth returns to localhost or the wrong domain | Correct `BRIDGE_PUBLIC_URL` to the exact HTTPS origin, with no `/mcp`, and recreate the container with `docker compose up -d`. |
| HTTP viewer login or screen fails after HTTPS setup | Open the configured HTTPS origin; cookies and WebSocket origin checks use it. |
| Your client has no remote-MCP creation or write tools (for ChatGPT, see OpenAI's linked guide) | Recheck account/workspace eligibility and permissions in your client's documentation. A reachable server cannot override them. |
| `PERMISSION_REQUIRED` from a coding tool | The `safe` command policy may deny this operation. Stop the denied step, keep any existing result, and ask the owner to review the policy. Do not automatically retry in `trusted`/`dangerous` mode or disguise the command. |
| `UNAUTHORIZED` or `INVALID_GRANT` | Check the endpoint is still running. Reconnect if the grant is no longer valid, including after a refresh token was reused. Old access-only connections need new client registration and approval for refresh support. Never use the owner token as a bearer token. |
| `Unregistered client` | Check the public URL and data volume, then recreate the connection so the client registers again. |
| `CONTROL_NOT_OWNED` | If you explicitly paused or went private, click **Resume AI**. Only the owner can release those states; `session_start` cannot. Inactivity alone does not pause AI or stop managed commands. |
| `HUMAN_INPUT_ACTIVE` | Let queued input finish and release held keys/buttons; the client should then take a fresh observation, not retry an old action. No handoff button is needed. |
| `STALE_OBSERVATION` | Take a new screenshot or browser snapshot before the next action, including after owner input. |
| `OUTCOME_UNKNOWN` | Inspect the actual page/file/external state before deciding what to do. Do not blindly resend the side effect with a new ID. |
| `AMBIGUOUS_TARGET` | Refresh the browser snapshot and use an exact, unique accessible role/name, or inspect a screenshot. |
| File is missing or download returns 413 | Verify it is under `/data/workspace`. Viewer downloads are limited to 20 MiB per file; copy larger files out with your host's Docker tools. |
| Preferences say storage is disabled | Expected by default. Enable a [context provider](context-providers.md) only if you need it. It is not required for the first task. |

For help, use the [support checklist](../CONTRIBUTING.md#getting-help).

## Stop, resume and keep your files

```sh
docker compose stop
docker compose start
```

The named volume keeps workspace files, the browser profile, receipts and, by
default, OAuth approvals. Running processes stop and model tasks do not resume
automatically. Download important results and back up the volume privately. Do not run
`docker compose down -v` unless you intend to delete that data. Read the
[security boundaries](../SECURITY.md) before connecting personal accounts.

### Optional web setup wizard

The [web initializer review build](initializer.md) offers guided setup with a
required GitHub account and optional Cloudflare. It is not a deployed service yet;
its offline demo creates only fictional resources. It provides no platform domain.
Quick addresses change on restart; a user's fixed domain does not preserve the
computer's files or guarantee that your agent's registration survives a new run.
