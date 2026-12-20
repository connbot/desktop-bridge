const $ = (id) => document.getElementById(id);
let csrf = '', rfb = null, connecting = false, statusTimer = null, connectionTimer = null, busy = false, connectionGeneration = 0, authGeneration = 0, statusGeneration = 0, remoteCheckController = null;
let filesGeneration = 0, failedAttempts = 0, startingSince = 0, lastStatus = null, statusErrorShown = false, lastFilesAt = 0, filesSignature = '';
const STARTING_HINT_MS = 180000, FILES_REFRESH_MS = 5000, FILES_IDLE_MS = 30000;

// Optional browser storage. The viewer works without it (private windows, test harnesses).
const storage = (() => { try { return typeof localStorage === 'undefined' ? null : localStorage; } catch { return null; } })();
const sessionStore = (() => { try { return typeof sessionStorage === 'undefined' ? null : sessionStorage; } catch { return null; } })();
// In-memory copy so choices still work for this page when storage is blocked or unavailable.
const memoryChoices = new Map();
function remember(store, key, value) {
  memoryChoices.set(key, Boolean(value));
  try { if (!store) return; if (value) store.setItem(key, '1'); else store.removeItem(key); } catch { /* storage blocked */ }
}
function recalled(store, key) {
  if (memoryChoices.has(key)) return memoryChoices.get(key);
  try { return Boolean(store && store.getItem(key)); } catch { return false; }
}
function setText(element, text) { if (element.textContent !== text) element.textContent = text; }

const LOOPBACK = new Set(['localhost', '127.0.0.1', '[::1]']);
function sameComputer(a, b) {
  if (a === b) return true;
  try {
    const x = new URL(a), y = new URL(b);
    return x.protocol === y.protocol && x.port === y.port && LOOPBACK.has(x.hostname) && LOOPBACK.has(y.hostname);
  } catch { return false; }
}
function configuredOrigin(mcpUrl) { try { return new URL(mcpUrl).origin; } catch { return ''; } }
// True only for an https address that can plausibly be reached from the internet. Literal private,
// link-local and loopback addresses fail; a name that resolves privately can't be told from here.
function isPrivateHost(host) {
  const name = host.replace(/^\[|\]$|\.$/g, '').toLowerCase();
  if (name === '::1' || name === 'localhost' || /\.(?:localhost|local|internal|lan)$/.test(name)) return true;
  const v4 = name.match(/^(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (v4) {
    const [a, b, c] = [Number(v4[1]), Number(v4[2]), Number(v4[3])];
    // IANA special-purpose (non-global) IPv4 ranges, plus multicast and reserved space.
    return a === 0 || a === 10 || a === 127 || a >= 224 ||
      (a === 100 && b >= 64 && b <= 127) || (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168) || (a === 192 && b === 0 && (c === 0 || c === 2)) || (a === 192 && b === 88 && c === 99) ||
      (a === 198 && (b === 18 || b === 19)) || (a === 198 && b === 51 && c === 100) || (a === 203 && b === 0 && c === 113);
  }
  if (name.includes(':')) {
    // Unspecified, loopback, ULA, link-local, multicast, IPv4-mapped, discard, documentation and benchmarking.
    return name === '::' || /^f[cd]/.test(name) || /^fe[89ab]/.test(name) || /^ff/.test(name) || name.startsWith('::ffff:') ||
      name.startsWith('100::') || name.startsWith('2001:db8') || name.startsWith('2001:2:') || name.startsWith('64:ff9b:1:');
  }
  return !name.includes('.');
}
function isPublicHttps(mcpUrl) {
  try { const url = new URL(mcpUrl); return url.protocol === 'https:' && !isPrivateHost(url.hostname); } catch { return false; }
}

const friendlyByCode = {
  rate_limited: 'Too many attempts in a short time. Wait a minute, then try again.',
  context_unavailable: 'Saved context is temporarily unavailable. The desktop still works.',
  context_too_large: 'That is larger than the 128 KiB context limit. Remove some text and try again.',
  payload_too_large: 'That request is too large to send.',
};
function friendlyError(path, status, data) {
  const code = String(data.error || '').toLowerCase(), message = data.message || '';
  if (path === '/api/login' && code === 'unauthorized') return 'That token didn’t match. Copy BRIDGE_OWNER_TOKEN from your .env file (or the saved owner password) and try again.';
  if (message === 'Origin mismatch') return 'This page’s address doesn’t match the computer’s configured address (BRIDGE_PUBLIC_URL). Open the computer at its configured address and sign in again.';
  if (friendlyByCode[code]) return friendlyByCode[code];
  if (code === 'unauthorized') return 'Your session ended. Sign in again to continue.';
  if (message) return message;
  if (status === 413) return friendlyByCode.payload_too_large;
  if (status === 429) return friendlyByCode.rate_limited;
  if (status === 502 || status === 503 || status === 504) return 'Agent Computer is starting or briefly unavailable. Try again in a moment.';
  if (status === 404) return 'That item no longer exists. Refresh and try again.';
  return status ? `Something went wrong (HTTP ${status}). Try again.` : 'Something went wrong. Try again.';
}
async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {...options, headers: {'Content-Type':'application/json', 'X-CSRF-Token':csrf, ...options.headers}});
  } catch (e) {
    if (e && e.name === 'AbortError') throw e;
    throw new Error('Can’t reach Agent Computer. Check that it is still running and that this device is online, then try again.');
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(friendlyError(path, response.status, data));
  return data;
}
function error(e) { $('error').textContent = e.message; }

