<#
.SYNOPSIS
  Agent Computer installer for Windows (Docker Desktop, or Docker inside WSL2).

.DESCRIPTION
  irm https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.ps1 | iex

  With options:
  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.ps1))) -Remote cloudflare-quick

  Safe to run again: keeps your owner token and settings, refreshes compose.yaml,
  pulls the current image and restarts. Never prints the owner token unless you
  pass -ShowToken, and never takes secrets as parameters.

  Remote access modes (-Remote): local (default), cloudflare-quick, cloudflare,
  tailscale, https, frp. Secrets come from $env:CLOUDFLARE_TUNNEL_TOKEN and
  $env:TS_AUTHKEY or a hidden prompt.
#>
[CmdletBinding()]
param(
    [ValidateSet('', 'local', 'cloudflare-quick', 'cloudflare', 'tailscale', 'https', 'frp')]
    [string]$Remote = $env:AGENT_COMPUTER_REMOTE,
    [string]$PublicUrl = '',
    [string]$Domain = '',
    [string]$Dir = $env:AGENT_COMPUTER_DIR,
    [string]$Image = '',
    [string]$Ref = 'main',
    [string]$ComposeFile = '',
    [switch]$RotateToken,
    [switch]$ShowToken,
    [switch]$NoStart,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3

$RepoRaw = if ($env:AGENT_COMPUTER_RAW) { $env:AGENT_COMPUTER_RAW } else { 'https://raw.githubusercontent.com/connbot/desktop-bridge' }
$DefaultImage = 'ghcr.io/connbot/desktop-bridge:latest'
$ChinaImage = 'ghcr.m.daocloud.io/connbot/desktop-bridge:latest'
$MinToken = 24
$OnWindows = [System.Environment]::OSVersion.Platform -eq 'Win32NT'

function Say([string]$Text) { Write-Host $Text }
function Step([string]$Text) { Write-Host ''; Write-Host "==> $Text" -ForegroundColor Cyan }
function Warn([string]$Text) { Write-Warning $Text }
function Fail([string]$Text) { throw "Agent Computer installer: $Text" }

function Invoke-Native {
    # Run a native command; return $true on exit code 0.
    param([string]$File, [string[]]$Arguments, [switch]$Quiet)
    $ErrorActionPreference = 'Continue'  # Windows PowerShell 5.1 turns native stderr into errors
    if ($DryRun) { Say "+ $File $($Arguments -join ' ')"; return $true }
    if ($Quiet) { & $File @Arguments *> $null } else { & $File @Arguments | Out-Host }
    return ($LASTEXITCODE -eq 0)
}

function Invoke-Compose([string[]]$Arguments, [switch]$Quiet) {
    # Dry runs must not require the install directory to exist.
    if ($DryRun) { return (Invoke-Native -File 'docker' -Arguments (@('compose') + $Arguments) -Quiet:$Quiet) }
    Push-Location $script:InstallDir
    try { return (Invoke-Native -File 'docker' -Arguments (@('compose') + $Arguments) -Quiet:$Quiet) }
    finally { Pop-Location }
}

function Get-ComposeOutput([string[]]$Arguments) {
    if ($DryRun) { return '' }
    $ErrorActionPreference = 'Continue'
    Push-Location $script:InstallDir
    try {
        $out = & docker compose @Arguments 2>$null
        if ($LASTEXITCODE -ne 0) { return '' }
        return (($out | Out-String).Trim())
    } finally { Pop-Location }
}

# ---- .env handling: values live in memory only and are never printed.
function Read-EnvFile([string]$Path) {
    $values = [ordered]@{}
    $lines = @()
    if (Test-Path -LiteralPath $Path) {
        $lines = @(Get-Content -LiteralPath $Path -Encoding UTF8)
        foreach ($line in $lines) {
            if ($line -match '^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
                $values[$Matches[1]] = $Matches[2].Trim().Trim('"', "'")
            }
        }
    }
    return @{ Values = $values; Lines = $lines }
}

function Write-EnvFile([string]$Path, $Lines, [System.Collections.IDictionary]$Pending) {
    if ($DryRun) { Say "+ update ${Path}: $($Pending.Keys -join ' ') (values hidden)"; return }
    $out = New-Object System.Collections.Generic.List[string]
    if ($Lines.Count -eq 0) { $out.Add('# Agent Computer settings. Private: contains your owner token.') }
    foreach ($line in $Lines) {
        if ($line -match '^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=' -and $Pending.Contains($Matches[1])) { continue }
        $out.Add($line)
    }
    foreach ($key in $Pending.Keys) {
        $value = [string]$Pending[$key]
        if ($value -match "[`r`n]") { Fail "refusing a multi-line value for $key" }
        $out.Add("$key=$value")
    }
    $tmp = "$Path.tmp"
    [System.IO.File]::WriteAllText($tmp, (($out -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding $false))
    Protect-File $tmp
    Move-Item -LiteralPath $tmp -Destination $Path -Force
}

function Protect-File([string]$Path) {
    if ($OnWindows) {
        $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
        & icacls $Path /inheritance:r /grant:r "${user}:(R,W)" *> $null
    } else {
        & chmod 600 $Path
    }
}

function Get-NewOwnerToken {
    $bytes = New-Object byte[] 40
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ([Convert]::ToBase64String($bytes)).Replace('+', '-').Replace('/', '_').TrimEnd('=')
}

function Read-Secret([string]$Prompt) {
    try {
        $secure = Read-Host -Prompt $Prompt -AsSecureString
    } catch {
        return ''
    }
    if (-not $secure) { return '' }
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

function Test-HttpsOrigin([string]$Url) { return ($Url -match '^https://[A-Za-z0-9.-]+(:[0-9]+)?$') }

# ---- prerequisites
function Get-WslDockerDistro {
    $ErrorActionPreference = 'Continue'
    if (-not $OnWindows -or -not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { return $null }
    $distros = @(& wsl.exe --list --quiet 2>$null | ForEach-Object { ($_ -replace "`0", '').Trim() } | Where-Object { $_ })
    foreach ($distro in $distros) {
        if ($distro -match '^docker-desktop') { continue }
        & wsl.exe -d $distro -e sh -c 'command -v docker >/dev/null && docker compose version >/dev/null 2>&1' *> $null
        if ($LASTEXITCODE -eq 0) { return $distro }
    }
    return $null
}

function ConvertTo-ShellWord([string]$Value) { return "'" + ($Value -replace "'", "'\''") + "'" }

function ConvertTo-WslPath([string]$Distro, [string]$Path) {
    $full = [System.IO.Path]::GetFullPath($Path)
    $converted = (& wsl.exe -d $Distro -e wslpath -a -u $full 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $converted) { Fail "could not translate $Path into a WSL path." }
    return $converted
}

function Invoke-WslInstaller([string]$Distro) {
    # Forward every option; paths become WSL paths. Secrets cross via WSLENV
    # (environment), never on the command line.
    $ErrorActionPreference = 'Continue'
    $wslArgs = @('--ref', $Ref)
    if ($Remote) { $wslArgs += @('--remote', $Remote) }
    if ($PublicUrl) { $wslArgs += @('--public-url', $PublicUrl) }
    if ($Domain) { $wslArgs += @('--domain', $Domain) }
    if ($Image) { $wslArgs += @('--image', $Image) }
    if ($Dir) { $wslArgs += @('--dir', (ConvertTo-WslPath $Distro $Dir)) }
    if ($ComposeFile) { $wslArgs += @('--compose-file', (ConvertTo-WslPath $Distro $ComposeFile)) }
    if ($RotateToken) { $wslArgs += '--rotate-token' }
    if ($ShowToken) { $wslArgs += '--show-token' }
    if ($NoStart) { $wslArgs += '--no-start' }
    if ($DryRun) { $wslArgs += '--dry-run' }
    $shared = @('CLOUDFLARE_TUNNEL_TOKEN', 'TS_AUTHKEY') | Where-Object { Test-Path "env:$_" }
    if ($shared) {
        $env:WSLENV = (@($env:WSLENV) + ($shared | ForEach-Object { "$_/u" }) | Where-Object { $_ }) -join ':'
    }
    $words = ($wslArgs | ForEach-Object { ConvertTo-ShellWord $_ }) -join ' '
    $url = ConvertTo-ShellWord "$RepoRaw/$Ref/install.sh"
    & wsl.exe -d $Distro -e sh -c "curl -fsSL $url | sh -s -- $words"
    exit $LASTEXITCODE
}

function Assert-Docker {
    $ErrorActionPreference = 'Continue'
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        $distro = Get-WslDockerDistro
        if ($distro) {
            Say "Docker Desktop is not installed, but WSL distribution '$distro' has Docker."
            Say "Running the Linux installer there (the desktop will be at http://localhost:8080)."
            Invoke-WslInstaller $distro
        }
        if ($OnWindows) {
            Fail @"
Docker is not installed. Install Docker Desktop (it uses WSL 2):
  winget install -e --id Docker.DockerDesktop
or download it from https://docs.docker.com/desktop/setup/install/windows-install/
If WSL 2 is missing, run in an administrator PowerShell first: wsl --install
Start Docker Desktop, wait until it says it is running, then run this installer again.
"@
        }
        Fail 'Docker is not installed. See https://docs.docker.com/get-docker/ and run this installer again.'
    }
    & docker compose version *> $null
    if ($LASTEXITCODE -ne 0) { Fail 'Docker Compose v2 is missing. Update Docker Desktop, then run this installer again.' }
    $info = & docker info 2>&1
    if ($LASTEXITCODE -ne 0) {
        if (($info | Out-String) -match 'permission denied') {
            Fail 'You cannot use Docker yet. Add yourself to the docker-users (Windows) or docker (Linux) group, sign out and back in, then run this again.'
        }
        Fail 'Docker is installed but not running. Start Docker Desktop, wait until it is ready, then run this installer again.'
    }
    $server = & docker version --format '{{.Server.Version}}' 2>$null
    $composeVersion = & docker compose version --short 2>$null
    Say "Docker $server and Compose $composeVersion are ready."
}

function Wait-Ready {
    if ($DryRun) { return }
    Write-Host -NoNewline 'Waiting for the desktop to start'
    for ($i = 0; $i -lt 90; $i++) {
        $health = Get-ComposeOutput @('exec', '-T', 'desktop', 'curl', '-fsS', 'http://127.0.0.1:8080/healthz')
        if ($health -match '"ready":true') { Say ' ready.'; return }
        Write-Host -NoNewline '.'
        Start-Sleep -Seconds 2
    }
    Say ''
    Fail "the desktop did not become ready in 3 minutes. See: cd $script:InstallDir; docker compose logs --tail=100"
}

function Install-AgentComputer {
    if (-not $Dir) {
        # Run from inside an existing installation and it is the one that gets updated.
        $here = (Get-Location).Path
        $hereEnv = Join-Path $here '.env'
        if ((Test-Path -LiteralPath (Join-Path $here 'compose.yaml')) -and (Test-Path -LiteralPath $hereEnv) -and
            (Select-String -LiteralPath $hereEnv -Pattern '^BRIDGE_OWNER_TOKEN=.' -Quiet)) {
            $Dir = $here
            Say "Using the existing installation in the current directory ($Dir)."
        } else {
            $Dir = Join-Path $HOME 'agent-computer'
        }
    }
    $script:InstallDir = $Dir
    $envPath = Join-Path $Dir '.env'
    $PublicUrlClean = $PublicUrl.TrimEnd('/')

    Say 'Agent Computer installer'
    if ($DryRun) { Say '(dry run: nothing will be changed)' }
    if ($DryRun -and -not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Warn 'Docker is not installed; a real run would stop here with install instructions.'
    } else {
        Assert-Docker
    }

    Step "Preparing $Dir"
    if (-not $DryRun) { New-Item -ItemType Directory -Force -Path $Dir | Out-Null }
    $composePath = Join-Path $Dir 'compose.yaml'
    $newCompose = "$composePath.new"
    $isCheckout = (-not $ComposeFile) -and (Test-Path -LiteralPath (Join-Path $Dir '.git')) -and (Test-Path -LiteralPath $composePath)
    if ($isCheckout) {
        Say "$Dir is a source checkout; using its own compose.yaml (update it with git pull)."
    } elseif ($ComposeFile) {
        if (-not (Test-Path -LiteralPath $ComposeFile)) { Fail "-ComposeFile $ComposeFile does not exist" }
        if ($DryRun) { Say "+ copy $ComposeFile" } else { Copy-Item -LiteralPath $ComposeFile -Destination $newCompose -Force }
    } elseif ($DryRun) {
        Say "+ download $RepoRaw/$Ref/compose.yaml"
    } else {
        try { Invoke-WebRequest -UseBasicParsing -Uri "$RepoRaw/$Ref/compose.yaml" -OutFile $newCompose }
        catch { Fail "could not download compose.yaml from $RepoRaw/$Ref (check your network or proxy)." }
    }

    $state = Read-EnvFile $envPath
    $current = $state.Values
    $pending = [ordered]@{}
    $token = if ($current.Contains('BRIDGE_OWNER_TOKEN')) { $current['BRIDGE_OWNER_TOKEN'] } else { '' }
    $tokenNew = $false
    if (-not $token -or $RotateToken) {
        if ($token) { Say 'Rotating the owner token: every connected agent must be approved again.' }
        $token = Get-NewOwnerToken
        $pending['BRIDGE_OWNER_TOKEN'] = $token
        $tokenNew = $true
    } else {
        Say 'Keeping your existing owner token.'
    }
    # A fixed project name only for new installs: an existing setup keeps Compose's
    # directory-based name, and with it its data volume.
    if (-not (Test-Path -LiteralPath $envPath)) { $pending['COMPOSE_PROJECT_NAME'] = 'agent-computer' }
    if ($Image) { $pending['BRIDGE_IMAGE'] = $Image }
    elseif (-not $current.Contains('BRIDGE_IMAGE')) { $pending['BRIDGE_IMAGE'] = $DefaultImage }

    # An existing manual HTTPS setup sets BRIDGE_PUBLIC_URL and leaves
    # BRIDGE_REMOTE_MODE unset. Only overwrite that address when the user
    # explicitly picks a mode or URL.
    $modeRequested = [bool]$Remote
    $mode = if ($Remote) { $Remote } elseif ($current.Contains('BRIDGE_REMOTE_MODE') -and $current['BRIDGE_REMOTE_MODE']) { $current['BRIDGE_REMOTE_MODE'] } else { 'local' }
    if ($mode -ne 'local' -and $token.Length -lt $MinToken) {
        Fail "your owner token is shorter than $MinToken characters, too weak for remote access. Run again with -RotateToken."
    }
    $existingUrl = if ($current.Contains('BRIDGE_PUBLIC_URL')) { $current['BRIDGE_PUBLIC_URL'] } else { '' }
    $profiles = $mode; $urlFrom = ''
    switch ($mode) {
        'local' {
            $profiles = ''
            if ($PublicUrlClean) { $url = $PublicUrlClean }
            elseif (-not $modeRequested -and $existingUrl -and $existingUrl -notin @('http://localhost:8080', 'http://127.0.0.1:8080')) { $url = $existingUrl }
            else { $url = 'http://localhost:8080' }
        }
        'cloudflare-quick' { $url = 'http://localhost:8080'; $urlFrom = 'http://tunnel-quick:2000/quicktunnel' }
        'cloudflare' {
            $url = if ($PublicUrlClean) { $PublicUrlClean } else { $existingUrl }
            if (-not (Test-HttpsOrigin $url)) { Fail '-Remote cloudflare needs -PublicUrl https://your.hostname (the public hostname you routed to http://desktop:8080 in the Cloudflare dashboard).' }
            $cf = if ($env:CLOUDFLARE_TUNNEL_TOKEN) { $env:CLOUDFLARE_TUNNEL_TOKEN } elseif ($current.Contains('CLOUDFLARE_TUNNEL_TOKEN')) { $current['CLOUDFLARE_TUNNEL_TOKEN'] } else { '' }
            if (-not $cf) { $cf = Read-Secret 'Cloudflare tunnel token (input hidden)' }
            if (-not $cf) { Fail 'set $env:CLOUDFLARE_TUNNEL_TOKEN (Zero Trust > Networks > Tunnels > your tunnel).' }
            $pending['CLOUDFLARE_TUNNEL_TOKEN'] = $cf
        }
        'tailscale' {
            $url = if ($PublicUrlClean) { $PublicUrlClean } else { $existingUrl }
            if ($url -notmatch '^https://.+\.ts\.net$') { $url = '' }
            $ts = if ($env:TS_AUTHKEY) { $env:TS_AUTHKEY } elseif ($current.Contains('TS_AUTHKEY')) { $current['TS_AUTHKEY'] } else { '' }
            if (-not $ts -and -not $url) {
                $ts = Read-Secret 'Tailscale auth key (input hidden)'
                if (-not $ts) { Fail 'set $env:TS_AUTHKEY (https://login.tailscale.com/admin/settings/keys) and enable HTTPS and Funnel for your tailnet: https://tailscale.com/kb/1223/funnel' }
            }
            if ($ts) { $pending['TS_AUTHKEY'] = $ts }
            if (-not $current.Contains('TS_HOSTNAME')) { $pending['TS_HOSTNAME'] = 'agent-computer' }
            if (-not $url) { $url = 'http://localhost:8080' }
        }
        'https' {
            if (-not $Domain -and $current.Contains('BRIDGE_DOMAIN')) { $Domain = $current['BRIDGE_DOMAIN'] }
            if ($Domain -notmatch '^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}$') {
                Fail '-Remote https needs -Domain your.domain.example whose DNS points at this machine (ports 80 and 443 open). Without one, use cloudflare-quick or tailscale.'
            }
            $pending['BRIDGE_DOMAIN'] = $Domain
            $url = "https://$Domain"
        }
        'frp' {
            $url = if ($PublicUrlClean) { $PublicUrlClean } else { $existingUrl }
            if (-not (Test-HttpsOrigin $url)) { Fail '-Remote frp needs -PublicUrl https://your.domain (served by your VPS).' }
            if (-not (Test-Path -LiteralPath (Join-Path $Dir 'frpc.toml'))) {
                Fail "create $Dir\frpc.toml first (template and steps: docs/frp-china.zh-CN.md), then run this again."
            }
        }
    }
    $installDir = if (Test-Path -LiteralPath $Dir) { (Resolve-Path -LiteralPath $Dir).Path } else { $Dir }
    # Only record a path that .env carries verbatim (Compose treats " #" as a comment
    # and interprets quotes); otherwise the viewer asks to run from this folder.
    if ($installDir -match '[#''"`$]') { $installDir = '' }
    $pending['BRIDGE_INSTALL_DIR'] = $installDir
    $pending['COMPOSE_PROFILES'] = $profiles
    $pending['BRIDGE_REMOTE_MODE'] = $mode
    $pending['BRIDGE_PUBLIC_URL'] = $url
    $pending['BRIDGE_PUBLIC_URL_FROM'] = $urlFrom
    # Pull only the selected connector before replacing either live file.
    $others = @{ 'https' = 'https'; 'cloudflare' = 'tunnel-cloudflare'; 'cloudflare-quick' = 'tunnel-quick'; 'tailscale' = 'tunnel-tailscale'; 'frp' = 'tunnel-frp' }
    if (-not $NoStart -and $mode -ne 'local') {
        Step "Preparing the $mode connector"
        $manifest = if ($isCheckout) { 'compose.yaml' } else { 'compose.yaml.new' }
        # Pull needs interpolation, not the owner credential.
        $savedToken = $env:BRIDGE_OWNER_TOKEN
        try {
            $env:BRIDGE_OWNER_TOKEN = 'pull-only'
            if (-not (Invoke-Compose @('-f', $manifest, '--profile', $mode, 'pull', '--policy', 'missing', $others[$mode]))) {
                Fail "Could not download the $mode connector. Check Docker's network access and retry. Your settings have not changed."
            }
        } finally { $env:BRIDGE_OWNER_TOKEN = $savedToken }
    }
    if (-not $DryRun -and -not $isCheckout) {
        if ((Test-Path -LiteralPath $composePath) -and ((Get-FileHash $composePath).Hash -ne (Get-FileHash $newCompose).Hash)) {
            $backup = "$composePath.bak-$(Get-Date -Format yyyyMMddHHmmss)"
            Copy-Item -LiteralPath $composePath -Destination $backup
            Say "Updated compose.yaml (previous copy: $backup)."
        }
        Move-Item -LiteralPath $newCompose -Destination $composePath -Force
    }
    Write-EnvFile $envPath $state.Lines $pending
    Say "Settings saved to $envPath (readable only by you). Remote access: $mode."

    if ($NoStart) { Say "Not starting (-NoStart). Start later with: cd $Dir; docker compose up -d"; return }

    Step 'Downloading the desktop image'
    $image = if ($pending.Contains('BRIDGE_IMAGE')) { $pending['BRIDGE_IMAGE'] } else { $current['BRIDGE_IMAGE'] }
    if (-not (Invoke-Compose @('pull', '--quiet', 'desktop') -Quiet)) {
        $ErrorActionPreference = 'Continue'
        & docker image inspect $image *> $null
        $ErrorActionPreference = 'Stop'
        if ($LASTEXITCODE -eq 0) {
            Warn "could not pull $image; using the copy already on this computer."
        } else {
            Fail "could not pull the image. In mainland China, run again with -Image $ChinaImage, or build from source (see README)."
        }
    }

    Step 'Starting Agent Computer'
    $stop = @($others.Keys | Where-Object { $_ -ne $mode } | ForEach-Object { $others[$_] })
    Invoke-Compose (@('rm', '--stop', '--force') + $stop) -Quiet | Out-Null
    if (-not (Invoke-Compose @('up', '-d', '--remove-orphans'))) { Fail "docker compose up failed. See: cd $Dir; docker compose logs --tail=100" }
    Wait-Ready

    if ($mode -eq 'tailscale' -and $url -eq 'http://localhost:8080' -and -not $DryRun) {
        Say 'Waiting for Tailscale to sign in...'
        $name = ''
        for ($i = 0; $i -lt 30 -and -not $name; $i++) {
            $json = Get-ComposeOutput @('exec', '-T', 'tunnel-tailscale', 'tailscale', 'status', '--json', '--peers=false')
            if ($json) { try { $name = ([string](ConvertFrom-Json $json).Self.DNSName).TrimEnd('.') } catch { $name = '' } }
            if (-not $name) { Start-Sleep -Seconds 2 }
        }
        if (-not $name) { Fail "Tailscale did not sign in. Check: cd $Dir; docker compose logs tunnel-tailscale" }
        $url = "https://$name"
        Write-EnvFile $envPath (Read-EnvFile $envPath).Lines ([ordered]@{ BRIDGE_PUBLIC_URL = $url })
        Invoke-Compose @('up', '-d') | Out-Null
        Wait-Ready
    }

    $served = Get-ComposeOutput @('exec', '-T', 'desktop', 'cat', '/data/state/public-url')
    if (-not $served) { $served = $url }
    if ($mode -eq 'cloudflare-quick' -and $DryRun) { $served = 'https://<assigned-at-start>.trycloudflare.com' }

    if ($mode -ne 'local' -and -not $DryRun) {
        Step "Checking remote access ($served)"
        $ErrorActionPreference = 'Continue'
        $ok = $false
        for ($i = 0; $i -lt 6 -and -not $ok; $i++) {
            Push-Location $Dir
            try { $report = & docker compose exec -T desktop python3 -m desktop_bridge.remote_check 2>&1; $ok = ($LASTEXITCODE -eq 0) }
            finally { Pop-Location }
            if (-not $ok) { Start-Sleep -Seconds 10 }
        }
        $report | ForEach-Object { Say $_ }
        if (-not $ok) { Warn "remote access is not working yet. Fix the item marked FAIL, then rerun: cd $Dir; docker compose exec desktop python3 -m desktop_bridge.remote_check" }
    }

    Step 'Agent Computer is running'
    Say "  Open in your browser:   $served"
    if ($mode -eq 'local' -and $served -notlike 'https://*') {
        Say "  Agents on this computer: $served/mcp"
        Say '  Hosted agents (ChatGPT, Claude, ...) need HTTPS: run again with -Remote cloudflare-quick to try it,'
        Say '  or see https://github.com/connbot/desktop-bridge#remote-access for stable options.'
    } else {
        Say "  Agent connector URL:     $served/mcp"
        if ($mode -eq 'cloudflare-quick') { Say '  (temporary: this address changes when the tunnel restarts; use cloudflare or tailscale to keep one)' }
    }
    if ($ShowToken) { Say "  Owner token:             $token" }
    else { Say "  Owner token:             in $envPath (BRIDGE_OWNER_TOKEN); run again with -ShowToken to print it" }
    if ($tokenNew) { Say '  Sign in with the owner token yourself. Never paste it into an agent or a chat.' }
    Say ''
    Say "  Manage: cd $Dir; docker compose logs -f | stop | start"
    Say '  Update or change remote access: run this installer again.'
}

Install-AgentComputer
