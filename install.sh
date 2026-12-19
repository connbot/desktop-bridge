#!/bin/sh
# Agent Computer installer for Linux and macOS (Windows: install.ps1).
#
#   curl -fsSL https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --remote cloudflare-quick
#
# Safe to run again: it keeps your owner token and settings, refreshes
# compose.yaml, pulls the current image and restarts. It never prints the
# owner token unless you pass --show-token, and never takes secrets on the
# command line (they would land in shell history and process lists).
#
# Remote access modes (--remote):
#   local             this computer only, http://localhost:8080 (default)
#   cloudflare-quick  temporary https://*.trycloudflare.com address, no account
#   cloudflare        named Cloudflare Tunnel; needs CLOUDFLARE_TUNNEL_TOKEN and --public-url
#   tailscale         Tailscale Funnel, stable https://<name>.<tailnet>.ts.net; needs TS_AUTHKEY
#   https             public server with a domain pointing at it; needs --domain
#   frp               frp client to your own VPS; needs frpc.toml and --public-url
set -eu

REPO_RAW="${AGENT_COMPUTER_RAW:-https://raw.githubusercontent.com/connbot/desktop-bridge}"
DEFAULT_IMAGE="ghcr.io/connbot/desktop-bridge:latest"
CHINA_IMAGE="ghcr.m.daocloud.io/connbot/desktop-bridge:latest"
MIN_TOKEN=24
CONNECTORS="https:https cloudflare:tunnel-cloudflare cloudflare-quick:tunnel-quick tailscale:tunnel-tailscale frp:tunnel-frp"

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
warn() { printf 'Warning: %s\n' "$*" >&2; }
die() { printf '\nError: %s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
Usage: install.sh [options]

  --remote MODE        local | cloudflare-quick | cloudflare | tailscale | https | frp
                       (default: keep the current mode, or local on first install)
  --public-url URL     the https:// address agents will use (cloudflare, frp)
  --domain NAME        your domain for --remote https (DNS must point here)
  --dir DIR            install directory (default: the current directory if it
                       holds an installation, otherwise ~/agent-computer)
  --image IMAGE        image to run (default: ghcr.io/connbot/desktop-bridge:latest;
                       mainland China: ghcr.m.daocloud.io/connbot/desktop-bridge:latest)
  --ref REF            git branch or tag to fetch compose.yaml from (default: main)
  --compose-file PATH  use a local compose.yaml instead of downloading one
  --rotate-token       generate a new owner token (disconnects every agent)
  --show-token         print the owner token at the end
  --no-start           write configuration only
  --dry-run            show what would happen, change nothing
  -h, --help           this help

Secrets come from the environment or a hidden prompt, never from arguments:
  CLOUDFLARE_TUNNEL_TOKEN  for --remote cloudflare
  TS_AUTHKEY               for --remote tailscale (first run only)
EOF
}

# ---------------------------------------------------------------- helpers

run() {
    if [ "$DRY_RUN" = 1 ]; then
        say "+ $*"
    else
        "$@"
    fi
}

compose() {
    if [ "$DRY_RUN" = 1 ]; then
        say "+ docker compose $*"
        return 0
    fi
    (cd "$DIR" && docker compose "$@")
}

# Read KEY from .env (last assignment wins). Values stay in variables only.
env_get() {
    [ -f "$ENV_FILE" ] || return 0
    sed -n "s/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}$1=//p" "$ENV_FILE" | tail -n 1 |
        sed "s/^[\"']//; s/[\"']\$//"
}

# Queue KEY=VALUE for .env; applied atomically by env_write.
PENDING=""
env_set() {
    case "$2" in *"
"*) die "refusing a multi-line value for $1" ;; esac
    PENDING="$PENDING$1=$2
"
}

env_write() {
    if [ "$DRY_RUN" = 1 ]; then
        say "+ update $ENV_FILE: $(printf '%s' "$PENDING" | sed 's/=.*//' | tr '\n' ' ')(values hidden)"
        return 0
    fi
    old_umask=$(umask)
    umask 077
    tmp="$ENV_FILE.tmp.$$"
    : > "$tmp"
    if [ -f "$ENV_FILE" ]; then
        keys=$(printf '%s' "$PENDING" | sed 's/=.*//')
        while IFS= read -r line || [ -n "$line" ]; do
            key=$(printf '%s' "$line" | sed -n 's/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}\([A-Za-z_][A-Za-z0-9_]*\)=.*/\2/p')
            if [ -n "$key" ] && printf '%s\n' "$keys" | grep -qx "$key"; then
                continue
            fi
            printf '%s\n' "$line" >> "$tmp"
        done < "$ENV_FILE"
    else
        printf '# Agent Computer settings. Private: contains your owner token.\n' >> "$tmp"
    fi
    printf '%s' "$PENDING" >> "$tmp"
    chmod 600 "$tmp"
    mv "$tmp" "$ENV_FILE"
    umask "$old_umask"
    PENDING=""
}

