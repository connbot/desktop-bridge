// Execute the real viewer script with a tiny DOM/network harness. Only noVNC's
// dynamic import is stubbed: these checks cover UI state, not rendering or server authorization.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../src/desktop_bridge/static/app.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../src/desktop_bridge/static/index.html'), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));
const response = data => ({ok:true, json:async () => data});
const failure = message => ({ok:false, json:async () => ({message})});
const status = {csrf:'test-only', state:'READY', events:[], mcp_url:'http://localhost/mcp', context_store:{provider:'disabled'}, in_flight:false};

test('acceptance socket capture preserves the native prototype required by noVNC', () => {
  class NativeWebSocket {
    static OPEN = 1;
    constructor(url, protocols) { this.url=url; this.protocols=protocols; }
    send() {}
    close() {}
    get binaryType() { return 'arraybuffer'; }
    get onerror() { return null; }
    get onmessage() { return null; }
    get onopen() { return null; }
    get protocol() { return ''; }
    get readyState() { return 1; }
  }
  const window = {WebSocket:NativeWebSocket};
  const capture = fs.readFileSync(path.join(__dirname, '../scripts/capture-shared-sockets.js'), 'utf8');
  vm.runInNewContext(capture, {window, URL});
  const protocols=['binary'];
  const socket=new window.WebSocket('ws://localhost/desktop/shared', protocols);
  assert.equal(Object.getPrototypeOf(socket), NativeWebSocket.prototype);
  assert.equal(socket.protocols, protocols);
  assert.equal(window.WebSocket.OPEN, NativeWebSocket.OPEN);
  assert.ok(socket instanceof window.WebSocket);
  // Matches noVNC 1.3 Websock.attach's shallow property validation.
  const props=[...Object.keys(socket), ...Object.getOwnPropertyNames(Object.getPrototypeOf(socket))];
  for (const name of ['send','close','binaryType','onerror','onmessage','onopen','protocol','readyState']) {
    assert.ok(props.includes(name), `Raw channel missing property: ${name}`);
  }
  new window.WebSocket('ws://localhost/desktop/view');
  assert.equal(window.__sharedSockets.length, 1);
  assert.equal(window.__sharedSockets[0], socket);
});

function harness({defer = [], deferImport = false} = {}) {
  const elements = new Map(), timers = new Map(), requests = [], pending = [], calls = [], connections = [], imports = [];
  let timerId = 0;
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      hidden:id === 'workspace', open:false, textContent:'', value:'', dataset:{}, parentElement:{dataset:{}}, disabled:false, handlers:{}, attrs:{},
      addEventListener(name,handler){this.handlers[name]=handler;},
      setAttribute(name,value){this.attrs[name]=value;}, removeAttribute(name){delete this.attrs[name];},
      replaceChildren(){}, append(){}, showModal(){this.open=true;}, close(){this.open=false;}, focus(){}, select(){}, classList:{add(){},remove(){}}
    });
    return elements.get(id);
  }
  const controls = ['paused','agent','private'].map(mode => { const button=element(mode); button.dataset.mode=mode; return button; });
  class RFB {
    constructor(screen,url){this.url=url;this.handlers={};this.disconnectCalls=0;connections.push(this);}
    addEventListener(name,handler){this.handlers[name]=handler;}
    emit(name){this.handlers[name]?.();}
    disconnect(){this.disconnectCalls++;this.emit('disconnect');}
  }
  const context = vm.createContext({
    document:{getElementById:element, querySelectorAll:selector=>selector==='[data-mode]'?controls:[], createElement:()=>element('new'), createTextNode:x=>x},
    fetch: async (url,options) => {
      calls.push({url,options});
      if (url === '/api/status') return new Promise((resolve,reject) => requests.push({resolve,reject}));
      if (defer.includes(url)) return new Promise((resolve,reject) => pending.push({url,resolve,reject}));
      if (url === '/api/artifacts') return response({files:[]});
      if (url === '/api/login') return response({csrf:'new-login-only'});
      if (url === '/api/logout' || url.startsWith('/api/control/')) return response({});
      return failure('Optional memory is off');
    },
    loadRFB:()=>deferImport ? new Promise(resolve=>imports.push(()=>resolve({default:RFB}))) : Promise.resolve({default:RFB}),
    URLSearchParams, URL, location:{search:'',origin:'http://localhost',protocol:'http:',host:'localhost'},
    setTimeout:(callback,ms)=>{const id=++timerId;timers.set(id,{callback,ms});return id;}, clearTimeout:id=>timers.delete(id),
    console, navigator:{}, crypto:{randomUUID:require('node:crypto').randomUUID}, Date, JSON, Error, Array, Object, String, Promise, AbortController, DOMException
  });
  assert.ok(source.includes("await import('/novnc/core/rfb.js')"));
  vm.runInContext(source.replace("await import('/novnc/core/rfb.js')",'await loadRFB()'),context);
  return {
    element, controls, requests, pending, calls, connections, imports, timers, run:code=>vm.runInContext(code,context),
    async open(state=status){requests[0].resolve(response(state));await tick();},
    poll(){const [id,timer]=[...timers].find(([,timer])=>timer.ms===2500);timers.delete(id);return timer.callback();},
    expireConnect(){const [id,timer]=[...timers].find(([,timer])=>timer.ms===15000);timers.delete(id);return timer.callback();}
  };
}

