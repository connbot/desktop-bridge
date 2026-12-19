# Agent Computer

**A self-hosted Linux desktop for MCP clients.**

Watch your agent use Chromium, run commands and save files. You can click or type on the same
desktop, pause the agent or make the screen private. Connect a client with Streamable HTTP,
OAuth and write-tool support. We've tested ChatGPT; check support in other clients before setup.

File editing, shell and code execution come from **[Coding Tools MCP](https://github.com/xyTom/coding-tools-mcp)**,
also built by xyTom. One MCP connection brings those tools and the browser into one workspace.

**Early preview · One trusted owner · Apache-2.0** ·
[简体中文上手](docs/quickstart.zh-CN.md) · [Changelog](CHANGELOG.md)

![The Agent Computer viewer preview: a sample desktop with AI access controls beneath it, and a sidebar for setup, files and settings](docs/media/agent-computer-viewer.png)

## Install

One command, then one address. It needs [Docker](https://docs.docker.com/get-docker/)
(Docker Desktop on macOS and Windows) and about 3 GB of free memory. Images are prebuilt
for x86-64 and ARM64, including Apple silicon.

**macOS / Linux**

```sh
curl -fsSL https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.sh | sh
```

**Windows** (PowerShell)

```powershell
irm https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.ps1 | iex
```

Then open **http://localhost:8080** and sign in with the owner token. The installer saves
it in `~/agent-computer/.env` (`BRIDGE_OWNER_TOKEN`) and only prints it if you add
`--show-token` (`-ShowToken` on Windows). The owner token is your password. Never paste it
into an agent or a chat.

The installer checks Docker and tells you what to fix, creates the token, starts the
desktop, and prints the address for your agent. Run it again at any time to update or to
change remote access; your token, settings and files are kept.

### Remote access

Agents on the same computer can use `http://localhost:8080/mcp`. Hosted agents (ChatGPT,
Claude and others) need a public HTTPS address. Pick the row that fits; each is the same
installer with one option:

| Your situation | Add to the command | Agents connect to |
| --- | --- | --- |
| Just trying it, no account | `--remote cloudflare-quick` | `https://<random>.trycloudflare.com/mcp`, which changes when the tunnel restarts |
| Home computer, want a stable address, no domain | `--remote tailscale` ([Funnel](https://tailscale.com/kb/1223/funnel) on, auth key in `TS_AUTHKEY`) | `https://agent-computer.<tailnet>.ts.net/mcp` |
| You have a domain on Cloudflare | `--remote cloudflare --public-url https://agent.example.com` (tunnel token in `CLOUDFLARE_TUNNEL_TOKEN`) | `https://agent.example.com/mcp` |
| Server with a public IP and a domain | `--remote https --domain agent.example.com` (ports 80 and 443 open) | `https://agent.example.com/mcp` |
| Mainland China, no public IP | `--remote frp --public-url https://agent.example.com` with your own VPS ([中文指南](docs/frp-china.zh-CN.md)) | `https://agent.example.com/mcp` |

In the viewer, choose **Agent connection → In the cloud → Set up HTTPS**. Select a connector
to get a command for the host. **Download only** caches the Docker image without starting a
service or changing your settings. For **Set up access**, run the command on the host, not
inside the desktop. The installer fetches the selected connector before updating your settings.
No separate Cloudflare, Tailscale, Caddy or frp app is needed. For a custom installation folder,
run from that folder or pass `--dir PATH` (`-Dir` on Windows).

Setup restarts the desktop and exposes its sign-in page. An address change revokes existing
approvals. Open the printed HTTPS address and sign in again.

Every option keeps the desktop on `127.0.0.1` and sends traffic through the gateway's own
sign-in and OAuth. Don't add a login wall such as Cloudflare Access or Basic Auth in front
of it: agents must be able to reach OAuth discovery and `/mcp` themselves. To check the
public address from the host, choose **Check HTTPS** in the viewer or run:

```sh
cd ~/agent-computer && docker compose exec desktop python3 -m desktop_bridge.remote_check
```

In mainland China, if the image download is slow, add
`--image ghcr.m.daocloud.io/connbot/desktop-bridge:latest`.

<details>
<summary>Other ways to run it</summary>

- **From a checkout (developers):** `git clone https://github.com/connbot/desktop-bridge && cd desktop-bridge`,
  `python3 scripts/setup.py`, then `docker compose -f compose.yaml -f compose.dev.yaml up -d --build`
  and `python3 scripts/doctor.py --running`. Use `--remote` in `doctor.py` to check public access.
- **Without Docker on your machine:** the [GitHub Actions preview](docs/actions-preview.md)
  ([中文](docs/actions-preview.zh-CN.md)) gives you a temporary address in about 10 minutes.
- **Fly.io:** see [docs/fly-deployment.md](docs/fly-deployment.md).

</details>

> **Check your client first.** It must support remote MCP servers over **Streamable HTTP**
> with **OAuth** (dynamic client registration) and be allowed to use **write** tools.
> Example, ChatGPT: OpenAI currently lists full MCP write access for Business, Enterprise
> and Edu; Pro is read/fetch-only, and workspace admins can restrict it. See
> [OpenAI's current requirements](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt)
> (checked October 5, 2026). For other clients, see their own documentation. We have not
> tested them.

## Connect your agent

In the viewer, open **Agent connection**.

1. **Choose where the client runs.** An agent on this host can use the local endpoint.
   A hosted client can't reach `localhost`; choose **In the cloud** and follow
   [Remote access](#remote-access). The HTTPS check doesn't grant access or verify
   your client's permissions.
2. **Add a remote MCP server.** In your agent or MCP client, add a server (some call it a
   custom connector or custom app) with the endpoint shown in the viewer, the
   **Streamable HTTP** transport and **OAuth**. If asked, choose **dynamic client
   registration**. No client ID or secret is needed, and never paste your owner token
   into the client.
   - *Example, ChatGPT:* on the web, open *Settings → Apps*, turn on **Developer mode**,
     choose **Create** and name it *Agent Computer*.
   - Other clients, such as Claude or Cursor, use the same endpoint and OAuth wherever
     they add a remote MCP server. We have only verified ChatGPT, so check your client's
     documentation for remote MCP and OAuth support.
3. **Approve access.** Your agent opens a consent page on your computer. Sign in with
   your owner token, check that the return address belongs to your agent's service (for
   ChatGPT, `chatgpt.com`), and approve.
4. **Try a first task.** Give your agent, with Agent Computer enabled:

   > Use Agent Computer to open http://127.0.0.1:8080/static/demo.html in its browser.
   > Fill Project note with “Hello from Agent Computer”, click Save note, and verify
   > the message on the page. Create hello-agent-computer.txt in the workspace with
   > the same sentence and read it back. Do not sign in to any external account.

   Watch it happen in the viewer, then open **Files & activity** and download
   `hello-agent-computer.txt`. That's your first verified result.

Next, try the [build-and-revise tutorial](docs/quickstart.md#next-build-a-small-tool-and-revise-it),
which builds a budget calculator and checks it in Chromium. The
[full quickstart](docs/quickstart.md) covers accounts, addresses, authorization expiry
and troubleshooting.

Clients that support refresh tokens renew one-hour access tokens automatically within a 30-day
authorization (7-day inactivity limit). Approved clients stay connected across restarts and
updates; signing out and revoking ends access for every client.
No model API key or subscription is needed on the server.

## What can you use it for?

- **Research with a saved result.** Visit official sources, compare options, save a short report with links.
- **Work with files.** Transform sample data with a script and save the output for download.
- **Build something small.** Write an HTML page or a personal tool, open it in Chromium, and check it.
- **Improve the result.** Ask for a change, check the revision in the same environment, download it.

These are task ideas, not success-rate benchmarks. Start with public information and sample files.

## One shared computer

The desktop opens first after sign-in. There is no take-control cycle: click or type
whenever you like, and watching never pauses the AI.

- **Use it directly.** Your input waits for the current AI action to finish, then runs
  between actions. Held keys or mouse buttons block new AI actions until released.
- **Pause AI.** Blocks new AI actions and tries to stop tracked shell processes.
  **Resume AI** releases it.
- **Go private.** Also blocks AI observations and tool access until you choose
  **Resume AI**. You can still use the desktop. Check running apps before typing secrets.
- **Sign out & revoke.** After you confirm, ends every viewer session and every
  approved AI client's access. Files and the browser profile are kept.

Ordinary clicks don't cancel running commands; use **Pause AI** when you want work to
stop. Pause and private mode can't undo submitted forms or other external effects.
The screen reconnects automatically after a network blip and tells you what to check if
it can't.

## Keep your work

The Docker volume keeps workspace files, the browser profile and action receipts across
restarts (running processes and model tasks are not resumed).

```sh
docker compose stop    # stop the computer
docker compose start   # start it again
```

Download or back up what matters. Avoid `docker compose down -v` unless you mean to
delete the volume. Actions preview files are always temporary.

## How it works

```text
Your agent → OAuth + MCP → Agent Computer
                       ├─ Linux desktop + Chromium
                       ├─ Coding Tools MCP → files, terminal, code
                       └─ Web viewer → watch + use the desktop, download files
```

Your agent plans the task and calls tools; the server has no background model loop or
scheduler. Browser automation and desktop control share one visible Chromium session.
Self-hosted files live in `/data/workspace` on a persistent volume. Other MCP clients
can connect if they support Streamable HTTP and OAuth with dynamic registration.
More in [architecture](docs/architecture.md).

## Optional memory and tools

Both are **off by default**; the desktop works without them.

- **[Personal context](docs/context-providers.md):** save selected preferences, goals and
  task progress in a local or Postgres-compatible store. The client reads and updates
  them; a saved task never starts itself.
- **[External MCP tools](docs/optional-mcp.md):** expose an allowlist of tools from
  remote MCP servers you configure.

The default Coding Tools command policy is `safe`, so some shell operations are denied
on purpose. Don't switch modes just to get past one; see
[command permissions](docs/deployment.md#command-permissions). Configuration changes
need a restart.

## Security and current limits

Use this with one trusted owner and low-sensitivity data. The browser, gateway and shell
share one container; it is not a security boundary against malicious code, a hostile
agent or other tenants.

- Chromium runs without its inner sandbox inside a non-root container that shares the host kernel; network egress is not restricted.
- Shell commands can reach container-local services; private ports don't isolate valuable credentials from code in the container.
- The volume holds browser sessions and tool receipts that may contain sensitive output. Protect it like other private data.
- Use test accounts and minimal permissions. The server can't tell whether an action is a purchase or whether you approved it.

Report security issues via [SECURITY.md](SECURITY.md); never put tokens or private data in public issues.

## Troubleshooting

| You see | Do this |
| --- | --- |
| The installer stops with an error | It names the missing piece (Docker, Compose, a running daemon, a domain or token) and the fix. Fix it and run the same command again. |
| Remote check reports FAIL | Each line ends with a **Next:** step. A login wall, Basic Auth or a wrong `BRIDGE_PUBLIC_URL` are the usual causes. |
| `doctor.py` reports FAIL | Each line ends with a **Next:** step. Fix that one and rerun. |
| “That token didn’t match” | Copy `BRIDGE_OWNER_TOKEN` from `.env` again, without spaces or quotes. |
| “Your computer is starting” | The first start can take a minute. Wait, or run `docker compose logs --tail=100 desktop` in `~/agent-computer`. |
| “Can’t open the desktop stream” | `docker compose ps`, then check the logs. If you changed the address or port, reload. |
| “Open the configured address” | Open the exact `BRIDGE_PUBLIC_URL`. `localhost` and `127.0.0.1` are interchangeable locally. |
| Agent: unknown or unregistered client | The owner token or public address changed (this clears approvals), or access was revoked. Remove the server in your agent or client and add it again. |

## Project

- [Verification record](docs/validation.md): Linux x86-64 Docker tests for browser and desktop control, OAuth, Coding Tools, view-only enforcement and restart persistence.
- [Deployment](docs/deployment.md) · [Fly.io](docs/fly-deployment.md) · [Contributing](CONTRIBUTING.md) · [Roadmap](ROADMAP.md)
- **Setup wizard (local review build).** A Chinese, beginner-oriented initializer lives in [`initializer/`](initializer/README.md). It is not deployed or production-accepted; see [the initializer guide](docs/initializer.md).
- [Community launch copy and demo storyboard](docs/community-launch.txt) · 本项目已链接认可 [LINUX DO 社区](https://linux.do/)。

### Credits and license

- **[Coding Tools MCP by xyTom](https://github.com/xyTom/coding-tools-mcp):** files, shell, processes and code editing over private stdio.
- **Cua:** desktop screenshots, pointer and keyboard control.
- **Playwright:** structured browser actions in the same Chromium session.
- **noVNC and x11vnc:** the live shared desktop.
- **Inter** (SIL OFL 1.1), self-hosted for the viewer.

Source is [Apache-2.0](LICENSE); dependencies keep their own licenses
([third-party notices](THIRD_PARTY_NOTICES.md)). Agent Computer is an independent
project with no OpenAI, Muse or Cua affiliation. The repository and Python package are
still named `desktop-bridge` for compatibility. Dependencies are pinned where practical,
including the reviewed Coding Tools commit in `pyproject.toml`; rebuilds are not
byte-for-byte reproducible.