new_token() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -base64 40
    else
        head -c 40 /dev/urandom | base64
    fi | tr '+/' '-_' | tr -d '=\n'
}

# Hidden prompt from the terminal (works under curl | sh). Empty if no terminal.
ask_secret() {
    secret=""
    if [ -r /dev/tty ] && [ -w /dev/tty ] && ( : < /dev/tty ) 2>/dev/null; then
        printf '%s' "$1" > /dev/tty
        stty -echo < /dev/tty 2>/dev/null || true
        IFS= read -r secret < /dev/tty || true
        stty echo < /dev/tty 2>/dev/null || true
        printf '\n' > /dev/tty
    fi
    printf '%s' "$secret"
}

fetch() {
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --proto '=https' --tlsv1.2 "$1" -o "$2"
    elif command -v wget >/dev/null 2>&1; then
        wget -q --https-only -O "$2" "$1"
    else
        die "curl or wget is needed to download compose.yaml."
    fi
}

valid_https_origin() {
    printf '%s' "$1" | grep -Eq '^https://[A-Za-z0-9.-]+(:[0-9]+)?$'
}

# ---------------------------------------------------------------- checks

check_platform() {
    case "$(uname -s)" in
        Linux) OS=linux ;;
        Darwin) OS=macos ;;
        MINGW* | MSYS* | CYGWIN*) die "On Windows, run install.ps1 in PowerShell instead:
  irm $REPO_RAW/main/install.ps1 | iex" ;;
        *) die "Unsupported system $(uname -s). Agent Computer runs on Linux, macOS and Windows." ;;
    esac
    case "$(uname -m)" in
        x86_64 | amd64 | aarch64 | arm64) ;;
        *) die "Unsupported CPU $(uname -m). Images exist for x86-64 (amd64) and ARM64." ;;
    esac
}