// Desktop stream and its overlay states ------------------------------------------------
const overlayCopy = {
  reconnecting: ['Reconnecting to your computer…', 'The desktop stream dropped. We’ll retry automatically.'],
  starting: ['Your computer is starting', 'The desktop, Chromium and Coding Tools are still starting. The first start can take a few minutes.'],
  unreachable: ['Can’t open the desktop stream', 'You are signed in, but the desktop stream isn’t answering. We’ll keep retrying.'],
  origin: ['Open this computer at its configured address', ''],
};
function showOverlay(kind, {detail, steps = [], link = null} = {}) {
  const overlay = $('connection-overlay');
  overlay.dataset.kind = kind;
  setText($('overlay-title'), overlayCopy[kind][0]);
  setText($('overlay-detail'), detail || overlayCopy[kind][1]);
  const list = $('overlay-steps');
  list.replaceChildren(...steps.map(step => {
    const item = document.createElement('li');
    if (Array.isArray(step)) { const code = document.createElement('code'); code.textContent = step[1]; item.append(document.createTextNode(step[0] + ' '), code); }
    else item.textContent = step;
    return item;
  }));
  list.hidden = steps.length === 0;
  const anchor = $('overlay-link');
  anchor.hidden = !link;
  if (link) { anchor.href = link.href; anchor.textContent = link.text; }
  overlay.hidden = false;
}
function hideOverlay() { $('connection-overlay').hidden = true; }
function setConnection(label, state) { const element = $('connection-label'); setText(element, label); element.dataset.state = state; }
function connectionFailed() {
  failedAttempts++;
  setConnection('Reconnecting…', 'reconnecting');
  if (failedAttempts >= 2) {
    showOverlay('unreachable', {steps: [
      ['On the host, check that the container is healthy:', 'docker compose ps'],
      ['Then read recent logs:', 'docker compose logs --tail=100 desktop'],
      'If you changed the address or port, reload this page.',
    ]});
  } else showOverlay('reconnecting');
  renderSetup();
}
function disconnectScreen() {
  connectionGeneration++; connecting = false;
  clearTimeout(connectionTimer); connectionTimer = null;
  const connection = rfb; rfb = null; connection?.disconnect();
  $('screen').replaceChildren(); $('screen').dataset.connected = 'false';
}
function loginView() {
  authGeneration++; csrf = ''; busy = false; failedAttempts = 0; startingSince = 0; lastStatus = null; lastFilesAt = 0; filesSignature = '';
  remoteCheckController?.abort(); remoteCheckController = null;
  setText($('remote-check-summary'), ''); $('remote-results').hidden = true; $('remote-results').replaceChildren();
  $('remote-check').disabled = false; $('remote-check').removeAttribute('aria-busy');
  clearTimeout(statusTimer); disconnectScreen();
  for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
  for (const button of document.querySelectorAll('[data-mode]')) button.disabled = false;
  personalGeneration++; personalLoading = false; personalData = null; personalEditors = {};
  for (const form of document.querySelectorAll('#profile-form, #personal-task-form, #import-form')) form.reset();
  setText($('import-preview'), '');
  $('personal-workspace').dataset.ready = 'false';
  $('memory-guide').hidden = true;
  $('profile-details').replaceChildren(); $('personal-task-list').replaceChildren();
  $('profile-summary').textContent = ''; $('task-count').textContent = '0'; $('context-provider').textContent = '';
  $('personal-feedback').hidden = true; $('mcp-url').value = '';
  $('file-search').value = ''; $('file-count').textContent = '0'; $('files').replaceChildren();
  $('file-search').hidden = true; $('files-updated').textContent = '';
  $('files-note').hidden = true; $('events').replaceChildren(); listedFiles = []; importedContext = null;
  $('remote-domain').value = ''; $('prompt-text').value = ''; remoteChoiceTouched = hostedClient = downloadOnly = false;
  remoteChoice = 'cloudflare-quick'; platformOverride = null;
  for (const element of document.querySelectorAll('.feedback')) element.textContent = '';
  $('error').textContent = ''; $('refresh-files').disabled = false;
  $('workspace').hidden = true; $('login').hidden = false;
}
async function connectScreen() {
  if (rfb || connecting || $('workspace').hidden) return;
  const generation = ++connectionGeneration;
  connecting = true;
  setConnection('Connecting…', 'connecting');
  connectionTimer = setTimeout(() => {
    if (generation !== connectionGeneration || !connecting) return;
    disconnectScreen();
    connectionFailed();
  }, 15000);
  try {
    const {default:RFB} = await import('/novnc/core/rfb.js');
    if (generation !== connectionGeneration || $('workspace').hidden) return;
    $('screen').dataset.connected = 'false'; $('screen').replaceChildren();
    const connection = new RFB($('screen'), `${location.protocol==='https:'?'wss':'ws'}://${location.host}/desktop/shared`);
    rfb = connection;
    connection.scaleViewport = true; connection.resizeSession = false; connection.viewOnly = false;
    connection.addEventListener('connect', () => {
      if (generation !== connectionGeneration || rfb !== connection) return;
      clearTimeout(connectionTimer); connectionTimer = null;
      connecting = false; failedAttempts = 0; $('screen').dataset.connected = 'true';
      setConnection('Connected', 'connected'); hideOverlay(); renderSetup();
    });
    connection.addEventListener('disconnect', () => {
      if (generation !== connectionGeneration || rfb !== connection) return;
      clearTimeout(connectionTimer); connectionTimer = null;
      rfb = null; connecting = false; $('screen').dataset.connected = 'false';
      connectionFailed();
    });
  } catch {
    if (generation !== connectionGeneration || $('workspace').hidden) return;
    clearTimeout(connectionTimer); connectionTimer = null;
    connecting = false; connectionFailed();
  }
}
// Decide whether to open the stream, and explain why not when we can't.
function updateScreen(s) {
  const expected = configuredOrigin(s.mcp_url);
  if (expected && location.origin && !sameComputer(location.origin, expected)) {
    disconnectScreen();
    setConnection('Wrong address', 'blocked');
    showOverlay('origin', {
      detail: `This computer is configured for ${expected}, but this page is open at ${location.origin}. The desktop stream only accepts the configured address.`,
      steps: ['Open the configured address and sign in there.', ['Or change BRIDGE_PUBLIC_URL in', '.env'], 'then restart with docker compose up -d.'],
      link: {href: expected + '/', text: `Open ${expected}`},
    });
    return;
  }
  if (s.ready === false && $('screen').dataset.connected !== 'true') {
    if (!startingSince) startingSince = Date.now();
    setConnection('Starting…', 'starting');
    const slow = Date.now() - startingSince > STARTING_HINT_MS;
    showOverlay('starting', {steps: slow ? [
      'Still starting after three minutes? On the host, read the logs:', ['', 'docker compose logs --tail=100 desktop'],
      'Low memory is the most common cause; the container needs about 3 GB.',
    ] : []});
    return;
  }
  startingSince = 0;
  connectScreen();
}

