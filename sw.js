const CACHE='forum-calendar-v9-3-7-r12';
const AUTO_DATA='./events.json';
const POLICY_DATA='./event-policy.json';
const MANUAL_DATA='./manual_events.json';
const VERIFIED_DATA='./verified_schedule.json';
const FUTURE_DATA='./verified_schedule_2026_12_2027_01.json';
const FUTURE_SHA='42bbd47077a27dd8cc51b12c0cd7012dd83723e20b4dae3d3dd5fbff0f66b1a1';
const FUTURE_URL='https://www.city.inazawa.aichi.jp/ica/cmsfiles/contents/0000004/4875/event2612-2701.pdf';
const VERIFIED_SHA='78814855cb140f4d5fda740966838e5854dcb23212bbd838f3a0463e86c56e1b';
const STATIC=['./','./index.html','./manifest.json','./icon-180.png','./icon-192.png','./icon-512.png','./manual-events.js','./verified-schedule.js','./verified-future-schedule.js','./manual-events.js?v=937-r12','./verified-schedule.js?v=937-r12','./verified-future-schedule.js?v=937-r12'];
const OVERLAY_INTEGRITY={"./manual-events.js?v=937-r12":"sha256-z3jbyJZeXudAU/W6c5CG2VJkzVPf70vLih+4gMP5bXk=","./verified-schedule.js?v=937-r12":"sha256-7sm/5KV8VUHcHvtr9/dkOJSNnjTPcDIML/hbFHh64KQ=","./verified-future-schedule.js?v=937-r12":"sha256-jPAjUAxkM6LHCfUYb29egwWNlZP7h6bbTJC7RaeS9eM="};
const PRECACHE_DATA=[AUTO_DATA,POLICY_DATA,MANUAL_DATA,VERIFIED_DATA,FUTURE_DATA];
const DATA_PATHS=['/update-meta.json'];

const validDate=value=>{
  if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value))return false;
  const date=new Date(value+'T00:00:00Z');
  return !Number.isNaN(date.getTime())&&date.toISOString().slice(0,10)===value;
};
// BEGIN SOURCE GUARDS V1 (identical in page, worker and manual overlay)
const validHttpsUrl=value=>{
  if(typeof value!=='string'||value!==value.trim()||!/^https:\/\//i.test(value)||/[\u0000-\u001f\u007f\\]/.test(value))return false;
  try{const u=new URL(value);return u.protocol==='https:'&&Boolean(u.hostname)&&!u.username&&!u.password&&!u.port;}
  catch(_){return false;}
};
const canonicalPolicy=value=>value===null||typeof value!=='object'?JSON.stringify(value):
  Array.isArray(value)?'['+value.map(canonicalPolicy).join(',')+']':
  '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonicalPolicy(value[key])).join(',')+'}';