check_docker() {
    if ! command -v docker >/dev/null 2>&1; then
        if [ "$OS" = macos ]; then
            die "Docker is not installed. Install Docker Desktop (https://docs.docker.com/desktop/setup/install/mac-install/)
or OrbStack (https://orbstack.dev), start it, then run this installer again."
        fi
        die "Docker is not installed. Install Docker Engine with the Compose plugin:
  curl -fsSL https://get.docker.com | sh
  sudo usermod -aG docker \"\$USER\"   # then sign out and back in
(or follow https://docs.docker.com/engine/install/), then run this installer again."
    fi
    if ! docker compose version >/dev/null 2>&1; then
        die "Docker Compose v2 is missing. Update Docker Desktop, or install the docker-compose-plugin
package (https://docs.docker.com/compose/install/linux/), then run this installer again."
    fi
    if ! info=$(docker info 2>&1 >/dev/null); then
        case "$info" in
            *"permission denied"*) die "You cannot use Docker yet. Run: sudo usermod -aG docker \"\$USER\", sign out and back in,
then run this installer again. (Do not make the Docker socket world-writable.)" ;;
            *) if [ "$OS" = macos ]; then
                   die "Docker is installed but not running. Open Docker Desktop (or OrbStack), wait until it is ready, then run this again."
               fi
               die "Docker is installed but not running. Start it with: sudo systemctl start docker
then run this installer again." ;;
        esac
    fi
    say "Docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?') and $(docker compose version --short 2>/dev/null | sed 's/^/Compose /') are ready."
}

check_memory() {
    kb=""
    if [ -r /proc/meminfo ]; then
        kb=$(sed -n 's/^MemTotal:[[:space:]]*\([0-9]*\).*/\1/p' /proc/meminfo)
    elif command -v sysctl >/dev/null 2>&1; then
        bytes=$(sysctl -n hw.memsize 2>/dev/null || echo "")
        [ -n "$bytes" ] && kb=$((bytes / 1024))
    fi
    if [ -n "$kb" ] && [ "$kb" -lt 3500000 ]; then
        warn "this machine has less than 4 GB of memory; the desktop and browser may be slow."
    fi
}

# ---------------------------------------------------------------- main

main() {
    REMOTE=""; PUBLIC_URL=""; DOMAIN=""; IMAGE=""; REF="main"; COMPOSE_SRC=""
    ROTATE=0; SHOW_TOKEN=0; NO_START=0; DRY_RUN=0
    DIR="${AGENT_COMPUTER_DIR:-}"
    while [ $# -gt 0 ]; do
        case "$1" in
            --remote) REMOTE="${2:-}"; shift ;;
            --remote=*) REMOTE="${1#*=}" ;;
            --public-url) PUBLIC_URL="${2:-}"; shift ;;
            --public-url=*) PUBLIC_URL="${1#*=}" ;;
            --domain) DOMAIN="${2:-}"; shift ;;
            --domain=*) DOMAIN="${1#*=}" ;;
            --dir) DIR="${2:-}"; shift ;;
            --dir=*) DIR="${1#*=}" ;;
            --image) IMAGE="${2:-}"; shift ;;
            --image=*) IMAGE="${1#*=}" ;;
            --ref) REF="${2:-}"; shift ;;
            --ref=*) REF="${1#*=}" ;;
            --compose-file) COMPOSE_SRC="${2:-}"; shift ;;
            --compose-file=*) COMPOSE_SRC="${1#*=}" ;;
            --rotate-token) ROTATE=1 ;;
            --show-token) SHOW_TOKEN=1 ;;
            --no-start) NO_START=1 ;;
            --dry-run) DRY_RUN=1 ;;
            --token | --token=* | --authkey* | --tunnel-token*)
                die "pass secrets through the environment or the prompt, not as arguments (see --help)." ;;
            -h | --help) usage; exit 0 ;;
            *) usage >&2; die "unknown option: $1" ;;
        esac
        shift
    done
    if [ -z "$DIR" ]; then
        # Run from inside an existing installation (or a source checkout that
        # has been set up) and it is the one that gets updated.
        if [ -f ./compose.yaml ] && [ -f ./.env ] && grep -q '^BRIDGE_OWNER_TOKEN=.' ./.env; then
            DIR=$(pwd)
            say "Using the existing installation in the current directory ($DIR)."
        else
            DIR="$HOME/agent-computer"
        fi
    fi
    ENV_FILE="$DIR/.env"
    PUBLIC_URL=$(printf '%s' "$PUBLIC_URL" | sed 's#/*$##')

    say "Agent Computer installer"
    [ "$DRY_RUN" = 1 ] && say "(dry run: nothing will be changed)"
    check_platform
    if [ "$DRY_RUN" = 1 ] && ! command -v docker >/dev/null 2>&1; then
        warn "Docker is not installed; a real run would stop here with install instructions."
    else
        check_docker
    fi
    check_memory

    step "Preparing $DIR"
    if [ ! -d "$DIR" ]; then
        run mkdir -p "$DIR"
        run chmod 700 "$DIR"
    fi
    manifest=compose.yaml
    if [ -z "$COMPOSE_SRC" ] && [ -d "$DIR/.git" ] && [ -f "$DIR/compose.yaml" ]; then
        say "$DIR is a source checkout; using its own compose.yaml (update it with git pull)."
    else
        manifest=compose.yaml.new
        if [ -n "$COMPOSE_SRC" ]; then
            [ -f "$COMPOSE_SRC" ] || die "--compose-file $COMPOSE_SRC does not exist"
            run cp "$COMPOSE_SRC" "$DIR/compose.yaml.new"
        else
            if [ "$DRY_RUN" = 1 ]; then
                say "+ download $REPO_RAW/$REF/compose.yaml"
            else
                fetch "$REPO_RAW/$REF/compose.yaml" "$DIR/compose.yaml.new" ||
                    die "could not download compose.yaml from $REPO_RAW/$REF (check your network or proxy)."
            fi
        fi
    fi

    # ---- owner token: create once, keep forever unless asked to rotate.
    token=$(env_get BRIDGE_OWNER_TOKEN)
    if [ -z "$token" ] || [ "$ROTATE" = 1 ]; then
        [ -n "$token" ] && say "Rotating the owner token: every connected agent must be approved again."
        token=$(new_token)
        [ "${#token}" -ge "$MIN_TOKEN" ] || die "could not generate a random owner token."
        env_set BRIDGE_OWNER_TOKEN "$token"
        token_new=1
    else
        token_new=0
        say "Keeping your existing owner token."
    fi
    # A fixed project name only for new installs: an existing setup keeps
    # Compose's directory-based name, and with it its data volume.
    [ -f "$ENV_FILE" ] || env_set COMPOSE_PROJECT_NAME agent-computer
    if [ -n "$IMAGE" ]; then
        env_set BRIDGE_IMAGE "$IMAGE"
    elif [ -z "$(env_get BRIDGE_IMAGE)" ]; then
        env_set BRIDGE_IMAGE "$DEFAULT_IMAGE"
    fi

    # ---- remote access
    # An existing manual HTTPS setup sets BRIDGE_PUBLIC_URL and leaves
    # BRIDGE_REMOTE_MODE unset. Only overwrite that address when the user
    # explicitly picks a mode or URL.
    requested_remote=$REMOTE
    current=$(env_get BRIDGE_REMOTE_MODE)
    [ -n "$REMOTE" ] || REMOTE="${current:-local}"
    case "$REMOTE" in
        local | cloudflare-quick | cloudflare | tailscale | https | frp) ;;
        *) die "unknown --remote mode '$REMOTE' (local, cloudflare-quick, cloudflare, tailscale, https, frp)" ;;
    esac
    if [ "$REMOTE" != local ] && [ "${#token}" -lt "$MIN_TOKEN" ]; then
        die "your owner token is shorter than $MIN_TOKEN characters, too weak for remote access.
