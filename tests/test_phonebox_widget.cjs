const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.resolve(__dirname, '../phonebox/ClientClock.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
let now = 10000, tick, receive;
const calls = [];
class Element {
  constructor() { this.children = []; this.dataset = {}; this.listeners = {}; this.textContent = ''; this.classes = new Set(); this.classList = {toggle:(key, on) => on ? this.classes.add(key) : this.classes.delete(key)}; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  addEventListener(event, callback) { this.listeners[event] = callback; }
  setAttribute(key, value) { this[key] = value; }
  get lastElementChild() { return this.children.at(-1); }
  click() { if (!this.disabled) this.listeners.click(); }
}
const ids = Object.fromEntries(['status','activeName','clock','stop','show','clients','empty'].map(id => [id, new Element()]));
const phonebox = {data:{}, on:(kind, fn) => { assert.equal(kind, 'push'); receive = fn; }, run:(...args) => calls.push(args)};
vm.runInNewContext(script, {window:{phonebox}, document:{getElementById:id => ids[id], createElement:() => new Element()}, performance:{now:() => now}, setInterval:fn => tick = fn});
const state = {schema:1, online:true, sent_at:1, now:110, clients:[{id:1,name:'Acme'},{id:2,name:'<img src=x onerror=alert(1)>'}], active:null};
function push() { receive({clientclock:{data:JSON.parse(JSON.stringify(state)), at:now}}); }
push();
assert.equal(ids.clients.children.length, 2);
assert.equal(ids.clients.children[1].children[0].textContent, state.clients[1].name, 'names render as plain text');
assert.equal(ids.stop.disabled, true);
ids.clients.children[0].click();
ids.clients.children[0].click();
assert.equal(calls.length, 1, 'rapid duplicate press ignored');
assert.equal(JSON.stringify(calls[0]), JSON.stringify(['clientclock-toggle', 1]));
assert.equal(ids.clock.textContent, '00:00:00', 'no optimistic timer');
state.active = {id:1, client_id:1, start:100}; state.sent_at++; push();
assert.equal(ids.clock.textContent, '00:00:10');
assert.equal(ids.clients.children[0]['aria-pressed'], 'true');
now += 1000; tick(); assert.equal(ids.clock.textContent, '00:00:11');
ids.clients.children[1].click();
state.active = {id:2, client_id:2, start:110}; state.sent_at++; push();
assert.equal(ids.activeName.textContent, state.clients[1].name);
ids.clients.children[1].click();
assert.equal(JSON.stringify(calls.at(-1)), JSON.stringify(['clientclock-toggle', 2]));
state.active = null; state.sent_at++; push();
ids.clients.children[0].click();
state.active = {id:3, client_id:1, start:110}; state.sent_at++; push();
ids.stop.click();
assert.equal(JSON.stringify(calls.at(-1)), JSON.stringify(['clientclock-stop']));
state.active = null; state.sent_at++; push();
ids.show.click(); assert.equal(JSON.stringify(calls.at(-1)), JSON.stringify(['clientclock-show']));
ids.clients.children[0].click();
now += 5100; tick();
assert.match(ids.status.textContent, /No timer change confirmed/);
now += 3000; tick();
assert.equal(ids.clients.children[0].disabled, true, 'stale state disables actions');
assert.match(ids.status.textContent, /Disconnected/);
push(); tick();
assert.equal(ids.clients.children[0].disabled, true, 'same old push does not renew freshness');
state.sent_at++; push();
assert.equal(ids.clients.children[0].disabled, false);
receive({}); assert.equal(ids.clients.children.length, 0);
// A native PhoneBox plugin deliberately has no run API; do not imply controls work there.
vm.runInNewContext(script, {window:{phonebox:{on:(kind, fn) => receive = fn, data:{}}}, document:{getElementById:id => ids[id], createElement:() => new Element()}, performance:{now:() => now}, setInterval:fn => tick = fn});
state.sent_at++; push();
assert.equal(ids.clients.children[0].disabled, true);
assert.match(ids.status.textContent, /plugin widgets cannot control timers/);
console.log('PASS: PhoneBox widget client loading, safe text, confirmed timer, start/switch/toggle/stop/show, duplicate press protection, timeout and stale state.');