const validPolicyData=value=>{
  // V1 is the explicitly approved source hierarchy. Host or field changes
  // require a reviewed policy/code update; unknown properties fail closed.
  try{return canonicalPolicy(value)==="{\"city_host\":\"www.city.inazawa.aichi.jp\",\"manual_source_types\":[\"x\",\"city_official\",\"city_schedule\",\"city_event_guide\",\"city_event_calendar\",\"event_official\",\"organizer\",\"promoter\",\"other\"],\"merge_fields\":[\"date\",\"title\",\"hall\",\"time\",\"price\",\"official_url\"],\"schema_version\":1,\"source_groups\":[{\"forbidden_hosts\":[\"x.com\",\"www.x.com\",\"twitter.com\",\"www.twitter.com\"],\"name\":\"event_specific_official\",\"rank\":4,\"require_event_specific\":true,\"source_types\":[\"event_official\",\"organizer\",\"promoter\"]},{\"hosts\":[\"www.city.inazawa.aichi.jp\"],\"name\":\"city_event_guide\",\"rank\":3,\"source_types\":[\"city_event_guide\",\"event_guide\"]},{\"hosts\":[\"www.city.inazawa.aichi.jp\"],\"name\":\"city_official\",\"rank\":2,\"source_types\":[\"city_schedule\",\"city_official\",\"city_event_calendar\"]},{\"hosts\":[\"x.com\",\"www.x.com\",\"twitter.com\",\"www.twitter.com\"],\"name\":\"x\",\"rank\":1,\"source_types\":[\"x\"]}],\"x_hosts\":[\"x.com\",\"www.x.com\",\"twitter.com\",\"www.twitter.com\"]}";}
  catch(_){return false;}
};
// END SOURCE GUARDS V1
const validAutoData=data=>Array.isArray(data)&&data.length>0&&data.every(event=>
  event&&typeof event==='object'&&!Array.isArray(event)&&validDate(event.date)&&
  typeof event.title==='string'&&event.title.trim().length>=2&&
  typeof event.hall==='string'&&Boolean(event.hall.trim())&&
  (event.time===undefined||typeof event.time==='string')&&
  (event.price===undefined||typeof event.price==='string')&&
  (event.venues===undefined||(Array.isArray(event.venues)&&event.venues.every(v=>typeof v==='string'&&Boolean(v.trim()))))
);
const validManualData=(data,policy)=>{
  if(!validPolicyData(policy)||!Array.isArray(data))return false;
  const ids=new Set(),allowedTypes=new Set(policy.manual_source_types),xHosts=new Set(policy.x_hosts);
  const mergeFields=new Set(policy.merge_fields);
  const cityTypes=new Set(policy.source_groups
    .filter(group=>Array.isArray(group.hosts)&&group.hosts.includes(policy.city_host))
    .flatMap(group=>group.source_types));
  return data.every(event=>{
    if(!event||typeof event!=='object'||Array.isArray(event)||typeof event.id!=='string'||!event.id.trim()||
       ids.has(event.id)||!validDate(event.date)||typeof event.title!=='string'||event.title.trim().length<2||
       typeof event.hall!=='string'||!event.hall.trim()||typeof event.source_type!=='string'||
       !allowedTypes.has(event.source_type)||!validHttpsUrl(event.source_url)||
       (event.source_verified!==undefined&&typeof event.source_verified!=='boolean')||
       (event.event_specific!==undefined&&typeof event.event_specific!=='boolean')||
       (event.distinct_performance!==undefined&&typeof event.distinct_performance!=='boolean')||
       (event.verified_fields!==undefined&&(!Array.isArray(event.verified_fields)||
         event.verified_fields.some(field=>!mergeFields.has(field)))))return false;
    const sourceHost=new URL(event.source_url).hostname;
    if(event.source_type==='x'&&!xHosts.has(sourceHost))return false;
    if(cityTypes.has(event.source_type)&&
       (event.source_verified!==true||sourceHost!==policy.city_host))return false;
    if(event.match){
      if(typeof event.match!=='object'||Array.isArray(event.match)||!validDate(event.match.date)||
         typeof event.match.title!=='string'||!event.match.title.trim()||event.match.confirmed!==true||
         !validHttpsUrl(event.match.evidence_url)||
         (event.match.correct_fields!==undefined&&(!Array.isArray(event.match.correct_fields)||
           event.match.correct_fields.some(field=>!mergeFields.has(field)))))return false;
    }
    if(event.distinct_performance&&
       (event.match||typeof event.performance_id!=='string'||!event.performance_id.trim()||
        !validHttpsUrl(event.distinct_performance_evidence_url)))return false;
    ids.add(event.id);
    return true;
  });
};
const validVerifiedData=data=>{
  if(!data||typeof data!=='object'||Array.isArray(data)||data.schema_version!==1||
     data.source_pdf_sha256!==VERIFIED_SHA||!Array.isArray(data.events)||data.events.length!==58)return false;
  const ids=new Set();let october=0,november=0;
  for(const event of data.events){
    if(!event||typeof event!=='object'||Array.isArray(event)||typeof event.id!=='string'||ids.has(event.id)||
       !/^schedule-(10|11)-\d{2}$/.test(event.id)||!validDate(event.date)||!/^2026-(10|11)-\d{2}$/.test(event.date)||
       !['大ホール','中ホール','小ホール'].includes(event.hall)||typeof event.title!=='string'||!event.title.trim()||
       typeof event.time!=='string'||!Array.isArray(event.venues)||event.venues.length!==1||event.venues[0]!==event.hall||
       event.source_type!=='city_schedule'||event.source_confirmed!==true||
       event.source_pdf_sha256!==VERIFIED_SHA||!validHttpsUrl(event.source_url)||
       new URL(event.source_url).hostname!=='www.city.inazawa.aichi.jp'||
       typeof event.source_row!=='string'||!event.source_row.startsWith('PDF page 1, '))return false;
    ids.add(event.id);
    if(event.date.startsWith('2026-10'))october++;
    else if(event.date.startsWith('2026-11'))november++;
  }
  return october===28&&november===30;
};
const validFutureData=data=>{
  if(!data||typeof data!=='object'||Array.isArray(data)||data.schema_version!==1||
     data.source_pdf_sha256!==FUTURE_SHA||data.source_url!==FUTURE_URL||
     !Array.isArray(data.months)||data.months.join(',')!=='2026-12,2027-01'||
     !Array.isArray(data.events)||data.events.length!==45)return false;
  const ids=new Set(),slots=new Set();let dec=0,jan=0;
  for(const event of data.events){
    if(!event||typeof event!=='object'||Array.isArray(event)||
       !/^schedule-(12|01)-\d{2}$/.test(event.id)||ids.has(event.id)||
       !validDate(event.date)||!/^(2026-12|2027-01)-\d{2}$/.test(event.date)||
       !['大ホール','中ホール','小ホール'].includes(event.hall)||
       !Array.isArray(event.venues)||event.venues.length!==1||event.venues[0]!==event.hall||
       typeof event.title!=='string'||!event.title.trim()||typeof event.time!=='string'||
       event.source_type!=='city_schedule'||event.source_confirmed!==true||
       event.source_pdf_sha256!==FUTURE_SHA||event.source_url!==FUTURE_URL||
       typeof event.source_row!=='string')return false;
    const mo=event.date.slice(5,7),n=parseInt(event.id.slice(-2),10);
    if(n<1||event.id.slice(9,11)!==(mo==='12'?'12':'01')||
       event.source_row!=='PDF page 1, month '+(mo==='12'?'12':'1')+', row '+n)return false;
    const slot=[event.date,event.hall,event.title,event.time].join('|');
    if(slots.has(slot))return false;
    ids.add(event.id);slots.add(slot);
    if(mo==='12')dec++;else jan++;
  }
  return dec===24&&jan===21&&
    Array.from({length:24},(_,i)=>'schedule-12-'+String(i+1).padStart(2,'0')).every(id=>ids.has(id))&&
    Array.from({length:21},(_,i)=>'schedule-01-'+String(i+1).padStart(2,'0')).every(id=>ids.has(id));
};
// Bound both the network response and body parsing; ignore a late completion.
const withForumDeadline=async(task,timeoutMs=6000)=>{
  const controller=new AbortController();
  let timer;
  try{
    return await Promise.race([
      Promise.resolve().then(()=>task(controller.signal)),
      new Promise((_,reject)=>{timer=setTimeout(()=>{
        controller.abort();reject(new Error('通信タイムアウト'));
      },timeoutMs);})
    ]);
  }finally{clearTimeout(timer);}
};
const jsonHeaders=staleHeader=>({
  'Content-Type':'application/json; charset=utf-8',
  ...(staleHeader?{[staleHeader]:'stale'}:{})
});
const readValidatedBody=async(response,validator,label)=>{
  if(!response.ok||response.status!==200)throw new Error(label+'取得失敗: HTTP '+response.status);
  const body=await response.text();
  let data;
  try{data=JSON.parse(body);}catch(error){throw new Error(label+'のJSON解析に失敗しました');}
  if(!(await validator(data)))throw new Error(label+'の内容検証に失敗しました');
  return body;
};
const putValidated=async(cacheKey,body)=>{
  await (await caches.open(CACHE)).put(cacheKey,new Response(body,{status:200,headers:jsonHeaders()}));
};
const fetchValidated=async(req,cacheKey,validator,staleHeader,label)=>{
  try{
    const body=await withForumDeadline(async signal=>readValidatedBody(await fetch(req,{cache:'no-store',signal}),validator,label));
    try{await putValidated(cacheKey,body);}
    catch(cacheError){console.warn(label+'のキャッシュ保存を省略',cacheError);}
    return new Response(body,{status:200,headers:jsonHeaders()});
  }catch(error){
    try{
      const cached=await caches.match(cacheKey,{cacheName:CACHE});
      if(cached&&cached.ok){
        const body=await cached.text();
        const data=JSON.parse(body);
        if(await validator(data))return new Response(body,{status:200,headers:jsonHeaders(staleHeader)});
      }
    }catch(cacheError){console.warn('保存済み'+label+'も読み込めません',cacheError);}
    throw error;
  }
};
const cachedValidatedPolicy=async()=>{
  try{
    const cached=await caches.match(POLICY_DATA,{cacheName:CACHE});
    if(!cached||!cached.ok)return null;
    const policy=JSON.parse(await cached.text());
    return validPolicyData(policy)?policy:null;
  }catch(_){return null;}
};
const precacheValidatedData=async cache=>{
  const policyBody=await withForumDeadline(async signal=>readValidatedBody(
    await fetch(POLICY_DATA,{cache:'no-store',signal}),validPolicyData,'イベント出典ポリシー'));
  const policy=JSON.parse(policyBody);
  await cache.put(POLICY_DATA,new Response(policyBody,{status:200,headers:jsonHeaders()}));
  const targets=[
    [AUTO_DATA,validAutoData,'イベントデータ'],
    [MANUAL_DATA,data=>validManualData(data,policy),'手動イベントデータ'],
    [VERIFIED_DATA,validVerifiedData,'確認済み予定表'],
    [FUTURE_DATA,validFutureData,'12月・1月確認済み予定表']
  ];
  for(const [path,validator,label] of targets){
    const body=await withForumDeadline(async signal=>readValidatedBody(await fetch(path,{cache:'no-store',signal}),validator,label));
    await cache.put(path,new Response(body,{status:200,headers:jsonHeaders()}));
  }
};