Run again with --rotate-token to replace it."
    fi
    profiles="$REMOTE"; url_from=""
    case "$REMOTE" in
        local)
            profiles=""
            existing_url=$(env_get BRIDGE_PUBLIC_URL)
            if [ -n "$PUBLIC_URL" ]; then
                url="$PUBLIC_URL"
            elif [ -z "$requested_remote" ] && [ -n "$existing_url" ] &&
                [ "$existing_url" != "http://localhost:8080" ] &&
                [ "$existing_url" != "http://127.0.0.1:8080" ]; then
                url="$existing_url"
            else
                url="http://localhost:8080"
            fi
            ;;
        cloudflare-quick)
            url="http://localhost:8080"
            url_from="http://tunnel-quick:2000/quicktunnel"
            ;;
        cloudflare)
            url="${PUBLIC_URL:-$(env_get BRIDGE_PUBLIC_URL)}"
            valid_https_origin "$url" || die "--remote cloudflare needs --public-url https://your.hostname
(the public hostname you routed to http://desktop:8080 in the Cloudflare dashboard)."
            cf="${CLOUDFLARE_TUNNEL_TOKEN:-$(env_get CLOUDFLARE_TUNNEL_TOKEN)}"
            [ -n "$cf" ] || cf=$(ask_secret "Cloudflare tunnel token (input hidden): ")
            [ -n "$cf" ] || die "set CLOUDFLARE_TUNNEL_TOKEN (Zero Trust > Networks > Tunnels > your tunnel > Docker command)."
            env_set CLOUDFLARE_TUNNEL_TOKEN "$cf"
            ;;
        tailscale)
            url="${PUBLIC_URL:-$(env_get BRIDGE_PUBLIC_URL)}"
            case "$url" in https://*.ts.net) ;; *) url="" ;; esac
            ts="${TS_AUTHKEY:-$(env_get TS_AUTHKEY)}"
            if [ -z "$ts" ] && [ -z "$url" ]; then
                ts=$(ask_secret "Tailscale auth key (input hidden): ")
                [ -n "$ts" ] || die "set TS_AUTHKEY (https://login.tailscale.com/admin/settings/keys).
Also enable HTTPS certificates and Funnel for your tailnet: https://tailscale.com/kb/1223/funnel"
            fi
            [ -n "$ts" ] && env_set TS_AUTHKEY "$ts"
            [ -n "$(env_get TS_HOSTNAME)" ] || env_set TS_HOSTNAME agent-computer
            [ -n "$url" ] || url="http://localhost:8080"
            ;;
        https)
            DOMAIN="${DOMAIN:-$(env_get BRIDGE_DOMAIN)}"
            printf '%s' "$DOMAIN" | grep -Eq '^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}$' ||
                die "--remote https needs --domain your.domain.example whose DNS points at this server