// Activity -------------------------------------------------------------------------------
function emptyItem(title, hint) {
  const li = document.createElement('li'), span = document.createElement('span');
  li.className = 'empty-state'; li.textContent = title; span.textContent = hint; li.append(span); return li;
}
function showEvents(events) {
  if (!events.length) { $('events').replaceChildren(emptyItem('No recent activity', 'Actions appear here as they happen.')); return; }
  $('events').replaceChildren(...events.slice(-8).reverse().map(e => {
    const li=document.createElement('li'), t=document.createElement('time'), kind=document.createElement('span'), detail=document.createElement('span');
    t.textContent=new Date(e.time*1000).toLocaleTimeString(); kind.className='event-kind'; kind.textContent=e.kind; detail.className='event-detail'; detail.textContent=e.detail;
    li.append(t,kind,detail); return li;
  }));
}
function controlNote(state) {
  if (state.state === 'PRIVATE') return state.in_flight
    ? 'Private: new AI observations and actions are blocked. Actions already sent may still finish.'
    : 'Private: AI observations and actions are blocked until you resume. You can still use the desktop.';
  if (['HUMAN', 'PAUSED', 'STOPPED'].includes(state.state)) return state.in_flight
    ? 'New AI actions are paused. Actions already sent cannot be undone.'
    : 'AI actions are paused. You can still use the desktop. Resume AI when you are ready.';
  if (!state.oauth_connected) return 'No agent is approved. To share, open Agent connection.';
  if (state.human_input_pending) return 'Your input is queued. No hand-back needed.';
  if (state.in_flight) return 'You can still click or type. Your input takes priority after the current step.';
  return 'Click or type to take control. Watching does not pause your AI.';
}

