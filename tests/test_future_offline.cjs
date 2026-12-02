const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const root=path.resolve(__dirname,'..');
const name='verified_schedule_2026_12_2027_01.json';
const original=fs.readFileSync(path.join(root,name),'utf8');
const parsed=JSON.parse(original);
async function main(){
  const handlers={};let mode='online';const stored=new Map();
  const cache={
    put:async(key,response)=>stored.set(String(key),await response.text()),
    addAll:async()=>{}
  };
  const ctx={
    URL,Response,console,AbortController,setTimeout,clearTimeout,
    self:{location:{origin:'https://calendar.example'},
      addEventListener:(type,listener)=>{handlers[type]=listener;},
      clients:{claim:async()=>{}},skipWaiting:()=>{}},
    caches:{open:async()=>cache,match:async key=>stored.has(String(key))
      ?new Response(stored.get(String(key)),{status:200}):null,
      keys:async()=>[],delete:async()=>true},
    fetch:async()=>{
      if(mode==='offline')throw new Error('offline');
      if(mode==='invalid'){
        const changed={...parsed,source_pdf_sha256:'wrong'};
        return new Response(JSON.stringify(changed),{status:200});
      }
      if(mode==='missing'){
        return new Response('[]',{status:200});
      }
      return new Response(original,{status:200});
    }
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(root,'sw.js'),'utf8'),ctx);
  const dispatch=async()=>{
    let pending;
    handlers.fetch({request:{method:'GET',url:'https://calendar.example/'+name+'?ts='+Date.now()},
      respondWith:p=>pending=p});
    assert.ok(pending);
    return pending;
  };
  let r=await dispatch();
  assert.equal(r.status,200);
  assert.equal(r.headers.get('X-Forum-Future-Cache'),null);
  assert.equal((await r.json()).events.length,45);
  assert.ok(stored.has('./'+name));
  mode='offline';r=await dispatch();
  assert.equal(r.status,200);
  assert.equal(r.headers.get('X-Forum-Future-Cache'),'stale');
  assert.equal((await r.json()).events.length,45);
  mode='invalid';r=await dispatch();
  assert.equal(r.headers.get('X-Forum-Future-Cache'),'stale');
  assert.equal((await r.json()).source_pdf_sha256,parsed.source_pdf_sha256);
  mode='missing';r=await dispatch();
  assert.equal((await r.json()).events.length,45);
  assert.equal(JSON.parse(stored.get('./'+name)).events.length,45);
  stored.clear();
  mode='offline';
  await assert.rejects(dispatch(),/offline/);
  console.log('PASS: next-period 45 approved rows survive offline and invalid responses');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
