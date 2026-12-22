'use strict';
const WebSocket = require('ws');
const http = require('node:http');
const args = {};
for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i]] = process.argv[i+1];
const contexts = new Map();
let socket;
let globalSettings = {};
let globalsLoaded = false;
let chain = Promise.resolve();
const enqueue = task => { chain = chain.then(task).catch(() => {}); return chain; };

function connectionFor(settings = {}) {
  return globalSettings.connection?.token ? globalSettings.connection : settings;
}

function rememberConnection(settings) {
  globalSettings = {...globalSettings, connection:{token:settings.token, port:Number(settings.port || 47831)}};
  send('setGlobalSettings', args['-pluginUUID'], globalSettings);
}

async function migrateLegacyConnection() {
  if (!globalsLoaded || globalSettings.connection?.token) return;
  for (const {settings} of contexts.values()) {
    if (!settings.token) continue;
    try { await request(settings, 'state'); rememberConnection(settings); return; }
    catch { /* Try another existing button, or let the user pair once. */ }
  }
}

function send(event, context, payload, action) {
  if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({event, context, ...(payload ? {payload} : {}), ...(action ? {action} : {})}));
}

function request(settings, endpoint, body) {
  return new Promise((resolve, reject) => {
    const port = Number(settings.port || 47831);
    if (!Number.isInteger(port) || port < 1024 || port > 65535) return reject(Error('Invalid local port.'));
    if (!/^[a-f0-9]{64}$/.test(settings.token || '')) return reject(Error('Paste the connection code from ClientClock.'));
    const data = body === undefined ? null : JSON.stringify(body);
    const req = http.request({hostname: '127.0.0.1', port, path: '/v1/'+endpoint, method: data ? 'POST' : 'GET',
      headers: {Authorization: 'Bearer '+settings.token, ...(data ? {'Content-Type':'application/json', 'Content-Length':Buffer.byteLength(data)} : {})}}, res => {
      let raw = '';
      res.on('data', chunk => { raw += chunk; if (raw.length > 1000000) req.destroy(Error('Response too large.')); });
      res.on('end', () => {
        try { const result = JSON.parse(raw); if (res.statusCode !== 200) reject(Error(result.error || 'Connection failed.')); else resolve(result); }
        catch { reject(Error('Unexpected response.')); }
      });
    });
    req.setTimeout(1800, () => req.destroy(Error('Open ClientClock to connect.')));
    req.on('error', e => reject(Error(e.code === 'ECONNREFUSED' ? 'Open ClientClock to connect.' : e.message)));
    req.end(data);
  });
}

function elapsed(seconds) {
  seconds = Math.max(0, Math.floor(seconds));
  return [Math.floor(seconds/3600), Math.floor(seconds/60)%60, seconds%60].map(n=>String(n).padStart(2,'0')).join(':');
}

async function renderAll() {
  const cache = new Map();
  for (const [context, item] of contexts) {
    const s = item.settings;
    const connection = connectionFor(s);
    const group = `${connection.port || 47831}:${connection.token || ''}`;
    if (!cache.has(group)) {
      try { cache.set(group, await request(connectionFor(s), 'state')); }
      catch (error) { cache.set(group, {error: error.message}); }
    }
    const state = cache.get(group);
    let title, running = false;
    if (state.error) title = connectionFor(s).token ? 'Open\nClientClock' : 'Pair in\nsettings';
    else if (item.action.endsWith('.stop')) title = state.active ? 'STOP\n'+elapsed(state.now-state.active.start) : 'All\nstopped';
    else {
      const client = state.clients.find(c => c.id === Number(s.clientId));
      running = !!client && state.active?.client_id === client.id;
      title = client ? (s.label || client.name).slice(0, 28)+'\n'+(running ? elapsed(state.now-state.active.start) : 'START') : 'Choose\nclient';
    }
    const label = JSON.stringify([title, running]);
    if (label !== item.last) {
      send('setTitle', context, {title, target: 0});
      send('setState', context, {state: running ? 1 : 0});
      item.last = label;
    }
  }
}

async function receive(message) {
  const {event, context, action, payload = {}} = message;
  if (event === 'didReceiveGlobalSettings') {
    globalSettings = payload.settings || {};
    globalsLoaded = true;
    await migrateLegacyConnection();
    await renderAll();
  } else if (event === 'willAppear' || event === 'didReceiveSettings') {
    contexts.set(context, {action, settings: payload.settings || {}});
    await migrateLegacyConnection();
    await renderAll();
  } else if (event === 'willDisappear') contexts.delete(context);
  else if (event === 'keyDown') {
    const item = contexts.get(context) || {action, settings:payload.settings || {}};
    try {
      if (action.endsWith('.stop')) await request(connectionFor(item.settings), 'stop', {});
      else await request(connectionFor(item.settings), 'toggle', {client_id:Number(item.settings.clientId)});
      await renderAll();
    } catch {
      send('showAlert', context);
    }
  } else if (event === 'sendToPlugin') {
    try {
      const provided = payload.settings || {};
      const connection = provided.token ? provided : connectionFor(contexts.get(context)?.settings);
      const state = await request(connection, 'state');
      // Validate before saving, so a mistyped code cannot break other buttons.
      if (provided.token || !globalSettings.connection?.token) rememberConnection(connection);
      send('sendToPropertyInspector', context, {clients:state.clients, connection:globalSettings.connection}, action);
      await renderAll();
    } catch (error) { send('sendToPropertyInspector', context, {error:error.message}, action); }
  }
}

function connect() {
  socket = new WebSocket('ws://127.0.0.1:'+args['-port']);
  socket.on('open', () => {
    socket.send(JSON.stringify({event:args['-registerEvent'], uuid:args['-pluginUUID']}));
    send('getGlobalSettings', args['-pluginUUID']);
  });
  socket.on('message', data => {
    try { const message = JSON.parse(data); enqueue(() => receive(message)); } catch {}
  });
  socket.on('error', () => {});
  socket.on('close', () => process.exit(0));
}
if (require.main === module) {
  connect();
  // One serialized poll cycle prevents stale responses from undoing key presses.
  async function poll() {
    await enqueue(renderAll);
    setTimeout(poll, 1000);
  }
  setTimeout(poll, 1000);
}
module.exports = {elapsed, request, receive, contexts, renderAll, setSocket: value => {socket=value;}};