// Setup guide ------------------------------------------------------------------------------
// A local endpoint is enough for a client on the host. An HTTPS URL alone
// does not prove connectivity; only the server knows about OAuth grants.
let hostedClient = false;
function renderSetup() {
  const s = lastStatus;
  if (!s) return;
  const approved = Boolean(s.oauth_connected), https = isPublicHttps(s.mcp_url);
  const host = configuredOrigin(s.mcp_url).replace(/^https?:\/\//, '');
  const needsHttps = hostedClient && !https;
  $('client-choice').hidden = https;
  $('client-local').setAttribute('aria-pressed', String(!hostedClient));
  $('client-hosted').setAttribute('aria-pressed', String(hostedClient));
  setText($('address-detail'), https
    ? s.remote?.temporary ? 'This temporary address changes when the tunnel restarts. Update your agent each time.' : 'HTTPS is configured. Check it from the host before connecting a new agent.'
    : needsHttps ? 'Hosted agents like ChatGPT need a public HTTPS address. The current address is local.'
    : 'For an agent running on the host, use the address below. No tunnel needed.');
  $('remote-open').hidden = !needsHttps && !https;
  setText($('remote-action'), https ? 'Change connector' : 'Set up HTTPS');
  $('remote-test').hidden = !https;
  $('endpoint-panel').hidden = needsHttps;
  $('add-client').hidden = approved;
  $('first-task').hidden = !approved;
  setText($('approval-detail'), approved
    ? 'You’ve approved a client. Sign out to revoke all access.'
    : 'Check the return address before approving access. Never give your agent the owner token.');
  setText($('setup-summary'), approved ? 'Approved' : https ? 'HTTPS' : 'Local');
  $('connection-settings').dataset.complete = String(approved);
  $('setup-banner').hidden = approved || $('connection-settings').open || recalled(sessionStore, 'agent-computer-setup-later');
  setText($('setup-banner-detail'), https
    ? 'Add the endpoint to your agent, then approve its request here.'
    : 'Copy the local address or set up HTTPS for a hosted agent.');
  setText($('config-agent'), approved ? 'Approved' : 'Not approved');
  $('config-agent').dataset.on = String(approved);
  setText($('config-address'), host || '—');
  $('config-address').title = host;
  renderRemotePicker(s.remote);
}
$('connection-settings').addEventListener('toggle', renderSetup);
$('client-local').addEventListener('click', () => { hostedClient = false; renderSetup(); });
$('client-hosted').addEventListener('click', () => { hostedClient = true; renderSetup(); });

const policyNotes = {
  safe: 'Some commands need permission. Coding Tools limits file access to the workspace.',
  trusted: 'This host allows more commands than safe mode. Only approve clients you trust.',
  dangerous: 'Filesystem limits are off. Approved tools may access files outside the workspace.',
};
function renderConfig(s) {
  const config = s.config || {}, policy = config.command_policy || 'safe';
  setText($('config-policy'), policy);
  setText($('policy-note'), policyNotes[policy] || 'Command permissions are set on the host.');
  $('policy-note').dataset.policy = policy;
  const memory = s.context_store?.provider;
  setText($('config-memory'), memory === 'postgres' ? 'Postgres' : memory === 'local' ? 'Local file' : 'Off');
  const servers = config.optional_mcp_servers || 0;
  setText($('config-mcp'), servers ? `${servers} server${servers === 1 ? '' : 's'}` : 'Off');
}

async function refresh() {
  const generation = authGeneration, request = ++statusGeneration;
  clearTimeout(statusTimer);
  try {
    const s = await api('/api/status');
    if (generation !== authGeneration || request !== statusGeneration) return;
    csrf = s.csrf;
    const pending = new URLSearchParams(location.search).get('authorize');
    if (pending) { const u = new URL(pending,location.origin); if(u.origin===location.origin && u.pathname==='/authorize'){location.replace(u);return;} }
    $('login').hidden = true; $('workspace').hidden = false;
    lastStatus = s;
    if (statusErrorShown) { $('error').textContent = ''; statusErrorShown = false; }
    const paused = ['HUMAN', 'PRIVATE', 'PAUSED', 'STOPPED'].includes(s.state);
    // Owner input and preference reads also set in_flight. It doesn't identify the actor.
    const sharedBusy = !paused && Boolean(s.oauth_connected && s.in_flight);
    setText($('status'), s.state === 'PRIVATE' ? 'Private' : paused ? 'AI paused'
      : !s.oauth_connected ? 'Just you' : sharedBusy ? 'Busy' : 'Shared');
    $('status').parentElement.dataset.state = s.state;
    $('status').parentElement.dataset.busy = String(sharedBusy);
    setText($('view-label'), s.state === 'PRIVATE' ? 'Private · AI cannot observe' : 'Click or type to use your computer');
    for (const button of document.querySelectorAll('[data-mode]')) {
      button.hidden = button.dataset.mode === 'agent' ? !paused : button.dataset.mode === 'paused' ? paused : s.state === 'PRIVATE';
      button.setAttribute('aria-pressed', String(button.dataset.mode.toUpperCase() === s.state));
    }
    if ($('mcp-url').value !== s.mcp_url) {
      $('mcp-url').value = s.mcp_url;
      setText($('copy-feedback'), '');
      setText($('remote-check-summary'), '');
      $('remote-results').hidden = true;
      remoteCheckController?.abort();
    }
    showEvents(s.events);
    setText($('control-note'), controlNote(s));
    updateScreen(s);
    renderSetup(); renderConfig(s);
    storageName = s.context_store?.provider === 'postgres' ? 'Postgres · Neon-compatible' : s.context_store?.provider === 'local' ? 'Local file' : 'Optional memory';
    if ($('personal-settings').open) loadPersonal();
    // The file count shows in the sidebar even while the list is closed, so refresh it slowly then.
    if (Date.now() - lastFilesAt > ($('workspace-details').open ? FILES_REFRESH_MS : FILES_IDLE_MS)) files({auto: true});
  } catch(e) {
    if (generation !== authGeneration || request !== statusGeneration) return;
    if (/Sign in|Login/.test(e.message)) loginView(); else { error(e); statusErrorShown = true; }
  } finally {
    if (generation === authGeneration && request === statusGeneration && !$('workspace').hidden) statusTimer = setTimeout(refresh,2500);
  }
}

// Sign in ----------------------------------------------------------------------------------
setText($('login-origin'), location.host);
if (new URLSearchParams(location.search).get('authorize')) $('login-context').hidden = false;
$('token-visibility').addEventListener('click', () => {
  const button = $('token-visibility'), show = $('token').type === 'password';
  $('token').type = show ? 'text' : 'password';
  button.setAttribute('aria-pressed', String(show)); button.setAttribute('aria-label', show ? 'Hide token' : 'Show token');
});
$('login-form').addEventListener('submit', async e => {
  e.preventDefault(); const submit = e.submitter; if (submit.disabled) return;
  const token = $('token').value;  // sent exactly as typed: owner tokens may contain spaces
  const generation = ++authGeneration;
  clearTimeout(statusTimer); submit.disabled = true; submit.setAttribute?.('aria-busy', 'true'); $('login-error').textContent = '';
  try {
    const s = await api('/api/login', {method:'POST', body:JSON.stringify({token})});
    if (generation !== authGeneration) return;
    csrf = s.csrf; $('token').value = ''; $('token').type = 'password';
    $('token-visibility').setAttribute('aria-pressed', 'false');
    $('token-visibility').setAttribute('aria-label', 'Show token');
    const next = new URLSearchParams(location.search).get('authorize');
    if (next) { const u = new URL(next,location.origin); if(u.origin===location.origin && u.pathname==='/authorize'){location.assign(u);return;} }
    await refresh();
    if (generation === authGeneration && !$('workspace').hidden) $('desktop-heading').focus?.();
  } catch(e) { if (generation === authGeneration) $('login-error').textContent = e.message; }
  finally { submit.disabled = false; submit.removeAttribute?.('aria-busy'); }
});
for (const button of document.querySelectorAll('[data-mode]')) button.addEventListener('click', async () => {
  if (busy || $('workspace').hidden) return;
  const generation = authGeneration;
  busy = true; statusGeneration++; clearTimeout(statusTimer);
  for (const control of document.querySelectorAll('[data-mode]')) control.disabled = true;
  $('error').textContent = '';
  try {
    await api(`/api/control/${button.dataset.mode}`, {method:'POST'});
    if (generation === authGeneration) await refresh();
  } catch(e) {
    if (generation === authGeneration) { error(e); statusTimer = setTimeout(refresh,2500); }
  } finally {
    if (generation === authGeneration) { busy = false; for (const control of document.querySelectorAll('[data-mode]')) control.disabled = false; }
  }
});

// Sign out & revoke: always confirmed, because it ends every viewer session and OAuth grant.
$('logout').addEventListener('click', () => { $('revoke-error').textContent = ''; $('revoke-dialog').showModal(); });
async function revokeAll() {
  const generation = ++authGeneration;
  clearTimeout(statusTimer); disconnectScreen();
  try { await api('/api/logout', {method:'POST'}); if (generation === authGeneration) loginView(); }
  catch(e) {
    if (generation === authGeneration) {
      busy = false; for (const button of document.querySelectorAll('[data-mode]')) button.disabled = false;
      $('revoke-error').textContent = e.message; error(e); statusTimer = setTimeout(refresh,2500);
    }
  }
}
$('revoke-form').addEventListener('submit', async event => {
  event.preventDefault(); const submit = event.submitter; if (submit?.disabled) return;
  if (submit) submit.disabled = true;
  try { await revokeAll(); } finally { if (submit) submit.disabled = false; }
});

// Remote access picker --------------------------------------------------------------------
const INSTALL_RAW = 'https://raw.githubusercontent.com/connbot/desktop-bridge/main';
const REMOTE_OPTIONS = {
  'cloudflare-quick': {service: 'tunnel-quick', note: 'No account needed. The address changes on restart. Use this to try a hosted agent.'},
  tailscale: {service: 'tunnel-tailscale', note: 'Enable HTTPS and Funnel in Tailscale. Enter your auth key at the installer prompt, not in this page.'},
  cloudflare: {service: 'tunnel-cloudflare', domain: true, note: 'In Cloudflare, route your hostname to http://desktop:8080. Enter your tunnel token at the installer prompt.'},
  https: {service: 'https', domain: true, note: 'Point your domain at this server and open ports 80 and 443. Caddy requests the certificate.'},
  frp: {service: 'tunnel-frp', domain: true, note: 'Set up frps and HTTPS on your relay server first. The installer asks you to complete frpc.toml on the host.'},
};
let currentWindows, remoteChoice = 'cloudflare-quick', remoteChoiceTouched = false, downloadOnly = false, platformOverride = null;
const browserWindows = /^win/i.test(globalThis.navigator?.userAgentData?.platform || globalThis.navigator?.platform || '');

// Only a bare DNS name can enter a command. Accept a pasted HTTPS origin,
// but never carry credentials, paths, query strings or shell syntax across.
function publicHostname(text) {
  const name = text.trim().toLowerCase().replace(/^https:\/\//, '').replace(/\/$/, '');
  if (name.length > 253 || isPrivateHost(name) || !/\.[a-z]{2,}$/.test(name)) return '';
  return name.split('.').every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)) ? name : '';
}
function remoteCommand(mode, windows, dir, domain, download) {
  const option = REMOTE_OPTIONS[mode];
  if (download) {
    const file = dir ? " -f '" + dir + (windows ? "\\" : "/") + "compose.yaml'" : '';
    return 'docker compose' + file + ' --profile ' + mode + ' pull ' + option.service;
  }
  if (option.domain && !domain) return '';
  let command = windows
    ? '& ([scriptblock]::Create((irm ' + INSTALL_RAW + '/install.ps1))) -Remote ' + mode
    : 'curl -fsSL ' + INSTALL_RAW + '/install.sh | sh -s -- --remote ' + mode;
  if (mode === 'https') command += (windows ? ' -Domain ' : ' --domain ') + domain;
  else if (option.domain) command += (windows ? ' -PublicUrl ' : ' --public-url ') + 'https://' + domain;
  if (dir) command += (windows ? " -Dir '" : " --dir '") + dir + "'";
  return command;
}
function renderRemotePicker(remote) {
  if (!remoteChoiceTouched && Object.hasOwn(REMOTE_OPTIONS, remote?.mode)) remoteChoice = remote.mode;
  for (const button of document.querySelectorAll('[data-remote]')) {
    const chosen = button.dataset.remote === remoteChoice;
    button.setAttribute('aria-checked', String(chosen)); button.tabIndex = chosen ? 0 : -1;
  }
  const path = remote?.install_dir || '';
  const windowsDir = /^(?:[A-Za-z]:\\|\\\\)/.test(path), unixDir = path.startsWith('/');
  const windows = platformOverride ?? (windowsDir || (!unixDir && browserWindows));
  currentWindows = windows;
  const dir = (windows ? windowsDir : unixDir) && !/['"`$\r\n]/.test(path) ? path : '';
  const option = REMOTE_OPTIONS[remoteChoice];
  const field = $('remote-domain'), domain = publicHostname(field.value);
  const needsDomain = !downloadOnly && option.domain;
  $('domain-field').hidden = !needsDomain;
  field.setAttribute('aria-invalid', String(Boolean(needsDomain && field.value && !domain)));
  setText($('domain-hint'), needsDomain && field.value && !domain
    ? 'Use a public hostname without a port or path. Local names like office.lan won’t work for hosted agents.' : '');
  const command = remoteCommand(remoteChoice, windows, dir, domain, downloadOnly);
  if (command !== $('remote-command').textContent) setText($('remote-copy-feedback'), '');
  setText($('remote-command'), command);
  $('remote-command').hidden = !command;
  $('copy-remote').disabled = !command;
  $('remote-install').setAttribute('aria-pressed', String(!downloadOnly));
  $('remote-download').setAttribute('aria-pressed', String(downloadOnly));
  $('remote-warning').hidden = downloadOnly;
  setText($('remote-platform'), windows ? 'Windows PowerShell' : 'macOS / Linux');
  setText($('remote-platform-toggle'), windows ? 'Show macOS / Linux' : 'Show Windows');
  setText($('remote-note'), downloadOnly
    ? 'Cache only this connector’s image. No service will start, and the address and settings won’t change.'
    : option.note);
  setText($('remote-location'), dir ? 'Run on the host, not inside the desktop.' : 'Run on the host from the folder containing compose.yaml and .env.');
  $('remote-guide').href = remoteChoice === 'frp'
    ? 'https://github.com/connbot/desktop-bridge/blob/main/docs/frp-china.zh-CN.md'
    : 'https://github.com/connbot/desktop-bridge#remote-access';
}
function chooseRemote(mode) {
  remoteChoice = mode; remoteChoiceTouched = true;
  renderRemotePicker(lastStatus?.remote);
}
$('remote-open').addEventListener('click', () => {
  $('remote-dialog').showModal();
  document.querySelector('[data-remote][aria-checked="true"]').focus();
});
$('remote-domain').addEventListener('input', () => renderRemotePicker(lastStatus?.remote));
$('remote-install').addEventListener('click', () => { downloadOnly = false; renderRemotePicker(lastStatus?.remote); });
$('remote-download').addEventListener('click', () => { downloadOnly = true; renderRemotePicker(lastStatus?.remote); });
const remoteButtons = [...document.querySelectorAll('[data-remote]')];
for (const button of remoteButtons) {
  button.addEventListener('click', () => chooseRemote(button.dataset.remote));
  button.addEventListener('keydown', event => {
    const step = {ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1}[event.key];
    if (!step) return;
    event.preventDefault();
    const next = remoteButtons[(remoteButtons.indexOf(button) + step + remoteButtons.length) % remoteButtons.length];
    chooseRemote(next.dataset.remote); next.focus();
  });
}
$('remote-platform-toggle').addEventListener('click', () => { platformOverride = !currentWindows; renderRemotePicker(lastStatus?.remote); });
$('copy-remote').addEventListener('click', async () => {
  if (!$('copy-remote').disabled) await copyText($('remote-command').textContent, $('remote-copy-feedback'), 'Copied. Run the command on the host.');
});
function renderRemoteResults(report) {
  const list = $('remote-results');
  const items = (report.checks || []).map(check => {
    const item = document.createElement('li'); item.className = 'remote-result'; item.dataset.status = check.status;
    const badge = document.createElement('span'); badge.className = 'remote-result-status'; badge.textContent = check.status;
    const name = document.createElement('span'); name.className = 'remote-result-name'; name.textContent = check.name;
    const message = document.createElement('span'); message.className = 'remote-result-message'; message.textContent = check.message;
    item.append(badge, name, message);
    return item;
  });
  list.replaceChildren(...items); list.hidden = items.length === 0;
  const failed = (report.checks || []).find(check => check.status === 'FAIL');
  const localOnly = lastStatus?.remote?.mode === 'local' && failed?.name === 'Public address';
  setText($('remote-check-summary'), report.ok
    ? lastStatus?.oauth_connected ? 'Host checks passed.' : 'Host checks passed. Your agent still needs to sign in and request access.'
    : localOnly ? 'This address is local. Select “In the cloud” to set up HTTPS.'
    : `Not reachable yet${failed ? `: fix “${failed.name}” first` : ''}.`);
}
$('remote-check').addEventListener('click', async () => {
  const button = $('remote-check');
  if (button.disabled) return;
  const generation = authGeneration;
  remoteCheckController?.abort();
  remoteCheckController = typeof AbortController === 'function' ? new AbortController() : null;
  button.disabled = true; button.setAttribute('aria-busy', 'true');
  setText($('remote-check-summary'), 'Checking HTTPS and MCP from the host…');
  try {
    const report = await api('/api/remote-check', {method: 'POST', body: '{}', signal: remoteCheckController?.signal});
    if (generation !== authGeneration || remoteCheckController?.signal.aborted) return;
    renderRemoteResults(report);
  } catch (e) {
    if (generation !== authGeneration || e.name === 'AbortError') return;
    setText($('remote-check-summary'), e.message); $('remote-results').hidden = true;
  } finally {
    if (generation === authGeneration) { button.disabled = false; button.removeAttribute('aria-busy'); }
  }
});

// Copying, with a manual fallback when the clipboard is blocked ------------------------------
function manualCopy(text) {
  const area = $('prompt-text'); area.value = text;
  $('prompt-dialog').showModal?.(); area.focus?.(); area.select?.();
}
async function copyText(text, element, done) {
  try { await navigator.clipboard.writeText(text); element.textContent = done; return true; }
  catch { element.textContent = 'Automatic copy was blocked. Copy the text from the dialog.'; manualCopy(text); return false; }
}
$('copy-url').addEventListener('click',async()=>{try{await navigator.clipboard.writeText($('mcp-url').value);$('copy-feedback').textContent='Endpoint copied';}catch{$('mcp-url').focus();$('mcp-url').select();$('copy-feedback').textContent='Select and copy the endpoint manually.';}});
$('copy-first-task').addEventListener('click', async () => {
  await copyText($('first-task-prompt').textContent.trim(), $('first-task-feedback'), 'Copied. Give it to your agent with Agent Computer enabled.');
});
// No manual “connected” checkbox: approval comes from /api/status.
// Sidebar ("inspector") beside the desktop. It stays open unless the owner hides it.
function setInspector(open, {persist = true} = {}) {
  $('workspace').dataset.inspector = open ? 'open' : 'closed';
  const toggle = $('inspector-toggle');
  toggle.setAttribute('aria-expanded', String(open));
  toggle.setAttribute('aria-label', open ? 'Hide sidebar' : 'Show sidebar');
  toggle.setAttribute('title', open ? 'Hide sidebar (I)' : 'Show sidebar (I)');
  $('inspector').inert = !open && !stackedLayout();
  if (persist) remember(storage, 'agent-computer-inspector-hidden', !open);
}
function stackedLayout() { return typeof matchMedia === 'function' && matchMedia('(max-width: 1023px)').matches; }
function openSection(id) {
  if (!stackedLayout() && $('workspace').dataset.inspector !== 'open') setInspector(true);
  const section = $(id); section.open = true;
  section.scrollIntoView?.({behavior: 'smooth', block: 'nearest'});
  section.querySelector?.('summary')?.focus?.();
}
setInspector(!recalled(storage, 'agent-computer-inspector-hidden'), {persist: false});
if (typeof matchMedia === 'function') matchMedia('(max-width: 1023px)').addEventListener?.('change', () => setInspector($('workspace').dataset.inspector === 'open', {persist: false}));
$('inspector-toggle').addEventListener('click', () => setInspector($('workspace').dataset.inspector !== 'open'));
// Single-key shortcuts only while focus is outside the desktop and form fields, so typing on the
// remote computer or in a field is never intercepted.
const SHORTCUT_SECTIONS = {'1': 'connection-settings', '2': 'workspace-details', '3': 'personal-settings'};
function shortcutAllowed(event) {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey || event.repeat) return false;
  if ($('workspace').hidden || document.querySelector?.('dialog[open]')) return false;
  const target = event.target;
  if (target?.closest?.('#screen-shell, input, textarea, select, [contenteditable]')) return false;
  return true;
}
document.addEventListener?.('keydown', event => {
  if (!shortcutAllowed(event)) return;
  const key = event.key.toLowerCase();
  if (key === 'i' && !stackedLayout()) { event.preventDefault(); setInspector($('workspace').dataset.inspector !== 'open'); }
  else if (key === 'f') { event.preventDefault(); $('fullscreen').click(); }
  else if (SHORTCUT_SECTIONS[key]) {
    event.preventDefault();
    const section = $(SHORTCUT_SECTIONS[key]);
    if (section.open && $('workspace').dataset.inspector === 'open') section.open = false; else openSection(SHORTCUT_SECTIONS[key]);
  }
});
$('setup-continue').addEventListener('click', () => {
  remember(sessionStore, 'agent-computer-setup-later', true);
  $('setup-banner').hidden = true;
  openSection('connection-settings');
});
$('setup-dismiss').addEventListener('click', () => { remember(sessionStore, 'agent-computer-setup-later', true); $('setup-banner').hidden = true; });
$('fullscreen').addEventListener('click',async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await $('screen-shell').requestFullscreen();}catch{error(new Error('Full screen isn’t available in this browser.'));}});