test('an old status success cannot reopen the viewer after logout', async()=>{
  const h=harness();
  h.run('loginView()');
  h.requests[0].resolve(response(status));
  await tick();
  assert.equal(h.element('workspace').hidden,true);
  assert.equal(h.element('login').hidden,false);
  assert.equal(h.element('mcp-url').value,'');
  assert.equal(h.timers.size,0);
  assert.equal(h.connections.length,0);
});

test('an old status error cannot replace a newer login state', async()=>{
  const h=harness();
  h.run('loginView(); refresh()');
  h.requests[1].resolve(response(status));
  await tick();
  h.requests[0].resolve(failure('Login required'));
  await tick();
  assert.equal(h.element('workspace').hidden,false);
  assert.equal(h.element('login').hidden,true);
});

test('the latest status request wins even within the same login session', async()=>{
  const h=harness();
  h.run('refresh()');
  h.requests[1].resolve(response({...status,state:'PRIVATE'}));
  await tick();
  h.requests[0].resolve(response(status));
  await tick();
  assert.equal(h.element('status').textContent,'Private');
  assert.match(h.element('control-note').textContent,/until you resume/);
  assert.equal([...h.timers.values()].filter(timer=>timer.ms===2500).length,1);
});

test('login opens an interactive shared screen even when busy', async()=>{
  const h=harness();
  await h.open({...status,state:'AGENT',in_flight:true,oauth_connected:true});
  assert.equal(h.element('workspace').hidden,false);
  assert.equal(h.element('login').hidden,true);
  assert.equal(h.element('mcp-url').value,status.mcp_url);
  assert.equal(h.connections[0].url,'ws://localhost/desktop/shared');
  assert.equal(h.connections[0].viewOnly,false);
  assert.equal([...h.timers.values()].filter(timer=>timer.ms===2500).length,1);
  // Status first; the only other request is the background file count shown in the sidebar.
  assert.deepEqual(h.calls.map(call=>call.url),['/api/status','/api/artifacts']);
  assert.match(h.element('view-label').textContent,/Click or type/);
  assert.equal(h.element('paused').hidden,false);
  assert.equal(h.element('agent').hidden,true);
});

test('a current authentication error still returns to login', async()=>{
  const h=harness();
  h.element('workspace').hidden=false;
  h.element('login').hidden=true;
  h.requests[0].resolve(failure('Login required'));
  await tick();
  assert.equal(h.element('workspace').hidden,true);
  assert.equal(h.element('login').hidden,false);
});

test('a delayed initial authentication error cannot undo successful login', async()=>{
  const h=harness();
  h.element('token').value='synthetic-test-token';
  const submit={disabled:false};
  const login=h.element('login-form').handlers.submit({preventDefault(){},submitter:submit});
  await tick();
  h.requests[1].resolve(response(status));
  await login;
  h.requests[0].resolve(failure('Login required'));
  await tick();
  assert.equal(h.element('workspace').hidden,false);
  assert.equal(h.element('login').hidden,true);
  assert.equal(submit.disabled,false);
});

test('a delayed login response cannot reopen a logged-out viewer', async()=>{
  const h=harness({defer:['/api/login']});
  const submit={disabled:false};
  const login=h.element('login-form').handlers.submit({preventDefault(){},submitter:submit});
  h.run('loginView()');
  h.pending[0].resolve(response({csrf:'old-login'}));
  await login;
  assert.equal(h.requests.length,1);
  assert.equal(h.element('workspace').hidden,true);
  assert.equal(h.run('csrf'),'');
});

test('private and paused states keep the same owner screen and expose explicit resume', async()=>{
  const h=harness();
  await h.open();
  for (const state of ['PRIVATE','PAUSED','HUMAN','STOPPED']) {
    const polling=h.poll();
    h.requests.at(-1).resolve(response({...status,state}));
    await polling;
    assert.equal(h.connections.length,1);
    assert.equal(h.connections[0].disconnectCalls,0);
    assert.equal(h.element('agent').hidden,false);
    assert.equal(h.element('paused').hidden,true);
  }
  assert.equal(h.calls.some(call=>call.url.startsWith('/api/control/')),false);
});

test('disconnected shared screens reconnect through polling without a mode change', async()=>{
  const h=harness();
  await h.open();
  h.connections[0].emit('connect');
  h.connections[0].emit('disconnect');
  assert.equal([...h.timers.values()].some(timer=>timer.ms===15000),false);
  assert.equal(h.element('connection-overlay').hidden,false);
  assert.equal(h.element('connection-label').textContent,'Reconnecting…');
  const polling=h.poll();
  h.requests[1].resolve(response(status));
  await polling; await tick();
  assert.equal(h.connections.length,2);
  h.connections[1].emit('connect');
  assert.equal(h.element('connection-overlay').hidden,true);
  h.connections[0].emit('disconnect');
  assert.equal(h.element('connection-label').textContent,'Connected');
  assert.equal(h.element('screen').dataset.connected,'true');
  assert.equal(h.calls.some(call=>call.url.startsWith('/api/control/')),false);
});