(ports 80 and 443 must be open). Without a domain or public IP, use cloudflare-quick or tailscale."
            env_set BRIDGE_DOMAIN "$DOMAIN"
            url="https://$DOMAIN"
            ;;
        frp)
            url="${PUBLIC_URL:-$(env_get BRIDGE_PUBLIC_URL)}"
            valid_https_origin "$url" || die "--remote frp needs --public-url https://your.domain (served by your VPS)."
            if [ ! -f "$DIR/frpc.toml" ]; then
                write_frpc_template
                die "wrote $DIR/frpc.toml. Fill in your VPS address and token (see docs/frp-china.zh-CN.md), then run this again."
            fi
            ;;
    esac
    install_dir="$DIR"
    [ -d "$DIR" ] && install_dir=$(cd "$DIR" && pwd)
    # Only record a path that .env carries verbatim (Compose treats " #" as a
    # comment and interprets quotes); otherwise the viewer asks the owner to
    # run the command from this folder instead.
    case "$install_dir" in *"#"* | *"'"* | *'"'* | *'$'* | *'`'*) install_dir="" ;; esac
    env_set BRIDGE_INSTALL_DIR "$install_dir"
    env_set COMPOSE_PROFILES "$profiles"
    env_set BRIDGE_REMOTE_MODE "$REMOTE"
    env_set BRIDGE_PUBLIC_URL "$url"
    env_set BRIDGE_PUBLIC_URL_FROM "$url_from"
    # Pull just the selected sidecar before touching the live configuration.
    # Compose interpolates the desktop token even for a pull; no secret is needed.
    if [ "$NO_START" = 0 ] && [ "$REMOTE" != local ]; then
        step "Preparing the $REMOTE connector"
        for pair in $CONNECTORS; do
            [ "${pair%%:*}" = "$REMOTE" ] || continue
            (export BRIDGE_OWNER_TOKEN=pull-only
             compose -f "$manifest" --profile "$REMOTE" pull --policy missing "${pair#*:}") ||
                die "Could not download the $REMOTE connector. Check Docker's network access and retry. Your settings have not changed."
        done
    fi
    if [ "$manifest" = compose.yaml.new ] && [ "$DRY_RUN" = 0 ]; then
        if [ -f "$DIR/compose.yaml" ] && ! cmp -s "$DIR/compose.yaml" "$DIR/compose.yaml.new"; then
            backup="$DIR/compose.yaml.bak-$(date +%Y%m%d%H%M%S)"
            cp "$DIR/compose.yaml" "$backup"
            say "Updated compose.yaml (previous copy: $backup)."
        fi
        mv "$DIR/compose.yaml.new" "$DIR/compose.yaml"
    fi
    env_write
    say "Settings saved to $ENV_FILE (readable only by you). Remote access: $REMOTE."

    if [ "$NO_START" = 1 ]; then
        say "Not starting (--no-start). Start later with: cd $DIR && docker compose up -d"
        return 0
    fi

    step "Downloading the desktop image"
    image=$(env_get BRIDGE_IMAGE)
    if [ "$DRY_RUN" = 1 ]; then
        say "+ docker compose pull --quiet desktop"
    elif compose pull --quiet desktop 2> "$DIR/.pull-errors.txt"; then
        rm -f "$DIR/.pull-errors.txt"
    elif [ -n "$image" ] && docker image inspect "$image" >/dev/null 2>&1; then
        rm -f "$DIR/.pull-errors.txt"
        warn "could not pull $image; using the copy already on this computer."
    else
        cat "$DIR/.pull-errors.txt" >&2
        rm -f "$DIR/.pull-errors.txt"
        die "could not pull the image. In mainland China, try:
  sh install.sh --image $CHINA_IMAGE
