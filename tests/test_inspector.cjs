const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync(require('node:path').resolve(__dirname,'../streamdeck/com.local.clientclock.sdPlugin/inspector.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const registration='property-inspector-registration';
const keyContext='different-action-key-context';
const action='com.local.clientclock.timer';
const elements={};
for(const id of ['token','port','client','label','status','load','clientFields','connectionDetails'])elements[id]={value:id==='port'?'47831':'',textContent:'',disabled:false,style:{},options:[],addEventListener(event,fn){this[event]=fn;},replaceChildren(...children){this.options=children;},add(option){this.options.push(option);}};
let socket, timer, persisted;
class MockSocket{
 constructor(){socket=this;this.readyState=0;this.messages=[];}
 send(raw){
  const message=JSON.parse(raw);this.messages.push(message);
  if(message.event==='registerPropertyInspector'){assert.equal(message.uuid,registration);return;}
  // Actual Stream Deck rejects both commands if actionInfo.context is used.
  assert.equal(message.context,registration,'PI commands must use the registration UUID');
  assert.equal(message.action,action,'PI commands identify the manifest action');
  if(message.event==='setSettings')persisted=message.payload;
 }
}
const context={document:{getElementById:id=>elements[id]},window:{},WebSocket:MockSocket,
 Option:function(text,value){this.text=text;this.value=value;},setTimeout:fn=>{timer=fn;return 1;},clearTimeout:()=>{timer=null;}};
vm.createContext(context);vm.runInContext(script,context);
context.window.connectElgatoStreamDeckSocket('12345',registration,'registerPropertyInspector','{}',JSON.stringify({context:keyContext,action,payload:{settings:{}}}));
socket.readyState=1;socket.onopen();
elements.token.value='a'.repeat(64);elements.load.onclick();
assert.equal(elements.status.textContent,'Connecting…');
assert.equal(elements.load.disabled,true);
assert.equal(persisted.token,undefined,'Pairing codes must not be saved per button');
assert.equal(socket.messages.at(-1).payload.settings.token,'a'.repeat(64));
assert.equal(socket.messages.at(-1).event,'sendToPlugin');
socket.onmessage({data:JSON.stringify({event:'sendToPropertyInspector',context:keyContext,payload:{clients:[{id:1,name:'Acme'},{id:2,name:'Admin'}],connection:{token:'a'.repeat(64),port:47831}}})});
assert.equal(elements.client.options.length,3);
assert.equal(elements.client.options[1].text,'Acme');
assert.equal(elements.load.disabled,false);
assert.equal(timer,null);
assert.equal(elements.connectionDetails.open,false);
elements.client.value='2';elements.client.change();assert.equal(persisted.clientId,'2');
elements.load.onclick();timer();assert.match(elements.status.textContent,/No reply/);assert.equal(elements.load.disabled,false);
elements.token.value='bad';elements.load.onclick();assert.match(elements.status.textContent,/Paste the connection code/);
socket.readyState=3;socket.onclose();assert.match(elements.status.textContent,/disconnected/);assert.equal(elements.load.disabled,true);
console.log('PASS: settings-panel routing, client list, shared connection display, per-button credential exclusion, and visible errors.');