test('a handshake with no events times out and retries without trusting late socket callbacks', async()=>{
  const h=harness();
  await h.open();
  const timedOut=h.connections[0];
  h.expireConnect();
  assert.equal(timedOut.disconnectCalls,1);
  assert.equal(h.element('connection-label').textContent,'Reconnecting…');
  assert.equal(h.element('connection-overlay').hidden,false);
  assert.equal(h.run('rfb'),null);
  const polling=h.poll();
  h.requests[1].resolve(response(status));
  await polling; await tick();
  assert.equal(h.connections.length,2);
  timedOut.emit('connect');
  assert.equal(h.element('screen').dataset.connected,'false');
  assert.equal(h.element('connection-label').textContent,'Connecting…');
  h.connections[1].emit('connect');
  timedOut.emit('disconnect');
  assert.equal(h.element('connection-label').textContent,'Connected');
  assert.equal(h.element('screen').dataset.connected,'true');
  assert.equal([...h.timers.values()].some(timer=>timer.ms===15000),false);
});

test('a timed-out noVNC import cannot create a stale screen after polling retries', async()=>{
  const h=harness({deferImport:true});
  await h.open();
  h.expireConnect();
  const polling=h.poll();
  h.requests[1].resolve(response(status));
  await polling;
  assert.equal(h.imports.length,2);
  h.imports[0]();
  await tick();
  assert.equal(h.connections.length,0);
  h.imports[1]();
  await tick();
  assert.equal(h.connections.length,1);
  h.connections[0].emit('connect');
  assert.equal(h.element('screen').dataset.connected,'true');
  assert.equal([...h.timers.values()].some(timer=>timer.ms===15000),false);
});

test('a pending noVNC import cannot create a screen after logout', async()=>{
  const h=harness({deferImport:true});
  await h.open();
  h.run('loginView()');
  h.imports[0]();
  await tick();
  assert.equal(h.connections.length,0);
  assert.equal(h.timers.size,0);
});

test('a delayed control response cannot refresh a logged-out session', async()=>{
  const h=harness({defer:['/api/control/paused']});
  await h.open();
  const pause=h.element('paused').handlers.click();
  h.run('loginView()');
  h.pending[0].resolve(response({}));
  await pause;
  assert.equal(h.requests.length,1);
  assert.equal(h.element('workspace').hidden,true);
  assert.equal(h.timers.size,0);
});

test('optional context errors do not delay the desktop or change a newer session', async()=>{
  const h=harness({defer:['/api/personal']});
  await h.open({...status,context_store:{provider:'local'}});
  h.element('personal-settings').open=true;
  h.element('personal-settings').handlers.toggle();
  h.run('loginView(); refresh()');
  h.requests[1].resolve(response(status));
  await tick();
  h.element('profile-summary').textContent='New session context';
  h.pending[0].resolve(failure('Old optional context error'));
  await tick();
  assert.equal(h.element('profile-summary').textContent,'New session context');
  assert.equal(h.element('workspace').hidden,false);
  assert.equal(h.connections.length,2);
});

test('task files refresh even when the saved task has not changed', async()=>{
  const h=harness({defer:['/api/personal']});
  await h.open({...status,context_store:{provider:'local'}});
  for (const available of [true,false]) {
    const refresh=h.run('loadPersonal()');
    const artifact={path:'plan.txt',available,bytes:available?100:null};
    h.pending.at(-1).resolve(response({revision:2,profile:{name:'Alex'},tasks:[{title:'Plan',artifact_details:[artifact]}]}));
    await refresh;
    assert.equal(h.run('personalData.tasks[0].artifact_details[0].available'),available);
    assert.equal(h.element('profile-summary').textContent,'For Alex');
  }
});

const initialContext={schema_version:1,revision:0,profile:{name:'Alex',preferences:'',goals:'',constraints:''},tasks:[]};
async function personalEditor(path) {
  const h=harness({defer:['/api/personal','/api/personal/'+path]});
  await h.open({...status,context_store:{provider:'local'}});
  const read=async result=>{
    const poll=h.run('loadPersonal()');
    h.pending.at(-1).resolve(result);
    await poll;
  };
  await read(response(initialContext));
  const kind=path==='tasks'?'task':path;
  const dialog=h.element(kind+'-dialog'), button={disabled:false};
  const form=h.element((kind==='task'?'personal-task':kind)+'-form');
  const submit=()=>form.handlers.submit({preventDefault(){},submitter:button});
  function complete() {
    const {expected_revision,profile,task}=JSON.parse(h.calls.at(-1).options.body);
    const saved=response({...initialContext,revision:expected_revision+1,profile:profile||initialContext.profile,
      tasks:task?[{...task,artifact_details:[]}]:[]});
    h.pending.at(-1).resolve(saved);
    return saved;
  }
  const open=()=>kind==='import'
    ? h.element('context-file').handlers.change({target:{files:[{text:async()=>JSON.stringify(initialContext)}]}})
    : h.element(kind==='task'?'new-task':'edit-profile').handlers.click();
  await open();
  assert.equal(dialog.open,true);
  return {...h,read,open,dialog,submit,button,complete};
}

