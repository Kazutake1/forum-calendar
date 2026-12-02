const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const eventsText = fs.readFileSync(path.join(root, 'events.json'), 'utf8');
const policyText = fs.readFileSync(path.join(root, 'event-policy.json'), 'utf8');
const sourceEvents = JSON.parse(eventsText);
const sourcePolicy = JSON.parse(policyText);
assert.ok(Array.isArray(sourceEvents) && sourceEvents.length > 0);

async function main() {
  const handlers = {};
  const stored = new Map();
  let mode = 'online';

  const cache = {
    put: async (key, response) => {
      stored.set(String(key), await response.text());
    },
    addAll: async () => {},
  };
  const context = {
    URL, Response, console, AbortController, setTimeout, clearTimeout,
    self: {
      location: {origin: 'https://calendar.example'},
      addEventListener: (name, callback) => { handlers[name] = callback; },
      skipWaiting: () => {},
      clients: {claim: async () => {}},
    },
    caches: {
      open: async () => cache,
      match: async key => stored.has(String(key))
        ? new Response(stored.get(String(key)), {status: 200, headers: {'Content-Type': 'application/json'}})
        : undefined,
      keys: async () => [],
      delete: async () => true,
    },
    fetch: async request => {
      const requestUrl = String(request && request.url || request || '');
      if (requestUrl.includes('event-policy.json')) {
        if (mode === 'policy-malformed') return new Response('{"schema_version":1}', {status: 200, headers: {'Content-Type': 'application/json'}});
        if (mode === 'policy-rank-invalid') {
          const invalid = JSON.parse(JSON.stringify(sourcePolicy));
          invalid.source_groups.find(group => group.name === 'city_official').rank = 3;
          return new Response(JSON.stringify(invalid), {status: 200, headers: {'Content-Type': 'application/json'}});
        }
        return new Response(policyText, {status: 200, headers: {'Content-Type': 'application/json'}});
      }
      if (mode === 'offline') throw new Error('network offline');
      if (mode === 'empty') return new Response('[]', {status: 200, headers: {'Content-Type': 'application/json'}});
      if (mode === 'malformed') return new Response('[{}]', {status: 200, headers: {'Content-Type': 'application/json'}});
      return new Response(eventsText, {status: 200, headers: {'Content-Type': 'application/json'}});
    },
  };

  vm.createContext(context);
  const swSource = fs.readFileSync(path.join(root, 'sw.js'), 'utf8');
  vm.runInContext(swSource, context);

  const dispatch = async (filename, suffix) => {
    let answer;
    handlers.fetch({
      request: {method: 'GET', url: 'https://calendar.example/' + filename + '?ts=' + suffix},
      respondWith: promise => { answer = promise; },
    });
    assert.ok(answer, filename + ' request must be handled by the service worker');
    return answer;
  };
  const dispatchEvents = suffix => dispatch('events.json', suffix);

  const online = await dispatchEvents('online');
  assert.equal(online.status, 200);
  assert.equal(online.headers.get('X-Forum-Events-Cache'), null);
  assert.deepEqual(await online.json(), sourceEvents);
  assert.ok(stored.has('./events.json'), 'successful automatic data must be cached');

  mode = 'offline';
  const offline = await dispatchEvents('offline');
  assert.equal(offline.status, 200);
  assert.equal(offline.headers.get('X-Forum-Events-Cache'), 'stale');
  assert.deepEqual(await offline.json(), sourceEvents);

  mode = 'empty';
  const invalid = await dispatchEvents('invalid');
  assert.equal(invalid.headers.get('X-Forum-Events-Cache'), 'stale');
  assert.deepEqual(await invalid.json(), sourceEvents, 'empty network data must not replace the saved dataset');

  mode = 'malformed';
  const malformed = await dispatchEvents('malformed');
  assert.equal(malformed.headers.get('X-Forum-Events-Cache'), 'stale');
  assert.deepEqual(await malformed.json(), sourceEvents, 'structurally invalid network data must not replace the saved dataset');
  assert.deepEqual(JSON.parse(stored.get('./events.json')), sourceEvents);

  mode = 'online';
  const policyOnline = await dispatch('event-policy.json', 'policy-online');
  assert.deepEqual(await policyOnline.json(), sourcePolicy);
  mode = 'policy-malformed';
  const policyFallback = await dispatch('event-policy.json', 'policy-malformed');
  assert.equal(policyFallback.headers.get('X-Forum-Policy-Cache'), 'stale');
  assert.deepEqual(await policyFallback.json(), sourcePolicy, 'invalid policy must not replace the saved policy');

  mode = 'policy-rank-invalid';
  const rankFallback = await dispatch('event-policy.json', 'policy-rank-invalid');
  assert.equal(rankFallback.headers.get('X-Forum-Policy-Cache'), 'stale');
  assert.deepEqual(await rankFallback.json(), sourcePolicy, 'wrong source ranks must not replace the saved policy');
  assert.deepEqual(JSON.parse(stored.get('./event-policy.json')), sourcePolicy);

  stored.clear();
  mode = 'offline';
  await assert.rejects(dispatchEvents('no-cache'), /network offline/);

  const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
  // CSP must authorize precisely the current inline script, never all inline JS.
  const csp=html.match(/<meta http-equiv="Content-Security-Policy" content="([^"]+)">/);
  assert.ok(csp,'Missing Content-Security-Policy');
  const inline=html.replace(/\r\n?/g,'\n').match(/<script>([\s\S]*?)<\/script>/);
  assert.ok(inline,'Missing inline script');
  const digest=require('node:crypto').createHash('sha256').update(inline[1],'utf8').digest('base64');
  const directives=Object.fromEntries(csp[1].split(';').map(x=>x.trim().split(/\s+/)).map(([key,...values])=>[key,values]));
  assert.deepEqual(directives['script-src'],["'self'","'sha256-"+digest+"'"]);
  assert.deepEqual(directives['connect-src'],["'self'"]);
  assert.deepEqual(directives['object-src'],["'none'"]);
  assert.deepEqual(directives['base-uri'],["'none'"]);
  assert.ok(!/<[^>]+\son[a-z]+\s*=/i.test(html),'No inline HTML event handlers');
  // Test the actual browser helpers (not a substitute implementation).
  const guards=html.slice(html.indexOf('const validDate='),html.indexOf('const venuesOf='));
  assert.ok(guards.includes('const validAutoData=')&&guards.includes('const safeCityHref='));
  const browser={URL};
  vm.createContext(browser);
  vm.runInContext(guards+'\nthis.guards={validAutoData,safeHref,safeCityHref,validPolicyData,validHttpsUrl};',browser);
  const {validAutoData,safeHref,safeCityHref}=browser.guards;
  assert.equal(validAutoData(sourceEvents),true);
  const fixture=sourceEvents[0];
  for(const invalid of [[],[null],[{}],[{...fixture,date:'2026-02-30'}],
    [{...fixture,date:'2026-12-01" onclick="alert(1)'}],[{...fixture,time:[]}],
    [{...fixture,price:{}}],[{...fixture,venues:[null]}]]){
    assert.equal(validAutoData(invalid),false);
    context.fixture=invalid;
    assert.equal(vm.runInContext('validAutoData(fixture)',context),false);
  }
  for(const url of ['javascript:alert(1)','data:text/html,x','//example.org/a','/relative',
    'http://example.org/','https://name:pass@example.org/','https://example.org:444/',
    'https://example.org/\nfoo',null,{}])assert.equal(safeHref(url),'#');
  assert.equal(safeHref('https://example.org/show'),'https://example.org/show');
  assert.equal(safeCityHref('https://www.city.inazawa.aichi.jp/ica/0000002507.html'),
    'https://www.city.inazawa.aichi.jp/ica/0000002507.html');
  for(const url of ['https://example.org/','https://www.city.inazawa.aichi.jp.example.org/',
    'https://www.city.inazawa.aichi.jp@example.org/','javascript:alert(1)'])
    assert.equal(safeCityHref(url),'');
  assert.ok(html.includes('if(!validAutoData(data))'));
  assert.ok(html.includes('safeCityHref(meta.resolved_urls.events)||URLS.events'));
  assert.ok(html.includes('safeCityHref(meta.resolved_urls.schedule)||URLS.schedule'));
  assert.ok(!html.includes('FALLBACK_EVENTS'), 'hard-coded automatic fallback must not return');
  assert.ok(html.includes('let EVENTS=[];'), 'automatic events should start empty and come from events.json');
  assert.ok(html.includes('X-Forum-Events-Cache'), 'UI must detect saved automatic event data');
  assert.ok(swSource.includes("POLICY_DATA='./event-policy.json'"), 'shared event policy must be cached for offline use');
  assert.ok(swSource.includes("const CACHE='forum-calendar-v9-3-7-r13'"), 'semantic validation changes must use a fresh cache generation');
  const staticLine = swSource.split('\n').find(line => line.startsWith('const STATIC='));
  assert.ok(staticLine && !/AUTO_DATA|POLICY_DATA|MANUAL_DATA|VERIFIED_DATA|FUTURE_DATA/.test(staticLine),
    'semantic JSON data must not be blindly precached by cache.addAll');
  assert.ok(swSource.includes('precacheValidatedData'), 'install must validate semantic JSON before replacing the old cache');
  // All three contexts must apply byte-identical URL and policy guards.
  const manualSource=fs.readFileSync(path.join(root,'manual-events.js'),'utf8');
  const getGuards=source=>source.match(/\/\/ BEGIN SOURCE GUARDS V1[\s\S]*?\/\/ END SOURCE GUARDS V1/)[0];
  assert.equal(getGuards(html),getGuards(swSource));
  assert.equal(getGuards(html),getGuards(manualSource));
  assert.equal(browser.guards.validPolicyData(sourcePolicy),true);
  for(const modify of [
    p=>p.source_groups.find(g=>g.name==='city_official').rank=4,
    p=>{p.city_host='example.org';for(const g of p.source_groups)if(g.hosts?.includes('www.city.inazawa.aichi.jp'))g.hosts=['example.org'];},
    p=>p.source_groups.find(g=>g.name==='city_official').hosts.push('example.org'),
    p=>p.source_groups=[],
    p=>p.merge_fields.push('source_type')
  ]){
    const changed=JSON.parse(JSON.stringify(sourcePolicy));modify(changed);
    assert.equal(browser.guards.validPolicyData(changed),false);
    context.fixture=changed;
    assert.equal(vm.runInContext('validPolicyData(fixture)',context),false);
  }
  for(const url of ['https://user:pass@www.city.inazawa.aichi.jp/ica/test',
    'https://www.city.inazawa.aichi.jp:444/ica/test',
    'https://www.city.inazawa.aichi.jp/ica/a\nb',
    'https://www.city.inazawa.aichi.jp\\@example.org/','javascript:alert(1)']){
    assert.equal(browser.guards.validHttpsUrl(url),false);
    context.fixture=url;
    assert.equal(vm.runInContext('validHttpsUrl(fixture)',context),false);
  }
  const manualContext={window:{FORUM_EVENT_POLICY:sourcePolicy},URL,console,linkInfo:()=>({url:'#',label:'test'})};
  vm.createContext(manualContext);
  vm.runInContext(manualSource,manualContext);
  for(const source_url of ['https://user:pass@www.city.inazawa.aichi.jp/ica/test',
    'https://www.city.inazawa.aichi.jp:444/ica/test','https://www.city.inazawa.aichi.jp/ica/a\nb']){
    assert.equal(manualContext.window.FORUM_EVENT_SOURCES.sourceRank({source_url,source_type:'city_event_guide',source_verified:true},'time'),0);
  }
  const render=html.split('\n').find(line=>line.startsWith('function detailsHTML('));
  const renderContext={esc:String,linkInfo:()=>({url:'javascript:alert(1)',label:'invalid'}),
    venuesOf:e=>[e.hall],detailHallRank:()=>0,badges:()=>'',safeHref,googleUrl:()=> 'https://www.google.com/'};
  vm.createContext(renderContext);
  vm.runInContext(render,renderContext);
  renderContext.events=[{title:'模擬催事',hall:'大ホール',ticket_info_url:'javascript:alert(1)',
    detail_review:{status:'要確認',conflicting_source_url:'javascript:alert(1)'}}];
  const rendered=vm.runInContext('detailsHTML(events)',renderContext);
  assert.ok(!rendered.includes('href="#"'));
  assert.ok(rendered.includes('Googleで検索')&&rendered.includes('要確認'));
  const policy = JSON.parse(fs.readFileSync(path.join(root, 'event-policy.json'), 'utf8'));
  assert.equal(policy.schema_version, 1);
  const policyLoad = html.indexOf('await loadEventPolicy()');
  const manualLoad = html.indexOf('    installForumOverlays();');
  assert.ok(policyLoad >= 0 && manualLoad > policyLoad, 'event policy must load before manual merge code');

  // Startup tests execute actual page functions with controlled fetches.
  const startupCode=html.slice(html.indexOf('async function fetchStartupJson('),html.indexOf('loadAutoData().then('));
  const startupFactory=(fetchImpl,timerOverride=setTimeout)=>{
    let renders=0;
    const status={textContent:'',classList:{toggle(){},add(){}}};
    const startup={fetch:fetchImpl,AbortController,setTimeout:timerOverride,clearTimeout,console,
      document:{querySelector:()=>status},validAutoData,validPolicyData:browser.guards.validPolicyData,safeCityHref,
      URLS:{events:'',schedule:''},window:{},renderList:()=>{renders++;},showDate:()=>{renders++;},key:()=> 'today'};
    vm.createContext(startup);
    vm.runInContext('let EVENTS=[],view;'+startupCode+'\nthis.events=()=>EVENTS;',startup);
    return {startup,status,renders:()=>renders};
  };
  let resolveMeta;
  const delayedMeta=new Promise(resolve=>{resolveMeta=resolve;});
  let requests=0;
  const response=data=>({ok:true,json:async()=>data,headers:{get:()=>null}});
  const early=startupFactory(async url=>{
    if(url.includes('update-meta.json'))return delayedMeta;
    if(requests++===0)throw new Error('transient');
    return response(sourceEvents);
  });
  await early.startup.loadAutoData();
  assert.equal(requests,2);
  assert.equal(early.startup.events().length,sourceEvents.length);
  assert.equal(early.renders(),2,'event rendering must not wait for metadata');
  early.status.textContent+=' ・ overlay warning';
  resolveMeta(response({status:'ok',updated_at:'2026-12-01T00:00:00Z'}));
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(early.status.textContent.endsWith(' ・ overlay warning'));
  let bodyAttempts=0;
  const body=startupFactory(async()=>({ok:true,json:async()=>{
    if(bodyAttempts++===0)throw new Error('interrupted body');return sourceEvents;
  }}));
  assert.equal((await body.startup.fetchStartupJson('./events.json',validAutoData)).data.length,sourceEvents.length);
  assert.equal(bodyAttempts,2);
  let timeoutAttempts=0,aborted=0,scheduled=0;
  const timed=startupFactory(async(url,{signal})=>{
    if(timeoutAttempts++===0){signal.addEventListener('abort',()=>aborted++);return new Promise(()=>{});}
    return response(sourceEvents);
  },(fn,ms)=>setTimeout(fn,scheduled++===0?1:ms));
  assert.equal((await timed.startup.fetchStartupJson('./events.json',validAutoData)).data.length,sourceEvents.length);
  assert.equal(timeoutAttempts,2);
  assert.equal(aborted,1);
  let invalidAttempts=0;
  const bad=startupFactory(async()=>{invalidAttempts++;return response([]);});
  await assert.rejects(bad.startup.fetchStartupJson('./events.json',validAutoData));
  assert.equal(invalidAttempts,2);
  let policyAttempts=0;
  const retryPolicy=startupFactory(async()=>response(policyAttempts++===0?{}:sourcePolicy));
  await retryPolicy.startup.loadEventPolicy();
  assert.equal(policyAttempts,2);
  assert.deepEqual(retryPolicy.startup.window.FORUM_EVENT_POLICY,sourcePolicy);
  // An existing worker can cache the newly published HTML before the new
  // worker activates. With no network or matching external JS, the document
  // must still run all three overlays using that worker's saved JSON.
  const oldCache=new Map(['events.json','event-policy.json','manual_events.json',
    'verified_schedule.json','verified_schedule_2026_12_2027_01.json']
    .map(name=>[name,fs.readFileSync(path.join(root,name),'utf8')]));
  oldCache.set('index.html',html); // Online navigation served by the old worker.
  const offlineHtml=oldCache.get('index.html');
  const bundle=offlineHtml.match(/\/\/ BEGIN GENERATED FORUM OVERLAYS([\s\S]*?)\/\/ END GENERATED FORUM OVERLAYS/)[1];
  for(const filename of ['manual-events.js','verified-schedule.js','verified-future-schedule.js']){
    assert.ok(bundle.includes(fs.readFileSync(path.join(root,filename),'utf8').trimEnd()),
      'Regenerate index.html using python build_forum_shell.py: '+filename);
  }
  const offlineStart=startupFactory(async url=>{
    const name=url.split('?')[0].replace(/^\.\//,'');
    if(!oldCache.has(name))throw new Error('offline: '+name);
    return new Response(oldCache.get(name));
  });
  Object.assign(offlineStart.startup,{URL,linkInfo:()=>({}),console});
  vm.runInContext(bundle+`
    window.applyForumEventOverlay=apply=>EVENTS=apply(EVENTS);
  `,offlineStart.startup);
  const actualStart=offlineHtml.slice(offlineHtml.indexOf('loadAutoData().then('),
    offlineHtml.indexOf('// BEGIN GENERATED FORUM OVERLAYS')).trim();
  await vm.runInContext(actualStart,offlineStart.startup);
  const restored=offlineStart.startup.events();
  assert.equal(restored.filter(e=>e.source_confirmed===true).length,103);
  assert.ok(restored.some(e=>e._manualSourceType==='promoter'));
  assert.ok(!offlineStart.status.textContent.includes('読込失敗'));

  // A stalled network must fall back to validated data in the active generation.
  const realFetch=context.fetch,realTimer=context.setTimeout,realMatch=context.caches.match;
  mode='online';
  await dispatchEvents('seed');
  let abortedWorker=0,cacheScope='';
  context.setTimeout=(fn)=>setTimeout(fn,1);
  context.fetch=async(req,{signal})=>{signal.addEventListener('abort',()=>abortedWorker++);return new Promise(()=>{});};
  context.caches.match=async(key,opts)=>{cacheScope=opts?.cacheName;return realMatch(key);};
  const stalledWorker=await dispatchEvents('stalled');
  assert.equal(stalledWorker.headers.get('X-Forum-Events-Cache'),'stale');
  assert.deepEqual(await stalledWorker.json(),sourceEvents);
  assert.equal(abortedWorker,1);
  assert.equal(cacheScope,'forum-calendar-v9-3-7-r13');
  context.fetch=realFetch;context.setTimeout=realTimer;context.caches.match=realMatch;
  // A new worker must wait for old clients and retain old caches if installation fails.
  const opened=[],deleted=[];
  let skipped=0,claimed=0,installPromise;
  const installHandlers={};
  const installCtx={URL,Response,AbortController,setTimeout,clearTimeout,console,
    self:{location:{origin:'https://calendar.example'},addEventListener:(name,fn)=>installHandlers[name]=fn,
      skipWaiting:()=>skipped++,clients:{claim:()=>{claimed++;}}},
    caches:{open:async name=>{opened.push(name);return {addAll:async()=>{},put:async()=>{}};},
      delete:async name=>deleted.push(name),keys:async()=>['forum-calendar-v9-3-7-r11','forum-calendar-v9-3-7-r13']},
    fetch:async()=>{throw new Error('synthetic install failure');}};
  vm.createContext(installCtx);vm.runInContext(swSource,installCtx);
  installHandlers.install({waitUntil:p=>installPromise=p});
  await assert.rejects(installPromise,/synthetic install failure/);
  assert.equal(skipped,0);
  assert.equal(claimed,0);
  assert.deepEqual(deleted,['forum-calendar-v9-3-7-r13']);

  console.log('PASS: events.json is the single source and shared event policy is available before offline overlays');
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
