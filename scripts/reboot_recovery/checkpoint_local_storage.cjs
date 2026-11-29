const fs=require('node:fs');
(async()=>{
 const version=await(await fetch('http://127.0.0.1:9223/json/version')).json();const ws=new WebSocket(version.webSocketDebuggerUrl);let seq=0;const pending=new Map();
 ws.addEventListener('message',e=>{const m=JSON.parse(e.data),p=pending.get(m.id);if(p){pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(new Error('CDP command failed')):p.resolve(m.result);}});
 await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',()=>reject(new Error('CDP unavailable')),{once:true});});
 const send=(method,params={},sessionId)=>new Promise((resolve,reject)=>{const id=++seq,timer=setTimeout(()=>{pending.delete(id);reject(new Error('timeout'));},10000);pending.set(id,{resolve,reject,timer});ws.send(JSON.stringify({id,method,params,...(sessionId?{sessionId}: {})}));});
 const path=require('node:path');const folder=path.join(process.cwd(),'.private','reboot-recovery-20261102');const file=path.join(folder,'state-0.json');const state=JSON.parse(fs.readFileSync(file,'utf8'));const origins=new Map((state.origins||[]).map(x=>[x.origin,x]));
 const {targetInfos}=await send('Target.getTargets');let localStorageOrigins=0,indexedDatabases=0,failed=0;const seen=new Set();
 for(const t of targetInfos){if(t.type!=='page'||!/^https?:/.test(t.url))continue;let origin;try{origin=new URL(t.url).origin;}catch{continue;}if(seen.has(origin))continue;seen.add(origin);let sessionId;
  try{({sessionId}=await send('Target.attachToTarget',{targetId:t.targetId,flatten:true}));const result=await send('DOMStorage.getDOMStorageItems',{storageId:{securityOrigin:origin,isLocalStorage:true}},sessionId);const values=(result.entries||[]).map(([name,value])=>({name,value}));origins.set(origin,{...(origins.get(origin)||{}),origin,localStorage:values});localStorageOrigins++;try{const dbs=await send('IndexedDB.requestDatabaseNames',{securityOrigin:origin},sessionId);indexedDatabases+=(dbs.databaseNames||[]).length;}catch{}}
  catch{failed++;}finally{if(sessionId)try{await send('Target.detachFromTarget',{sessionId});}catch{}}
 }
 state.origins=[...origins.values()];fs.writeFileSync(file,JSON.stringify(state),{mode:0o600});const result={local_storage_origins_checkpointed:localStorageOrigins,indexed_databases_detected:indexedDatabases,origins_unavailable:failed};fs.writeFileSync(path.join(process.cwd(),'.private','reboot-recovery-20261102','status','storage-checkpoint-status.json'),JSON.stringify(result));console.log(JSON.stringify(result));ws.close();
})().catch(()=>{console.log(JSON.stringify({ok:false,reason:'bounded browser collection failed'}));process.exitCode=1;});