for (const path of ['profile','tasks','import']) {
  test(`a successful ${path} save immediately recovers from a failed memory poll`, async()=>{
    const h=await personalEditor(path);
    if (path==='tasks') h.element('personal-task-title').value='Draft';
    await h.read(failure('Storage temporarily unavailable'));
    assert.equal(h.element('personal-workspace').dataset.ready,'false');
    const save=h.submit();
    const saved=h.complete();
    await save;
    assert.equal(h.dialog.open,false);
    assert.equal(h.element('personal-workspace').dataset.ready,'true');
    assert.equal(h.element('context-provider').textContent,'Local file · connected');
    assert.equal(h.element('memory-guide').hidden,true);
    for (const id of ['edit-profile','new-task','import-context']) assert.equal(h.element(id).disabled,false);
    assert.equal(h.element('export-context').attrs['aria-disabled'],undefined);
    await h.read(saved);
    assert.equal(h.element('personal-workspace').dataset.ready,'true');
  });
}

for (const [path,field] of [['profile','profile-name'],['tasks','personal-task-title']]) {
  test(`a late ${path} save must not dismiss the next draft`,async()=>{
    const h=await personalEditor(path);
    h.element(field).value='First';
    if (path==='profile') h.element('profile-goals').value='Keep this';
    const first=h.submit();
    h.dialog.close();
    await h.open();
    h.element(field).value='Second';
    h.complete();
    await first;
    assert.equal(h.dialog.open,true);
    assert.equal(h.element(field).value,'Second');
    assert.equal(h.button.disabled,false);
    const second=h.submit();
    const body=JSON.parse(h.calls.at(-1).options.body);
    assert.equal(body.expected_revision,1);
    assert.equal(body.profile?.name??body.task.title,'Second');
    if (path==='profile') assert.equal(body.profile.goals,'Keep this');
    h.complete();
    await second;
    assert.equal(h.dialog.open,false);
  });
}

test('a poll issued before a successful save cannot mark memory unavailable afterwards',async()=>{
  const h=await personalEditor('profile');
  const poll=h.run('loadPersonal()'), old=h.pending.at(-1);
  const save=h.submit();
  h.complete();
  await save;
  old.resolve(failure('Old error'));
  await poll;
  assert.equal(h.element('personal-workspace').dataset.ready,'true');
});

test('late optional file and profile responses cannot repopulate a signed-out viewer', async()=>{
  const h=harness({defer:['/api/artifacts','/api/personal/profile']});
  await h.open();
  h.run("personalData={revision:0,profile:{},tasks:[]}; showProfile()");
  const files=h.run('files()');
  const save=h.element('profile-form').handlers.submit({preventDefault(){},submitter:{disabled:false}});
  h.run('loginView()');
  h.element('file-count').textContent='0';
  for (const request of h.pending.filter(request=>request.url==='/api/artifacts')) request.resolve(response({files:[{path:'old.txt',bytes:100}]}));
  h.pending.find(request=>request.url==='/api/personal/profile').resolve(response({revision:1,profile:{name:'Old session'},tasks:[]}));
  await files; await save;
  assert.equal(h.element('file-count').textContent,'0');
  assert.equal(h.run('personalData'),null);
  assert.equal(h.element('personal-feedback').hidden,true);
  assert.equal(h.element('refresh-files').disabled,false);
});

test('a slow status response from before pause cannot overwrite the pause result', async()=>{
  const h=harness();
  await h.open();
  const oldPolling=h.poll();
  const pause=h.element('paused').handlers.click();
  await tick();
  h.requests[2].resolve(response({...status,state:'PAUSED'}));
  await pause;
  h.requests[1].resolve(response(status));
  await oldPolling;
  assert.equal(h.element('status').textContent,'AI paused');
  assert.equal(h.element('agent').hidden,false);
  assert.equal(h.connections.length,1);
});

test('a busy desktop does not imply an agent has access or is working', async()=>{
  const h=harness();
  const badge=h.element('status'), note=h.element('control-note');
  // A preference read holds the same lock as an agent action.
  await h.open({...status,in_flight:true,oauth_connected:false});
  assert.equal(h.element('config-agent').textContent,'Not approved');
  assert.equal(badge.textContent,'Just you');
  assert.equal(badge.parentElement.dataset.busy,'false');
  assert.match(note.textContent,/No agent is approved/);

  for (const [state,label] of [['READY','Busy'],['PRIVATE','Private'],['PAUSED','AI paused']]) {
    h.poll();
    h.requests.at(-1).resolve(response({...status,state,in_flight:true,oauth_connected:true}));
    await tick();
    assert.equal(badge.textContent,label);
    assert.equal(badge.parentElement.dataset.busy,String(label==='Busy'));
    assert.doesNotMatch(note.textContent,/AI is working|current AI action/);
  }
});

