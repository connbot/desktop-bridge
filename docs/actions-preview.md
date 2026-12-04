# Try Agent Computer with GitHub Actions

[简体中文](actions-preview.zh-CN.md)

The fastest way to try Agent Computer without Docker on your machine. GitHub Actions
starts the real Docker desktop, Cloudflare gives it a temporary HTTPS address, and
ChatGPT connects to it over OAuth + Streamable HTTP. No OpenAI API key is needed;
your ChatGPT client supplies the model.

A session runs for **60 minutes after it is ready** by default. When it ends or is
cancelled, the computer, its files and browser state are deleted, so download what
you want to keep. This is a development and testing preview; GitHub account quotas
and the Actions terms apply.

> **Before you start:** your ChatGPT account must allow custom MCP apps with **write**
> tools. See [OpenAI's current requirements](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt).

## Shortest path: a temporary address (about 10 minutes)

You need only a GitHub account. No local Docker, no Cloudflare account.

1. **Fork** [connbot/desktop-bridge](https://github.com/connbot/desktop-bridge) to your
   account and, in your fork, enable workflows on the **Actions** tab if GitHub asks.
2. **Choose an owner token.** In your fork, open *Settings → Secrets and variables →
   Actions* and create a repository secret named `BRIDGE_OWNER_TOKEN`: 8–256 characters,
   spaces and symbols allowed (not only whitespace). Use a fresh random password.
   You will type it only on your computer's sign-in page — never in a chat, issue,
   workflow input, code or logs. It signs you in and approves AI access.
3. **Launch.** *Actions → Launch MCP preview → Run workflow* with `mode=preview`,
   `tunnel=quick`, and leave `public_url` empty. Duration defaults to 60 minutes
   (30/120/300/350 are also available).
4. **Copy your addresses.** Wait for the build, tunnel and public smoke test. Expand the
   **Start authenticated HTTPS MCP preview** step log and copy:
   - `MCP endpoint`, like `https://random-name.trycloudflare.com/mcp`
   - `Desktop and OAuth login`, the viewer address
   The run Summary may only appear after the step finishes, so read the step log.
5. **Open your computer.** Visit the viewer address and sign in with the owner token
   from step 2. You should see the live desktop.
6. **Add it to ChatGPT.** In the viewer, open **Connect your AI** and follow the steps,
   or: in ChatGPT on the web, open *Settings → Apps*, turn on **Developer mode**, choose
   **Create**, name it *Agent Computer*, paste the full `/mcp` endpoint, choose
   **OAuth** and, if asked, **dynamic client registration**. No client ID or secret is
   needed. Don't choose "No authentication".
7. **Approve.** ChatGPT opens a consent page on your computer. Sign in with the owner
   token, check that the return address is on `chatgpt.com`, then approve.
8. **Try a first task.** Select the app in a ChatGPT chat and paste the first-task
   prompt from the viewer (it uses a built-in demo page and needs no accounts). Then
   open **Files & activity** in the viewer, download `hello-agent-computer.txt`, and
   check its contents.

In the viewer you can click or type on the desktop at any time, **Pause AI**, **Go
private**, and **Resume AI**. The AI can't undo your pause or private mode.

Whether ChatGPT shows the create-app entry depends on your plan, workspace permissions
and the current product UI. A passing smoke test checks the protocol, not your ChatGPT
account.

## A fixed address: Named Tunnel (optional)

To avoid re-entering a random address each time, use a dedicated Named Tunnel in your
own Cloudflare account:

1. In Cloudflare, configure a public hostname on your domain that points to
   `http://127.0.0.1:8080`, preserving the original Host. Never expose VNC or CDP ports.
2. Save that tunnel's token as the repository Actions secret `CLOUDFLARE_TUNNEL_TOKEN`.
   Never put it in workflow files or public inputs.
3. Run the workflow with `tunnel=named` and `public_url=https://your-domain` (no `/mcp`).
4. In ChatGPT use `https://your-domain/mcp`. Use a tunnel dedicated to this runner and
   don't run two previews at once.

A fixed domain is not permanent hosting. OAuth registrations and grants live in memory:
after a restart, approve again; if ChatGPT reports an unknown or unregistered client,
delete and recreate the app. Refresh-capable clients renew one-hour access tokens within
a 30-day authorization (7-day inactivity limit), but never beyond the end of the run.
Don't put interactive Cloudflare Access email codes in front of `/mcp`; they block
ChatGPT's server-side requests.

## Lifecycle and limits

- The workflow is for developing, testing and demonstrating Agent Computer. It never
  restarts itself and is not long-term hosting. Follow the
  [GitHub Actions terms](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features#actions).
- GitHub-hosted jobs last at most 6 hours. This workflow caps at 360 minutes with up to
  350 interactive minutes, leaving time to build, verify and clean up. Cancelling the
  run closes the tunnel and the computer.
- Quick Tunnel addresses change each run, have no availability guarantee, allow at most
  200 concurrent requests and don't support SSE. Agent Computer returns JSON over
  Streamable HTTP and uses a WebSocket for the live desktop, so SSE isn't needed.
- The runner is disposable. Files, browser sign-ins and receipts don't survive the end,
  a cancel or a re-run. The workspace and browser profile are never uploaded as public
  artifacts.
- OAuth protects the service: knowing the URL doesn't grant control. The owner token is
  not accepted as an MCP bearer token.
- This is a trusted single-owner environment. It can't isolate malicious shell code or
  multiple tenants. Don't sign in to high-value accounts, upload sensitive data, or run
  untrusted code.
- The GitHub token, Cloudflare token, Docker socket and runner filesystem are not mounted
  into the desktop container.

## Verify mode

`mode=verify, tunnel=quick` uses a throwaway random credential, destroys it afterwards,
and needs no owner secret. It runs automatically when preview scripts change on main.
It checks public HTTPS, rejection of unauthenticated requests, OAuth discovery, DCR,
PKCE, resource binding, MCP initialize/tools/list, a real desktop screenshot, a browser
snapshot, a terminal call, the authenticated VNC WebSocket, and token revocation on
sign-out.

References: [Cloudflare Quick Tunnel limits](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) ·
[GitHub Actions limits](https://docs.github.com/en/actions/reference/limits) ·
[OpenAI MCP auth](https://developers.openai.com/plugins/build/auth)