// Files ---------------------------------------------------------------------------------------
let listedFiles = [];
const DOWNLOAD_LIMIT = 20 * 1024 * 1024;
function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  return bytes < 1048576 ? `${(bytes / 1024).toFixed(1)} KiB` : `${(bytes / 1048576).toFixed(1)} MiB`;
}
function fileLink(file) {
  const unavailable = file.available === false ? 'Unavailable' : file.bytes > DOWNLOAD_LIMIT ? 'Over 20 MiB' : '';
  if (unavailable) {
    const note = document.createElement('span');
    note.textContent = file.path + ' · ' + unavailable;
    note.className = 'artifact-missing';
    return note;
  }
  const link = document.createElement('a');
  link.textContent = file.path;
  link.href = '/api/artifacts/' + file.path.split('/').map(encodeURIComponent).join('/');
  link.download = file.path.split('/').pop();
  return link;
}
function renderFiles() {
  const query = $('file-search').value.trim().toLowerCase();
  const matches = listedFiles.filter(file => file.path.toLowerCase().includes(query));
  if (!matches.length) {
    $('files').replaceChildren(query
      ? emptyItem('No matches', 'Try a different name or folder.')
      : emptyItem('No files yet', 'Save a file in the workspace to see it here.'));
    return;
  }
  $('files').replaceChildren(...matches.map(file => {
    const item = document.createElement('li'), size = document.createElement('span');
    size.className = 'file-size'; size.textContent = formatBytes(file.bytes);
    item.append(fileLink(file), size);
    return item;
  }));
}
$('file-search').addEventListener('input', renderFiles);
async function files({auto = false} = {}) {
  const generation = authGeneration, request = ++filesGeneration, button = $('refresh-files');
  lastFilesAt = Date.now();
  if (!auto) button.disabled = true;
  try {
    const data = await api('/api/artifacts');
    if (generation !== authGeneration || request !== filesGeneration || $('workspace').hidden) return;
    const capped = data.files.length === data.limit;
    setText($('file-count'), String(data.files.length) + (capped ? '+' : ''));
    setText($('files-updated'), 'Checked ' + new Date().toLocaleTimeString());
    const signature = JSON.stringify(data.files);
    if (signature === filesSignature) return;
    filesSignature = signature;
    listedFiles = data.files;
    $('file-search').hidden = !listedFiles.length && !$('file-search').value;
    const note = [];
    if (capped) note.push(`Showing the first ${data.limit} files. Filtering only searches this list.`);
    if (listedFiles.some(file => file.bytes > DOWNLOAD_LIMIT)) note.push('Download limit: 20 MiB per file. Split larger files in the workspace first.');
    $('files-note').hidden = !note.length;
    setText($('files-note'), note.join(' '));
    renderFiles();
  } catch (e) {
    if (generation === authGeneration && request === filesGeneration) setText($('files-updated'), 'Couldn’t refresh. ' + e.message);
  } finally {
    if (generation === authGeneration && !auto) button.disabled = false;
  }
}
$('refresh-files').addEventListener('click',()=>files());
$('workspace-details').addEventListener('toggle', () => { if ($('workspace-details').open && !$('workspace').hidden) files(); });
$('personal-settings').addEventListener('toggle', () => { if ($('personal-settings').open && !$('workspace').hidden) loadPersonal(); });
const taskExamples = {
  planner: 'Help me plan a weekend. Ask for my location, available time, budget, and interests if missing. Use the browser to check sources, distinguish facts from assumptions, then use Coding Tools MCP to create an editable plan in the workspace. Do not book or pay for anything.',
  files: 'Help organize files I provide in the workspace. First inspect and propose a structure. Use Coding Tools MCP to make a non-destructive organized copy and an index. Preserve originals and flag uncertain classifications. Ask me for files if none are available.',
  tool: 'Build a small personal tool for a routine I describe. Ask what it should do if needed. Use Coding Tools MCP to create the files and run checks, open the result in the shared browser, test its controls, and show me how to download it. Use clearly labeled sample data until I provide my own.'
};
for (const button of document.querySelectorAll('[data-task]')) button.addEventListener('click', async () => {
  const prompt = 'Check session_status. If optional memory is configured, read personal_context and use relevant saved preferences, goals, constraints, and task history; otherwise ask for missing details. ' + taskExamples[button.dataset.task] + ' If memory is configured, record progress and results with personal_record_task, linking real workspace files. Do not claim external actions are complete without checking.';
  await copyText(prompt, $('task-feedback'), 'Prompt copied. Give it to your connected agent to begin.');
});