test('shared and private messages describe automatic input and explicit privacy correctly', ()=>{
  const h=harness();
  assert.match(h.run('controlNote({state:"READY",oauth_connected:true,in_flight:false})'),/Watching does not pause/);
  assert.match(h.run('controlNote({state:"AGENT",oauth_connected:true,in_flight:true})'),/click or type/i);
  assert.match(h.run('controlNote({state:"AGENT",oauth_connected:true,in_flight:true,human_input_pending:true})'),/No hand-back needed/);
  assert.match(h.run('controlNote({state:"PRIVATE",in_flight:true})'),/observations and actions are blocked/);
  assert.match(h.run('controlNote({state:"PRIVATE",in_flight:false})'),/until you resume/);
  assert.match(h.run('controlNote({state:"PAUSED",in_flight:false})'),/Resume AI/);
});

test('the desktop precedes collapsed setup and optional content, with no takeover ritual', ()=>{
  const screen=html.indexOf('id="screen-shell"');
  assert.ok(screen>0);
  for (const id of ['connection-settings','workspace-details','personal-settings']) {
    const match=html.match(new RegExp(`<details[^>]*id="${id}"[^>]*>`));
    assert.ok(match,`${id} is a native collapsible section`);
    assert.ok(match.index>screen);
    assert.doesNotMatch(match[0],/\sopen(?:\s|>|=)/);
  }
  assert.doesNotMatch(html,/Take control|Hand back|id="reconnect"|data-mode="human"|Read-only viewer/);
});

// ——— UX redesign: explain connection states instead of retrying silently ———

test('a page opened at a different address explains why and does not open the stream', async()=>{
  const h=harness();
  await h.open({...status,mcp_url:'https://computer.example/mcp'});
  assert.equal(h.connections.length,0);
  assert.equal(h.element('connection-overlay').hidden,false);
  assert.equal(h.element('connection-overlay').dataset.kind,'origin');
  assert.match(h.element('overlay-detail').textContent,/https:\/\/computer\.example/);
  assert.equal(h.element('overlay-link').href,'https://computer.example/');
  assert.equal(h.element('connection-label').dataset.state,'blocked');
});

test('localhost and 127.0.0.1 count as the same computer', async()=>{
  const h=harness();
  await h.open({...status,mcp_url:'http://127.0.0.1/mcp'});
  assert.equal(h.connections.length,1);
  assert.notEqual(h.element('connection-overlay').dataset.kind,'origin');
});

test('a computer that is still starting shows a starting state, then connects when ready', async()=>{
  const h=harness();
  await h.open({...status,ready:false});
  assert.equal(h.connections.length,0);
  assert.equal(h.element('connection-overlay').hidden,false);
  assert.equal(h.element('connection-overlay').dataset.kind,'starting');
  assert.equal(h.element('connection-label').textContent,'Starting…');
  h.poll();
  h.requests.at(-1).resolve(response({...status,ready:true}));
  await tick();
  assert.equal(h.connections.length,1);
  h.connections[0].emit('connect');
  assert.equal(h.element('connection-overlay').hidden,true);
  assert.equal(h.element('connection-label').textContent,'Connected');
});

test('repeated stream failures show next steps while the label keeps reconnecting', async()=>{
  const h=harness();
  await h.open();
  h.connections[0].emit('disconnect');
  assert.equal(h.element('connection-overlay').dataset.kind,'reconnecting');
  assert.equal(h.element('connection-label').textContent,'Reconnecting…');
  h.poll();
  h.requests.at(-1).resolve(response(status));
  await tick();
  h.connections[1].emit('disconnect');
  assert.equal(h.element('connection-overlay').dataset.kind,'unreachable');
  assert.equal(h.element('overlay-steps').hidden,false);
  assert.equal(h.element('connection-label').textContent,'Reconnecting…');
  h.poll();
  h.requests.at(-1).resolve(response(status));
  await tick();
  h.connections[2].emit('connect');
  assert.equal(h.element('connection-overlay').hidden,true);
});

test('sign out & revoke asks for confirmation before revoking anything', async()=>{
  const h=harness();
  await h.open();
  let opened=0;
  h.element('revoke-dialog').showModal=()=>{opened++;};
  h.element('logout').handlers.click();
  await tick();
  assert.equal(opened,1);
  assert.ok(!h.calls.some(call=>call.url==='/api/logout'));
  assert.equal(h.element('workspace').hidden,false);
  const submit={disabled:false};
  await h.element('revoke-form').handlers.submit({preventDefault(){},submitter:submit});
  assert.ok(h.calls.some(call=>call.url==='/api/logout' && call.options.method==='POST'));
  assert.equal(h.element('workspace').hidden,true);
  assert.equal(h.element('login').hidden,false);
  assert.equal(submit.disabled,false);
});