or build from source: git clone https://github.com/connbot/desktop-bridge && cd desktop-bridge &&
  docker compose -f compose.yaml -f compose.dev.yaml up -d --build"
    fi

    step "Starting Agent Computer"
    stop_other_tunnels
    compose up -d --remove-orphans
    wait_ready

    if [ "$REMOTE" = tailscale ] && [ "$url" = "http://localhost:8080" ]; then
        tailscale_url
    fi

    served=""
    if [ "$DRY_RUN" = 0 ]; then
        served=$(compose exec -T desktop cat /data/state/public-url 2>/dev/null | tr -d '\r\n' || true)
    fi
    [ -n "$served" ] || served="$url"
    if [ "$REMOTE" = cloudflare-quick ] && [ "$DRY_RUN" = 1 ]; then
        served="https://<assigned-at-start>.trycloudflare.com"
    fi

    if [ "$REMOTE" != local ] && [ "$DRY_RUN" = 0 ]; then
        step "Checking remote access ($served)"
        remote_ok=0
        for _ in 1 2 3 4 5 6; do
            if compose exec -T desktop python3 -m desktop_bridge.remote_check > "$DIR/.remote-check.txt" 2>&1; then
                remote_ok=1
                break
            fi
            sleep 10
        done
        cat "$DIR/.remote-check.txt"
        rm -f "$DIR/.remote-check.txt"
        [ "$remote_ok" = 1 ] || warn "remote access is not working yet. Fix the item marked FAIL, then rerun: cd $DIR && docker compose exec desktop python3 -m desktop_bridge.remote_check"
    fi

    step "Agent Computer is running"
    say "  Open in your browser:   $served"
    if [ "$REMOTE" = local ] && [ "${served#https://}" = "$served" ]; then
        say "  Agents on this computer: $served/mcp"
        say "  Hosted agents (ChatGPT, Claude, ...) need HTTPS: rerun with --remote cloudflare-quick to try it,"
        say "  or see https://github.com/connbot/desktop-bridge#remote-access for stable options."
    else
        say "  Agent connector URL:     $served/mcp"
        [ "$REMOTE" = cloudflare-quick ] &&
            say "  (temporary: this address changes when the tunnel restarts; use cloudflare or tailscale to keep one)"
    fi
    if [ "$SHOW_TOKEN" = 1 ]; then
        say "  Owner token:             $token"
    else
        say "  Owner token:             in $ENV_FILE (BRIDGE_OWNER_TOKEN); rerun with --show-token to print it"
    fi
    [ "$token_new" = 1 ] && say "  Sign in with the owner token yourself. Never paste it into an agent or a chat."
    say ""
    say "  Manage: cd $DIR && docker compose logs -f | stop | start"
    say "  Update or change remote access: run this installer again."
}

# Compose leaves containers of a deselected profile running; stop them so
# switching modes (for example back to local) really closes the old path.
stop_other_tunnels() {
    others=""
    for pair in $CONNECTORS; do
        [ "${pair%%:*}" = "$REMOTE" ] || others="$others ${pair#*:}"
    done
    # shellcheck disable=SC2086 # word splitting is intended
    compose rm --stop --force $others >/dev/null 2>&1 || true
}

wait_ready() {
    [ "$DRY_RUN" = 1 ] && return 0
    printf 'Waiting for the desktop to start'
    i=0
    while [ "$i" -lt 90 ]; do
        if compose exec -T desktop curl -fsS http://127.0.0.1:8080/healthz 2>/dev/null | grep -q '"ready":true'; then
            say " ready."
            return 0
        fi
        printf '.'
        sleep 2
        i=$((i + 1))
    done
    say ""
    die "the desktop did not become ready in 3 minutes. See: cd $DIR && docker compose logs --tail=100"
}

tailscale_url() {
    [ "$DRY_RUN" = 1 ] && return 0
    say "Waiting for Tailscale to sign in..."
    i=0
    name=""
    while [ "$i" -lt 30 ]; do
        name=$(compose exec -T tunnel-tailscale tailscale status --json --peers=false 2>/dev/null |
            sed -n 's/.*"DNSName":[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1 | sed 's/\.$//')
        [ -n "$name" ] && break
        sleep 2
        i=$((i + 1))
    done
    [ -n "$name" ] || die "Tailscale did not sign in. Check: cd $DIR && docker compose logs tunnel-tailscale
(an expired or reused auth key is the usual cause)."
    env_set BRIDGE_PUBLIC_URL "https://$name"
    env_write
    url="https://$name"
    compose up -d
    wait_ready
}

write_frpc_template() {
    if [ "$DRY_RUN" = 1 ]; then
        say "+ write $DIR/frpc.toml template"
        return 0
    fi
    old_umask=$(umask)
    umask 077
    cat > "$DIR/frpc.toml" <<'EOF'
# frp client for Agent Computer. See docs/frp-china.zh-CN.md.
serverAddr = "YOUR_VPS_IP"
serverPort = 7000
auth.method = "token"
auth.token = "SAME_LONG_RANDOM_TOKEN_AS_FRPS"
transport.tls.enable = true

[[proxies]]
name = "agent-computer"
type = "http"
localIP = "desktop"
localPort = 8080
customDomains = ["agent.example.com"]
EOF
    umask "$old_umask"
}

main "$@"