// Personal context (optional) ------------------------------------------------------------------
let storageName = 'Context storage', personalLoading = false, personalGeneration = 0;
let personalData = null, importedContext = null, personalEditors = {};
const taskStatusLabels = {planned: 'Planned', in_progress: 'In progress', needs_input: 'Needs your input', completed: 'Completed', cancelled: 'Cancelled'};
function feedback(text) { $('personal-feedback').textContent = text; $('personal-feedback').hidden = false; setTimeout(() => { $('personal-feedback').hidden = true; }, 7000); }
function contextUnavailable(e) {
  if ($('workspace').hidden) return;
  personalData = null;
  const disabled = storageName === 'Optional memory';
  $('personal-workspace').dataset.ready = 'false';
  $('memory-guide').hidden = false;
  setText($('task-count'), '0');
  $('context-provider').textContent = disabled ? 'Optional memory · off' : `${storageName} · unavailable`;
  $('profile-summary').textContent = disabled ? 'You can use the desktop without memory. To save preferences and tasks, choose a storage option on the host.' : e.message;
  $('profile-details').replaceChildren();
  $('personal-task-list').replaceChildren();
  for (const id of ['edit-profile', 'new-task', 'import-context']) $(id).disabled = true;
  $('export-context').setAttribute('aria-disabled', 'true');
}
async function loadPersonal() {
  if (storageName === 'Optional memory') {
    if ($('context-provider').textContent !== 'Optional memory · off') contextUnavailable();
    return;
  }
  if (personalLoading) return;
  personalLoading = true; const generation = personalGeneration, session = authGeneration;
  try {
    const data = await api('/api/personal');
    if (generation !== personalGeneration || session !== authGeneration || $('workspace').hidden) return;
    updatePersonal(data);
  } catch(e) {
    if (generation === personalGeneration && session === authGeneration) contextUnavailable(e);
  } finally { if (generation === personalGeneration) personalLoading = false; }
}
function updatePersonal(data) {
  if (personalData?.revision > data.revision) return;
  // A successful write can restore access before the next poll.
  setText($('context-provider'), `${storageName} · connected`);
  if ($('personal-workspace').dataset.ready !== 'true') {
    $('personal-workspace').dataset.ready = 'true';
    $('memory-guide').hidden = true;
    for (const id of ['edit-profile', 'new-task', 'import-context']) $(id).disabled = false;
    $('export-context').removeAttribute('aria-disabled');
  }
  // File availability can change without a preference or task revision.
  if (personalData && JSON.stringify(personalData) === JSON.stringify(data)) return;
  personalData = data;
  renderPersonal();
}
function renderPersonal() {
  const profile = personalData.profile;
  $('profile-summary').textContent = profile.name ? `For ${profile.name}` : 'Saved preferences';
  const details = [];
  for (const [key, label] of [['preferences', 'I prefer'], ['goals', 'I’m working toward'], ['constraints', 'Keep in mind']]) {
    if (!profile[key]) continue;
    const term = document.createElement('dt'), description = document.createElement('dd');
    term.textContent = label; description.textContent = profile[key]; details.push(term, description);
  }
  if (!profile.name && !details.length) $('profile-summary').textContent = 'No preferences saved. Choose Edit to add a name, goals or limits.';
  $('profile-details').replaceChildren(...details);
  $('task-count').textContent = personalData.tasks.length;
  if (!personalData.tasks.length) {
    const empty = document.createElement('p'); empty.className = 'context-empty'; empty.textContent = 'No tasks saved yet.';
    $('personal-task-list').replaceChildren(empty); return;
  }
  $('personal-task-list').replaceChildren(...personalData.tasks.map(task => {
    const card = document.createElement('article'); card.className = 'personal-task';
    const top = document.createElement('div'); top.className = 'task-top';
    const title = document.createElement('h3'); title.textContent = task.title;
    const status = document.createElement('span'); status.className = 'task-status'; status.dataset.status = task.status; status.textContent = taskStatusLabels[task.status];
    top.append(title, status); card.append(top);
    if (task.summary) { const summary = document.createElement('p'); summary.textContent = task.summary; card.append(summary); }
    if (task.next_step) { const next = document.createElement('p'); next.className = 'task-next'; next.textContent = `Next: ${task.next_step}`; card.append(next); }
    if (task.evidence) { const evidence = document.createElement('details'), label = document.createElement('summary'), text = document.createElement('p'); label.textContent = 'Evidence / checks'; text.textContent = task.evidence; evidence.append(label, text); card.append(evidence); }
    if (task.artifact_details.length) {
      const links = document.createElement('div'); links.className = 'task-artifacts';
      for (const file of task.artifact_details) links.append(fileLink(file));
      card.append(links);
    }
    const bottom = document.createElement('div'); bottom.className = 'task-bottom';
    const by = document.createElement('span'); by.textContent = `${task.updated_by === 'agent' ? 'AI-reported' : 'Owner-reported'} · ${task.updated_at ? new Date(task.updated_at).toLocaleDateString() : 'Imported'}`;
    const actions = document.createElement('div'), edit = document.createElement('button'), resume = document.createElement('button');
    edit.className = 'btn btn-quiet'; edit.type = 'button'; edit.textContent = 'Edit'; edit.addEventListener('click', () => openTask(task));
    resume.className = 'btn btn-quiet'; resume.type = 'button'; resume.textContent = 'Copy task prompt'; resume.addEventListener('click', () => copyTask(task));
    actions.append(edit, resume); bottom.append(by, actions); card.append(bottom); return card;
  }));
}
// Opening the same dialog again starts a new draft, even at the same revision.
function beginEdit(kind) {
  const revision = personalData.revision;
  const editor = personalEditors[kind] ??= {};
  editor.draft = {revision};
  // Start from submitted fields, not an outdated copy that could undo the pending save.
  const {pending} = editor;
  return pending?.expected_revision === revision ? pending[kind] : null;
}
async function savePersonal(event, kind, changes, message) {
  event.preventDefault();
  const {submitter} = event;
  if (submitter.disabled) return;
  const session = authGeneration, editor = personalEditors[kind];
  const {draft} = editor;
  editor.pending = {expected_revision:draft.revision, ...changes};
  submitter.disabled = true;
  try {
    const path = kind === 'task' ? 'tasks' : kind;
    const data = await api('/api/personal/' + path, {
      method: kind === 'profile' ? 'PUT' : 'POST',
      body: JSON.stringify(editor.pending)
    });
    if (session !== authGeneration || $('workspace').hidden) return;
    personalGeneration++; personalLoading = false; // Ignore polls started before this save completed.
    updatePersonal(data);
    if (editor.draft === draft) {
      $(kind + '-dialog').close();
      feedback(message);
    } else if (kind !== 'import' && editor.draft.revision === draft.revision) {
      // Only advance past our own write. Other sessions still trigger normal conflicts.
      editor.draft.revision = data.revision;
    }
  } catch (e) {
    if (session === authGeneration && editor.draft === draft) {
      $(kind === 'task' ? 'personal-task-error' : kind + '-error').textContent = e.message;
    }
  } finally {
    editor.pending = null;
    submitter.disabled = false;
  }
}
function showProfile() {
  if (!personalData) return;
  const profile = beginEdit('profile') || personalData.profile;
  for (const key of ['name', 'preferences', 'goals', 'constraints']) $(`profile-${key}`).value = profile[key];
  $('profile-error').textContent = ''; $('profile-dialog').showModal();
}
$('edit-profile').addEventListener('click', showProfile);
for (const close of document.querySelectorAll('[data-close]')) close.addEventListener('click', () => $(close.dataset.close).close());
$('profile-form').addEventListener('submit', event => {
  const profile = Object.fromEntries(['name', 'preferences', 'goals', 'constraints'].map(key => [key, $(`profile-${key}`).value]));
  return savePersonal(event, 'profile', {profile}, 'Preferences saved. Your connected AI can read them before its next task.');
});
function openTask(task = null) {
  if (!personalData) return;
  const pending = beginEdit('task');
  if (pending && pending.id === task?.id) task = pending;
  $('task-dialog-title').textContent = task ? 'Edit task' : 'New task';
  $('personal-task-id').value = task?.id || crypto.randomUUID();
  for (const key of ['title', 'summary', 'evidence']) $(`personal-task-${key}`).value = task?.[key] || '';
  $('personal-task-status').value = task?.status || 'planned'; $('personal-task-next-step').value = task?.next_step || '';
  $('personal-task-artifacts').value = task?.artifacts.join('\n') || ''; $('personal-task-error').textContent = ''; $('task-dialog').showModal();
}
$('new-task').addEventListener('click', () => openTask());
$('personal-task-form').addEventListener('submit', event => {
  const task = Object.fromEntries(['id', 'title', 'status', 'summary', 'evidence'].map(key => [key, $(`personal-task-${key}`).value]));
  task.next_step = $('personal-task-next-step').value; task.artifacts = $('personal-task-artifacts').value.split('\n').map(path => path.trim()).filter(Boolean);
  return savePersonal(event, 'task', {task}, 'Task saved. Copy its prompt to your connected AI chat to work on it.');
});
async function copyTask(task) {
  const prompt = `Read personal_context first. Continue task ${JSON.stringify(task.id)}: ${task.title}. Use relevant saved preferences, goals, constraints and previous results. ${task.next_step ? 'Next step: ' + task.next_step : 'Ask me about any essential missing details.'} Use Coding Tools MCP for files, editing and execution. Record progress and evidence with personal_record_task, linking real workspace artifacts. Only report external actions complete after verifying them; ask before commitments or sending anything.`;
  try { await navigator.clipboard.writeText(prompt); feedback('Task prompt copied. Give it to your connected agent.'); }
  catch { feedback('Automatic copy was blocked. Copy the prompt from the dialog.'); manualCopy(prompt); }
}
$('import-context').addEventListener('click', () => $('context-file').click());
$('context-file').addEventListener('change', async event => {
  const file = event.target.files[0]; if (!file) return; const generation = authGeneration;
  try {
    if (file.size > 128 * 1024) throw new Error('Choose a context export smaller than 128 KiB.');
    const context = JSON.parse(await file.text());
    if (generation !== authGeneration || $('workspace').hidden) return;
    importedContext = context;
    if (importedContext.schema_version !== 1 || !importedContext.profile || !Array.isArray(importedContext.tasks)) throw new Error('Choose an Agent Computer personal context export.');
    beginEdit('import'); $('import-preview').textContent = `${file.name}: ${importedContext.tasks.length} task record(s).`;
    $('import-error').textContent = ''; $('import-dialog').showModal();
  } catch (e) { if (generation === authGeneration) feedback(e instanceof SyntaxError ? 'That file isn’t valid JSON. Choose an Agent Computer context export.' : e.message); } finally { event.target.value = ''; }
});
$('import-form').addEventListener('submit', event =>
  savePersonal(event, 'import', {context:importedContext}, 'Context imported. Artifact files must be copied separately.'));
refresh();