test('local clients need no tunnel and only a real grant counts as approval', async()=>{
  const h=harness();
  await h.open();
  h.connections[0].emit('connect');
  assert.equal(h.element('setup-summary').textContent,'Local');
  assert.equal(h.element('endpoint-panel').hidden,false);
  assert.equal(h.element('remote-open').hidden,true);
  assert.equal(h.element('first-task').hidden,true);
  assert.equal(h.element('setup-banner').hidden,false);
  h.element('client-hosted').handlers.click();
  assert.equal(h.element('endpoint-panel').hidden,true);
  assert.equal(h.element('remote-open').hidden,false);
  h.element('client-local').handlers.click();
  h.poll();
  h.requests.at(-1).resolve(response({...status,oauth_connected:true,config:{command_policy:'dangerous',optional_mcp_servers:2}}));
  await tick();
  assert.equal(h.element('setup-summary').textContent,'Approved');
  assert.equal(h.element('first-task').hidden,false);
  assert.equal(h.element('setup-banner').hidden,true);
  assert.equal(h.element('config-policy').textContent,'dangerous');
  assert.match(h.element('policy-note').textContent,/outside the workspace/);
  assert.equal(h.element('config-mcp').textContent,'2 servers');
  await h.element('copy-first-task').handlers.click();
  h.poll(); h.requests.at(-1).resolve(response(status)); await tick();
  assert.equal(h.element('config-agent').textContent, 'Not approved');
  assert.equal(h.element('first-task').hidden,true);
  assert.equal(h.element('setup-banner').hidden,false);
});

test('a wrong owner token gets a message that says what to do', async()=>{
  const h=harness({defer:['/api/login']});
  h.element('token').value='  wrong-token  ';  // spaces are part of an owner token
  const login=h.element('login-form').handlers.submit({preventDefault(){},submitter:{disabled:false}});
  await tick();
  const sent=h.calls.find(call=>call.url==='/api/login');
  assert.equal(JSON.parse(sent.options.body).token,'  wrong-token  ');
  h.pending[0].resolve({ok:false,status:401,json:async()=>({error:'unauthorized',message:'Invalid owner token'})});
  await login;
  assert.match(h.element('login-error').textContent,/BRIDGE_OWNER_TOKEN/);
});

test('the redesigned page keeps settings collapsed and has no tiny text', () => {
  const css=fs.readFileSync(path.join(__dirname,'../src/desktop_bridge/static/style.css'),'utf8')
    +fs.readFileSync(path.join(__dirname,'../src/desktop_bridge/static/tokens.css'),'utf8');
  for (const match of css.matchAll(/font-size:\s*(\d+(?:\.\d+)?)px/g)) assert.ok(Number(match[1])>=12, `font-size ${match[1]}px is below 12px`);
  assert.doesNotMatch(html,/fonts\.googleapis|cdn\./i);
  assert.match(html,/id="revoke-dialog"/);
  assert.doesNotMatch(html,/<details[^>]*\sopen[\s>]/);
});

test('storage-free setup choices still work, and public-HTTPS detection rejects private literals', async()=>{
  const h=harness();
  const verdict=url=>h.run(`isPublicHttps(${JSON.stringify(url)})`);
  for (const bad of ['https://192.168.1.20/mcp','https://10.0.0.5/mcp','https://172.20.1.1/mcp','https://169.254.1.1/mcp','https://127.0.0.1/mcp','https://[::1]/mcp','https://localhost/mcp','https://nas.local/mcp','https://myhost/mcp','http://computer.example/mcp','https://[fd00::1]/mcp','https://198.51.100.1/mcp','https://203.0.113.9/mcp','https://192.0.2.1/mcp','https://198.18.0.1/mcp','https://240.0.0.1/mcp','https://224.0.0.1/mcp','https://192.88.99.1/mcp','https://[2001:db8::1]/mcp','https://[ff02::1]/mcp','https://[fe80::1]/mcp','https://[::ffff:10.0.0.1]/mcp'])
    assert.equal(verdict(bad),false,bad);
  for (const good of ['https://computer.example/mcp','https://abc.trycloudflare.com/mcp','https://8.8.8.8/mcp','https://198.51.101.1/mcp','https://[2606:4700::1111]/mcp']) assert.equal(verdict(good),true,good);
  await h.open();
  h.element('setup-dismiss').handlers.click();
  assert.equal(h.element('setup-banner').hidden,true);
  h.poll(); h.requests.at(-1).resolve(response(status)); await tick();
  assert.equal(h.element('setup-banner').hidden,true);
  h.element('client-hosted').handlers.click();
  h.poll(); h.requests.at(-1).resolve(response(status)); await tick();
  assert.equal(h.element('client-hosted').attrs['aria-pressed'],'true');
});

test('only the newest file list response updates the page', async()=>{
  const files=[];
  const h=harness({defer:['/api/artifacts']});
  await h.open();
  const list=names=>({ok:true,json:async()=>({files:names.map(path=>({path,bytes:1}))})});
  h.pending.shift().resolve(list([])); await tick();  // the background count after sign-in
  h.run("files()"); h.run("files({auto:true})");
  assert.equal(h.pending.length,2);
  h.pending[1].resolve(list(['new.txt','b.txt'])); await tick();
  h.pending[0].resolve(list(['old.txt'])); await tick();
  assert.equal(h.element('file-count').textContent,'2');
});