self.addEventListener('install',e=>{
  // Let the previous worker finish serving existing clients before activation.
  e.waitUntil((async()=>{
    const cache=await caches.open(CACHE);
    try{
      await cache.addAll(STATIC.filter(path=>!Object.hasOwn(OVERLAY_INTEGRITY,path)));
      for(const [path,integrity] of Object.entries(OVERLAY_INTEGRITY)){
        const response=await withForumDeadline(async signal=>fetch(path,{cache:'reload',integrity,signal}));
        if(!response.ok)throw new Error('統合コード取得失敗: '+path);
        await cache.put(path,response);
      }
      await precacheValidatedData(cache);
    }catch(error){
      await caches.delete(CACHE);
      throw error;
    }
  })());
});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('forum-calendar-')&&k!==CACHE).map(k=>caches.delete(k)))))});
self.addEventListener('fetch',e=>{
  const req=e.request;if(req.method!=='GET')return;
  const url=new URL(req.url);if(url.origin!==self.location.origin)return;
  if(url.pathname.endsWith('/events.json')){
    e.respondWith(fetchValidated(req,AUTO_DATA,validAutoData,'X-Forum-Events-Cache','イベントデータ'));
    return;
  }
  if(url.pathname.endsWith('/event-policy.json')){
    e.respondWith(fetchValidated(req,POLICY_DATA,validPolicyData,'X-Forum-Policy-Cache','イベント出典ポリシー'));
    return;
  }
  if(url.pathname.endsWith('/verified_schedule.json')){
    e.respondWith(fetchValidated(req,VERIFIED_DATA,validVerifiedData,'X-Forum-Verified-Cache','確認済み予定表'));
    return;
  }
  if(url.pathname.endsWith('/verified_schedule_2026_12_2027_01.json')){
    e.respondWith(fetchValidated(req,FUTURE_DATA,validFutureData,
      'X-Forum-Future-Cache','12月・1月確認済み予定表'));
    return;
  }
  if(url.pathname.endsWith('/manual_events.json')){
    e.respondWith((async()=>{
      const policy=await cachedValidatedPolicy();
      if(!policy)throw new Error('検証済みイベント出典ポリシーがありません');
      return fetchValidated(req,MANUAL_DATA,data=>validManualData(data,policy),
        'X-Forum-Manual-Cache','手動イベントデータ');
    })());
    return;
  }
  // Overlay scripts must not receive HTML or another cached generation.
  if(/\/(manual-events|verified-schedule|verified-future-schedule)\.js$/.test(url.pathname)){
    e.respondWith((async()=>{
      const cached=await caches.match(req,{cacheName:CACHE});
      if(cached&&cached.ok)return cached;
      return fetch(req,{cache:'no-store'});
    })());
    return;
  }
  const isData=DATA_PATHS.some(p=>url.pathname.endsWith(p));
  if(isData){e.respondWith(fetch(req,{cache:'no-store'}));return;}
  e.respondWith(fetch(req,{cache:'no-store'}).then(r=>{if(r&&r.ok){const c=r.clone();caches.open(CACHE).then(x=>x.put(req,c))}return r}).catch(()=>caches.match(req,{ignoreSearch:true,cacheName:CACHE}).then(r=>r||caches.match('./index.html',{cacheName:CACHE}))));
});
