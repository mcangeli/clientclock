const assert = require('node:assert/strict');
const http = require('node:http');
const {spawn} = require('node:child_process');
const path = require('node:path');
const {WebSocketServer} = require('../streamdeck/com.local.clientclock.sdPlugin/node_modules/ws');
const pluginPath=path.resolve(__dirname,'../streamdeck/com.local.clientclock.sdPlugin/plugin.js');
const token='a'.repeat(64);
let active=null, socket, child;
const messages=[];
const errors=[];
const clients=[{id:1,name:'Acme'},{id:2,name:'Admin'}];
const api=http.createServer((req,res)=>{
 if(req.headers.authorization!=='Bearer '+token){res.writeHead(403);res.end(JSON.stringify({error:'Invalid code'}));return;}
 let raw='';req.on('data',chunk=>raw+=chunk);req.on('end',()=>{
  if(req.url==='/v1/toggle'){const id=JSON.parse(raw).client_id;active=active?.client_id===id?null:{client_id:id,start:100};}
  if(req.url==='/v1/stop')active=null;
  res.setHeader('Content-Type','application/json');res.end(JSON.stringify({clients,active,now:110}));
 });
});
const ws=new WebSocketServer({port:0,host:'127.0.0.1'});
async function until(predicate,label){const deadline=Date.now()+5000;while(!predicate()){if(Date.now()>deadline)throw Error('Timed out: '+label);await new Promise(r=>setTimeout(r,20));}}
function emit(event,context='one',payload={},action='com.local.clientclock.timer'){socket.send(JSON.stringify({event,context,payload,action}));}
(async()=>{
 await new Promise(r=>api.listen(0,'127.0.0.1',r));
 await new Promise(r=>ws.address()?r():ws.once('listening',r));
 ws.on('connection',connection=>{socket=connection;connection.on('message',data=>messages.push(JSON.parse(data)));});
 child=spawn(process.execPath,[pluginPath,'-port',String(ws.address().port),'-pluginUUID','test-plugin','-registerEvent','registerPlugin'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
 child.stderr.on('data',d=>errors.push(String(d)));
 await until(()=>messages.some(m=>m.event==='registerPlugin'&&m.uuid==='test-plugin'),'plugin registration');
 await until(()=>messages.some(m=>m.event==='getGlobalSettings'&&m.context==='test-plugin'),'shared settings requested');
 emit('didReceiveGlobalSettings','test-plugin',{settings:{}});
 const settings={token,port:api.address().port,clientId:1};
 emit('willAppear','one',{settings});
 await until(()=>messages.some(m=>m.context==='one'&&m.payload?.title==='Acme\nSTART'),'idle title');
 await until(()=>messages.some(m=>m.event==='setGlobalSettings'&&m.payload.connection?.token===token),'legacy connection migrated');
 emit('keyDown','one',{settings});
 await until(()=>messages.some(m=>m.context==='one'&&m.payload?.title==='Acme\n00:00:10'),'running elapsed title');
 assert.equal(active.client_id,1);
 emit('willAppear','two',{settings:{clientId:2}});
 await until(()=>messages.some(m=>m.context==='two'&&m.payload?.title==='Admin\nSTART'),'second button');
 emit('keyDown','two',{settings:{clientId:2}});
 await until(()=>active?.client_id===2,'switch client');
 await until(()=>messages.filter(m=>m.context==='one'&&m.payload?.title==='Acme\nSTART').length===2,'old button stopped');
 emit('sendToPlugin','two',{settings:{}});
 await until(()=>messages.some(m=>m.event==='sendToPropertyInspector'&&m.payload.clients?.length===2),'client dropdown bridge');
 emit('keyDown','two',{settings:{...settings,clientId:2}});
 await until(()=>active===null,'toggle stop');
 emit('willAppear','stop',{settings:{}},'com.local.clientclock.stop');
 emit('keyDown','one',{settings});
 await until(()=>active?.client_id===1,'restart client');
 emit('keyDown','stop',{settings},'com.local.clientclock.stop');
 await until(()=>active===null,'dedicated stop');
 emit('sendToPlugin','one',{settings:{...settings,token:'bad'}});
 await until(()=>messages.some(m=>m.event==='sendToPropertyInspector'&&m.payload.error),'invalid pairing message');
 emit('keyDown','two',{settings:{clientId:2}});
 await until(()=>active?.client_id===2,'bad code did not overwrite working shared pairing');
 assert.equal(errors.join(''),'');
 console.log('PASS: real plugin process registered, rendered keys, switched clients, toggled off, stopped, populated settings, and handled bad pairing.');
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{child?.kill();ws.close();api.close();});