test('the HTTPS step offers a copyable installer command for the chosen remote option', async()=>{
  const h=harness();
  await h.open({...status, remote:{mode:'local', public_url:'http://localhost:8080', https:false, temporary:false}});
  h.element('client-hosted').handlers.click();
  assert.equal(h.element('remote-open').hidden,false);
  assert.equal(h.element('remote-command').textContent,'curl -fsSL https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.sh | sh -s -- --remote cloudflare-quick');
  assert.match(h.element('remote-note').textContent,/address changes/);
  h.element('remote-platform-toggle').handlers.click();
  assert.match(h.element('remote-command').textContent,/^& \(\[scriptblock\]::Create\(\(irm https:\/\/raw\.githubusercontent\.com\/connbot\/desktop-bridge\/main\/install\.ps1\)\)\) -Remote cloudflare-quick$/);
  assert.equal(h.element('remote-platform').textContent,'Windows PowerShell');
  assert.doesNotMatch(h.element('remote-command').textContent,/TOKEN|AUTHKEY/);
});

test('the picker follows the configured remote mode and the temporary address is called out', async()=>{
  const h=harness();
  await h.open({...status, mcp_url:'https://bright-cat.trycloudflare.com/mcp', remote:{mode:'cloudflare-quick', https:true, temporary:true}});
  assert.equal(h.element('remote-test').hidden,false);
  assert.equal(h.element('setup-summary').textContent,'HTTPS');
  assert.equal(h.element('remote-open').hidden,false);
  assert.equal(h.element('remote-action').textContent,'Change connector');
  assert.equal(h.element('config-agent').textContent,'Not approved');
  assert.match(h.element('address-detail').textContent,/temporary address/);
  const h2=harness();
  await h2.open({...status, remote:{mode:'frp', https:false}});
  assert.equal(h2.element('copy-remote').disabled,true);
  h2.element('remote-domain').value='https://agent.acme.org/';
  h2.element('remote-domain').handlers.input();
  assert.match(h2.element('remote-command').textContent,/--remote frp --public-url https:\/\/agent\.acme\.org$/);
  assert.match(h2.element('remote-guide').href,/frp-china\.zh-CN\.md$/);
});

test('checking remote access posts with CSRF and renders each result as text', async()=>{
  const h=harness({defer:['/api/remote-check']});
  await h.open({...status, remote:{mode:'local'}});
  const click=h.element('remote-check').handlers.click();
  assert.equal(h.element('remote-check').disabled,true);
  const call=h.calls.find(c=>c.url==='/api/remote-check');
  assert.equal(call.options.method,'POST');
  assert.equal(call.options.headers['X-CSRF-Token'],'test-only');
  h.pending[0].resolve(response({url:'https://a.example', ok:false, checks:[
    {status:'OK', name:'HTTPS', message:'<b>fine</b>'},
    {status:'FAIL', name:'MCP endpoint', message:'Blocked by a login wall.'},
  ]}));
  await click;
  assert.equal(h.element('remote-check').disabled,false);
  assert.equal(h.element('remote-results').hidden,false);
  assert.match(h.element('remote-check-summary').textContent,/fix “MCP endpoint” first/);
});

test('a failed remote check shows the error and re-enables the button', async()=>{
  const h=harness();
  await h.open({...status, remote:{mode:'local'}});
  await h.element('remote-check').handlers.click();
  assert.equal(h.element('remote-check').disabled,false);
  assert.equal(h.element('remote-results').hidden,true);
  assert.notEqual(h.element('remote-check-summary').textContent,'');
});

test('a remote check still in flight after sign-out cannot update the next session', async()=>{
  const h=harness({defer:['/api/remote-check']});
  await h.open({...status, remote:{mode:'local'}});
  const click=h.element('remote-check').handlers.click();
  assert.equal(h.element('remote-check-summary').textContent,'Checking HTTPS and MCP from the host…');
  h.run('loginView()');
  assert.equal(h.element('remote-check-summary').textContent,'');
  assert.equal(h.element('remote-results').hidden,true);
  assert.equal(h.element('remote-check').disabled,false);
  h.run('refresh()');
  h.requests.at(-1).resolve(response(status));
  await tick();
  assert.equal(h.element('workspace').hidden,false);
  assert.equal(h.element('remote-check-summary').textContent,'');
  h.pending[0].resolve(response({url:'https://stale.example', ok:true, checks:[
    {status:'OK', name:'HTTPS', message:'fine'},
  ]}));
  await click;
  assert.equal(h.element('remote-check-summary').textContent,'');
  assert.equal(h.element('remote-results').hidden,true);
});

test('commands target the recorded installation directory, quoted, per platform', async()=>{
  const h=harness();
  await h.open({...status, remote:{mode:'local', install_dir:'/srv/agent computer'}});
  assert.match(h.element('remote-command').textContent,/--remote cloudflare-quick --dir '\/srv\/agent computer'$/);
  assert.doesNotMatch(h.element('remote-location').textContent,/from the folder/);
  h.element('remote-platform-toggle').handlers.click();
  assert.doesNotMatch(h.element('remote-command').textContent,/-Dir/);  // a Linux path is not a Windows one
  const w=harness();
  await w.open({...status, remote:{mode:'local', install_dir:'C:\\Users\\tom\\agent-computer'}});
  assert.equal(w.element('remote-platform').textContent,'Windows PowerShell');
  assert.match(w.element('remote-command').textContent,/-Remote cloudflare-quick -Dir 'C:\\Users\\tom\\agent-computer'$/);
  const unknown=harness();
  await unknown.open({...status, remote:{mode:'local', install_dir:"/tmp/it's"}});
  assert.doesNotMatch(unknown.element('remote-command').textContent,/--dir/);
  assert.match(unknown.element('remote-location').textContent,/from the folder/);
});

test('a LAN endpoint stays available locally but is not offered to hosted agents', async()=>{
  const h=harness(), url='https://office.lan/mcp';
  h.run("location.origin='https://office.lan'");
  await h.open({...status,mcp_url:url});
  assert.equal(h.element('mcp-url').value,url);
  assert.equal(h.element('endpoint-panel').hidden,false);
  assert.equal(h.element('client-choice').hidden,false);
  h.element('client-hosted').handlers.click();
  assert.equal(h.element('endpoint-panel').hidden,true);
  assert.equal(h.element('remote-test').hidden,true);
  assert.equal(h.element('remote-open').hidden,false);
});

test('only valid hostnames unlock the host installer; changing input clears feedback', async()=>{
  const h=harness(); await h.open();
  const field=h.element('remote-domain'), command=h.element('remote-command');
  for (const mode of ['cloudflare','https','frp']) {
    h.run(`chooseRemote('${mode}')`);
    for (const name of ['', 'localhost', '10.0.0.2', 'private.local', 'host.internal', 'foo.localhost',
      'host.lan', 'https://Lab.Host.LAN/', 'agent..org', 'host-.net', 'host.a',
      'https://user:pass@acme.org', 'acme.org:1234', 'acme.org/path', 'a.org?x=1', 'a.org\nsecond', 'a.org; extra']) {
      field.value=name; field.handlers.input();
      assert.equal(command.textContent,'',name);
      assert.equal(h.element('copy-remote').disabled,true);
    }
    field.value=' HTTPS://HOST.Acme.ORG/ '; field.handlers.input();
    assert.equal(h.element('copy-remote').disabled,false);
    assert.match(command.textContent,mode==='https' ? /--domain host\.acme\.org/ : /--public-url https:\/\/host\.acme\.org/);
    h.element('remote-copy-feedback').textContent='Copied';
    field.value=''; field.handlers.input();
    assert.equal(h.element('remote-copy-feedback').textContent,'');
    assert.equal(command.hidden,true);
  }
});

test('download-only mode targets just one declared connector, without setup or secrets', async()=>{
  const h=harness();
  await h.open({...status, remote:{mode:'local',install_dir:'/srv/test folder'}});
  const services={'cloudflare-quick':'tunnel-quick', cloudflare:'tunnel-cloudflare', tailscale:'tunnel-tailscale', https:'https', frp:'tunnel-frp'};
  const compose=fs.readFileSync(path.join(__dirname, '../compose.yaml'),'utf8');
  h.element('remote-download').handlers.click();
  for (const [mode,service] of Object.entries(services)) {
    h.run(`chooseRemote('${mode}')`);
    assert.equal(h.element('remote-command').textContent,
      `docker compose -f '/srv/test folder/compose.yaml' --profile ${mode} pull ${service}`);
    assert.ok(compose.includes(`  ${service}:\n    profiles: ["${mode}"]`));
    assert.equal(h.element('domain-field').hidden,true);
  }
  h.element('remote-install').handlers.click();
  assert.equal(h.element('copy-remote').disabled,true);
  assert.ok(h.calls.every(c=>!c.options?.method || c.options.method==='GET'));
});

test('file links respect the viewer limit and encode paths without changing the filename', async()=>{
  const h=harness(); await h.open();
  const link=h.run("fileLink({path:'notes/one #1.txt',bytes:20971520})");
  assert.equal(link.href,'/api/artifacts/notes/one%20%231.txt');
  assert.equal(link.download,'one #1.txt');
  assert.match(h.run("fileLink({path:'big.dat',bytes:20971521})").textContent,/Over 20 MiB/);
});

test('a disabled memory provider needs no repeating API calls', async()=>{
  const h=harness(); await h.open();
  h.element('personal-settings').open=true;
  h.element('personal-settings').handlers.toggle();
  h.poll(); h.requests.at(-1).resolve(response(status)); await tick();
  assert.equal(h.element('context-provider').textContent,'Optional memory · off');
  assert.equal(h.element('memory-guide').hidden,false);
  assert.equal(h.element('personal-workspace').dataset.ready,'false');
  assert.equal(h.element('edit-profile').disabled,true);
  assert.equal(h.element('new-task').disabled,true);
  assert.ok(!h.calls.some(c=>c.url==='/api/personal'));
});
