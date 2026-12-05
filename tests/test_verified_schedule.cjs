const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const records = name => JSON.parse(fs.readFileSync(path.join(root,name),'utf8'));
const originalAuto = records('events.json');
const originalManual = records('manual_events.json');
const verified = records('verified_schedule.json');
const policy = records('event-policy.json');
const ctx = {window:{FORUM_EVENT_POLICY:policy}, URL, console, linkInfo:()=>({url:'',label:''})};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(root,'manual-events.js'),'utf8'),ctx);
vm.runInContext(fs.readFileSync(path.join(root,'verified-schedule.js'),'utf8'),ctx);
const mergedManual = ctx.window.mergeForumEvents(originalAuto,originalManual);
const after = ctx.window.mergeVerifiedForumSchedule(mergedManual,verified);
assert.equal(verified.events.length,58);
assert.equal(verified.events.filter(x=>x.date.startsWith('2026-10')).length,28);
assert.equal(verified.events.filter(x=>x.date.startsWith('2026-11')).length,30);
assert.ok(verified.events.every(x=>!Object.hasOwn(x,'price')));
assert.equal(after.length,mergedManual.length + 58 - 10);
assert.equal(after.filter(x=>x.source_confirmed===true).length,58);
// The live manual list grows and archives over time. Validate IDs without freezing
// the total; the event-specific assertions below still enforce overlay behavior.
assert.ok(originalManual.every(e=>typeof e.id==='string'&&e.id.length>0));
assert.equal(new Set(originalManual.map(e=>e.id)).size,originalManual.length);
const tokunaga = after.filter(e=>e.date==='2027-06-06'&&e.hall==='大ホール'&&e.title==='徳永英明 コンサートツアー2027');
assert.equal(tokunaga.length,1);
assert.equal(tokunaga[0].time,'開場15:15／開演16:00');
assert.equal(tokunaga[0].price,'');
assert.equal(tokunaga[0].source_type,'event_official');
assert.equal(tokunaga[0].source_url,'https://www.tokunagaandtonys.com/contents/1124603');
assert.equal(ctx.window.FORUM_EVENT_SOURCES.sourceRank(tokunaga[0],'time'),4);
const ochiai = after.filter(e=>e.date==='2027-01-17'&&e.hall==='大ホール'&&e.title.includes('落合博満'));
const vorlesen = after.filter(e=>e.date==='2027-02-28'&&e.hall==='中ホール'&&e.title.includes('フォアレーゼン'));
assert.equal(ochiai.length,1);
assert.equal(ochiai[0].time,'開場12:00／開演13:00');
assert.equal(ochiai[0].price,'全席指定11,000円／アンダー19割5,500円');
assert.equal(vorlesen.length,1);
assert.equal(vorlesen[0].performance_count,2);
assert.ok(vorlesen[0].time.includes('開演14:30')&&vorlesen[0].time.includes('開演17:30'));
const cocco = after.find(e=>e.id==='schedule-11-29');
assert.equal(cocco.title,'Cocco jimayaki全国巡回展示ツアー2026 ～Cocco New Album「ハナウムイ」と共に～');
assert.equal(cocco.time,'開場17:45／開演18:30');
assert.equal(cocco.price,'全席指定6,000円（税込）');
assert.equal(cocco.detail_price_confirmed,true);
assert.equal(cocco.price_evidence.source_type,'other');
assert.equal(cocco.time_supplement.source_type,'other');
assert.equal(after.filter(e=>e.date==='2026-11-27'&&e.hall==='小ホール').length,1);
assert.equal(verified.events.find(e=>e.id==='schedule-11-29').time,'18:30-');
assert.ok(!Object.hasOwn(verified.events.find(e=>e.id==='schedule-11-29'),'price'));
const lecture = after.find(x=>x.id==='schedule-11-14');
const ceremony = after.find(x=>x.id==='schedule-11-15');
assert.equal(lecture.hall,'中ホール');
assert.equal(lecture.time,'16:00-17:30');
assert.equal(lecture.detail_review,undefined);
assert.equal(ceremony.hall,'小ホール');
assert.equal(ceremony.time,'14:30-15:30');
assert.equal(ceremony.detail_review,undefined);
assert.equal(after.some(x=>x.id==='manual-20261114-nagoya-bunri-70th-lecture'),false);
assert.equal(after.some(x=>x.id==='manual-20261031-meiji-zahatorte'),true);
assert.equal(after.some(x=>x.title==='セントラル愛知交響楽団 公開講座 Part3'),true);
assert.equal(after.filter(x=>x.date==='2026-11-19'&&x.hall==='小ホール').length,1);
assert.equal(after.find(x=>x.id==='schedule-11-16').detail_review,undefined);
assert.equal(after.find(x=>x.id==='schedule-11-16').time,'開場13:30／開演14:00（終演15:30）');
assert.equal(after.find(x=>x.id==='schedule-11-16').opening_time_sources.source_type,'city_event_guide');
assert.equal(after.filter(x=>x.date==='2026-11-15'&&x.hall==='中ホール').length,1);
// A newer verified official listing wins, while the pinned schedule supplies
// a missing end time and its raw source rows are never rewritten.
const officialGuideUrl = 'https://www.city.inazawa.aichi.jp/ica/0000002507.html';
const withOfficialGuide = rows => rows.map(e => {
  const replacements = {
    '2026-11-01': ['KAZUYOSHI SAITO LIVE TOUR2026"日常 Days"', '17:00〜'],
    '2026-11-05': ['モーニングクラシックVol.3', '10:00〜'],
    '2026-11-15': ['音楽家の集いVol.113「ラテンの魅力 峰岸桂子＆ルイス・サルトール」', '14:00〜'],
  };
  const replacement = replacements[e.date];
  if (!replacement) return e;
  return {...e, previous_titles:[...new Set([...(e.previous_titles||[]),e.title])], title:replacement[0], time:replacement[1],
    source_verified:true, source_type:'city_event_guide', source_url:officialGuideUrl,
    verified_fields:['date','title','hall','time']};
});
const improvedAuto=withOfficialGuide(originalAuto);
const improved = ctx.window.mergeVerifiedForumSchedule(
  ctx.window.mergeForumEvents(improvedAuto,originalManual), verified);
assert.equal(improved.length, after.length);
assert.equal(improved.filter(e=>e.source_confirmed===true).length,58);
assert.equal(improved.filter(e=>e.date==='2026-11-15'&&e.hall==='中ホール').length,1);
const improvedConcert = improved.find(e=>e.id==='schedule-11-16');
assert.equal(improvedConcert.title, '音楽家の集いVol.113「ラテンの魅力 峰岸桂子＆ルイス・サルトール」');
assert.equal(improvedConcert.time,'開場13:30／開演14:00（終演15:30）');
assert.equal(improvedConcert.source_type,'city_event_guide');
assert.equal(improvedConcert.official_guide_evidence_url,officialGuideUrl);
assert.equal(improvedConcert.detail_review,undefined);
assert.equal(improved.find(e=>e.id==='schedule-11-04').title,'モーニングクラシックVol.3');
assert.equal(improved.find(e=>e.id==='schedule-11-04').time,'10:00-11:30');
assert.equal(improved.find(e=>e.id==='schedule-11-01').source_type,'city_event_guide');
const repeatedGuide=ctx.window.mergeVerifiedForumSchedule(
  ctx.window.mergeForumEvents(withOfficialGuide(improvedAuto),originalManual),verified);
assert.equal(repeatedGuide.length,improved.length,'Repeated guide fixtures retain reviewed old-title aliases');
assert.equal(repeatedGuide.reviewWarnings.length,0);
const adjustedStart = improvedAuto.map(e=>e.date==='2026-11-15' ? {...e,time:'13:00〜'} : e);
const officialTimeWins = ctx.window.mergeVerifiedForumSchedule(
  ctx.window.mergeForumEvents(adjustedStart,originalManual), verified);
assert.equal(officialTimeWins.find(e=>e.id==='schedule-11-16').time,'13:00〜');
assert.equal(officialTimeWins.find(e=>e.id==='schedule-11-16').detail_review.status,'要確認');
const differentEnd = improvedAuto.map(e=>e.date==='2026-11-15' ? {...e,time:'14:00〜16:00'} : e);
const officialEndWins = ctx.window.mergeVerifiedForumSchedule(
  ctx.window.mergeForumEvents(differentEnd,originalManual), verified);
assert.equal(officialEndWins.find(e=>e.id==='schedule-11-16').time,'14:00〜16:00');
assert.equal(officialEndWins.find(e=>e.id==='schedule-11-16').detail_review.status,'要確認');
assert.equal(records('verified_schedule.json').events.length,58);

// Item-level official organizer evidence wins even if the top-level label is older.
const organizerUrl='https://example.org/concert';
const organizerAuto=improvedAuto.map(e=>e.date==='2026-11-15'?{...e,time:'開場12:30／開演13:00',
  field_sources:{time:{source_type:'organizer',source_url:organizerUrl,verified:true,event_specific:true}}}:e);
const organizerResult=ctx.window.mergeVerifiedForumSchedule(
  ctx.window.mergeForumEvents(organizerAuto,originalManual),verified);
const organizerConcert=organizerResult.find(e=>e.id==='schedule-11-16');
assert.equal(organizerConcert.time,'開場12:30／開演13:00');
assert.equal(organizerConcert.field_sources.time.source_type,'organizer');
assert.equal(organizerConcert.source_url,organizerUrl);
assert.equal(organizerConcert.detail_review.status,'要確認');
assert.ok(organizerConcert.official_change_history.some(change=>change.field==='time'&&change.source_url===organizerUrl&&change.checked_at));

// Stronger titles must not certify a weak time, and a later X report cannot reverse the schedule.
for(const proof of [{source_type:'x',source_url:'https://x.com/example/status/1',verified:true},
                    {source_type:'city_event_guide',source_url:officialGuideUrl,verified:false}]){
  const mixed=improvedAuto.map(e=>e.date==='2026-11-15'?{...e,time:'13:00〜',field_sources:{time:proof}}:e);
  const result=ctx.window.mergeVerifiedForumSchedule(ctx.window.mergeForumEvents(mixed,originalManual),verified);
  assert.equal(result.find(e=>e.id==='schedule-11-16').time,'開場13:30／開演14:00（終演15:30）');
  assert.equal(result.find(e=>e.id==='schedule-11-16').field_sources.time.source_type,'city_schedule');
}
// The guide may omit an end time: keep it as separately attributed schedule supplementation.
assert.equal(improvedConcert.time_supplement.end_time,'15:30');
assert.equal(improvedConcert.time_supplement.source_type,'city_schedule');
const withDoors=improvedAuto.map(e=>e.date==='2026-11-15'?{...e,time:'開場13:30／開演14:00'}:e);
const doorsResult=ctx.window.mergeVerifiedForumSchedule(ctx.window.mergeForumEvents(withDoors,originalManual),verified);
assert.equal(doorsResult.find(e=>e.id==='schedule-11-16').time,'開場13:30／開演14:00（終演15:30）');
assert.equal(doorsResult.find(e=>e.id==='schedule-11-16').detail_review,undefined);
const doorOnly=improvedAuto.map(e=>e.date==='2026-11-15'?{...e,time:'開場13:30'}:e);
const doorOnlyResult=ctx.window.mergeVerifiedForumSchedule(ctx.window.mergeForumEvents(doorOnly,originalManual),verified);
assert.equal(doorOnlyResult.find(e=>e.id==='schedule-11-16').time,'開場13:30／開演14:00（終演15:30）');
assert.equal(doorOnlyResult.find(e=>e.id==='schedule-11-16').time_supplement.start_time,'14:00');
// Only the missing start is supplemented: the official end must never be replaced.
const doorAndEnd=improvedAuto.map(e=>e.date==='2026-11-15'?{...e,time:'開場13:30／終演16:00'}:e);
const doorEndResult=ctx.window.mergeVerifiedForumSchedule(ctx.window.mergeForumEvents(doorAndEnd,originalManual),verified);
const doorEndConcert=doorEndResult.find(e=>e.id==='schedule-11-16');
assert.equal(doorEndConcert.time,'開場13:30／開演14:00（終演16:00）');
assert.equal(doorEndConcert.time_supplement.start_time,'14:00');
assert.equal(doorEndConcert.time_supplement.end_time,undefined);
assert.equal(doorEndConcert.detail_review.status,'要確認');
const namedEnd=improvedAuto.map(e=>e.date==='2026-11-15'?{...e,time:'開場13:30／開演14:00／終演16:00'}:e);
const namedEndResult=ctx.window.mergeVerifiedForumSchedule(ctx.window.mergeForumEvents(namedEnd,originalManual),verified);
assert.equal(namedEndResult.find(e=>e.id==='schedule-11-16').time,'開場13:30／開演14:00／終演16:00');
assert.equal(namedEndResult.find(e=>e.id==='schedule-11-16').detail_review.status,'要確認');

// The earlier schedule must use the same conservative rules.
for(const [time,expected,warning,start,end] of [
  ['開演 16時30分','開演 16時30分',true,undefined,undefined],
  ['午後の部','午後の部',true,undefined,undefined],
  ['開演14:00（再入場不可）','開演14:00（再入場不可）（終演15:30）',false,undefined,'15:30'],
  ['終演15:30','開演14:00（終演15:30）',false,'14:00',undefined],
  ['終演16:00','開演14:00（終演16:00）',true,'14:00',undefined],
  ['開演未定','開演未定',true,undefined,undefined],
  ['開場13:30／開演未定','開場13:30／開演未定',true,undefined,undefined],
  ['開場15:00／開演14:00','開場15:00／開演14:00',true,undefined,undefined]
]){
  const input=improvedAuto.map(e=>e.date==='2026-11-15'?{...e,time}:e);
  const row=ctx.window.mergeVerifiedForumSchedule(ctx.window.mergeForumEvents(input,originalManual),verified).find(e=>e.id==='schedule-11-16');
  assert.equal(row.time,expected);
  assert.equal(row.detail_review?.status==='要確認',warning);
  assert.equal(row.time_supplement?.start_time,start);
  assert.equal(row.time_supplement?.end_time,end);
}

const changedHall=improvedAuto.map(e=>e.date==='2026-11-15'?{...e,hall:'大ホール',venues:['大ホール']}:e);
const hallResult=ctx.window.mergeVerifiedForumSchedule(ctx.window.mergeForumEvents(changedHall,originalManual),verified);
assert.equal(hallResult.find(e=>e.id==='schedule-11-16').hall,'大ホール');
assert.equal(hallResult.find(e=>e.id==='schedule-11-16').detail_review.status,'要確認');
assert.deepEqual(records('verified_schedule.json'),verified);

const officialMismatch = mergedManual.map(x=>x.date==='2026-11-15'&&x.hall==='中ホール'
  ? {...x,time:'16:00〜',field_sources:{},source_type:'city_official',source_verified:true,
     source_url:'https://www.city.inazawa.aichi.jp/ica/0000002507.html'} : x);
assert.equal(ctx.window.mergeVerifiedForumSchedule(officialMismatch,verified)
  .find(x=>x.id==='schedule-11-16').detail_review.status,'要確認');
assert.equal(after.some(x=>x.id==='manual-20261011-suyama-ballet-turandot'),false);
assert.deepEqual(records('events.json'),originalAuto);
assert.deepEqual(records('manual_events.json'),originalManual);
assert.throws(()=>ctx.window.mergeVerifiedForumSchedule(mergedManual,{...verified,source_pdf_sha256:'wrong'}));
assert.throws(()=>ctx.window.mergeVerifiedForumSchedule(mergedManual,{...verified,events:verified.events.slice(1)}));
const ambiguous=ctx.window.mergeVerifiedForumSchedule(
  mergedManual.concat([{date:'2026-11-14',hall:'中ホール',title:'未照合の同時刻の別名催事',time:'16:00-17:30'}]),verified);
assert.equal(ambiguous.filter(x=>x.source_confirmed===true).length,58);
assert.equal(ambiguous.find(x=>x.id==='schedule-11-14').detail_review.status,'要確認');
assert.ok(ambiguous.reviewWarnings.includes('schedule-11-14'));
const missingManual=ctx.window.mergeVerifiedForumSchedule(
  mergedManual.filter(x=>x.id!=='manual-20261011-suyama-ballet-turandot'),verified);
assert.equal(missingManual.filter(x=>x.source_confirmed===true).length,58);
assert.ok(missingManual.reviewWarnings.includes('schedule-10-07'));
assert.equal(missingManual.find(x=>x.id==='schedule-10-07').detail_review.status,'要確認');
assert.equal(missingManual.find(x=>x.id==='schedule-11-15').detail_review,undefined);
const html = fs.readFileSync(path.join(root,'index.html'),'utf8');
const renderCode = html.split('\n').find(line=>line.startsWith('function detailsHTML('));
assert.ok(renderCode);
const esc = v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const view = {esc,linkInfo:e=>({url:e.source_url,label:'催事予定表の原本'}),
  venuesOf:e=>e.venues,detailHallRank:e=>e.hall==='大ホール'?0:e.hall==='中ホール'?1:2,
  badges:e=>e.hall,safeHref:u=>u,googleUrl:()=> 'https://www.google.com/',console};
vm.createContext(view);
vm.runInContext(renderCode,view);
const coccoDetail=vm.runInContext('detailsHTML(events)',Object.assign(view,{events:[cocco]}));
assert.ok(coccoDetail.includes('料金：全席指定6,000円（税込）'));
assert.ok(coccoDetail.includes('開場17:45／開演18:30'));
assert.ok(coccoDetail.includes('チケット情報'));
const ochiaiDetail=vm.runInContext('detailsHTML(events)',Object.assign(view,{events:ochiai}));
assert.ok(ochiaiDetail.includes('料金：全席指定11,000円／アンダー19割5,500円'));
const lectureDetail=vm.runInContext('detailsHTML(events)',Object.assign(view,{events:[lecture]}));
assert.ok(!lectureDetail.includes('要確認'));
assert.ok(lectureDetail.includes('中ホール'));
assert.ok(lectureDetail.includes('16:00-17:30'));
assert.ok(!lectureDetail.includes('料金・入場'));
assert.ok(!vm.runInContext('detailsHTML(events)',Object.assign(view,{events:[ceremony]})).includes('要確認'));
const inject = {...lecture, detail_review:{status:'要確認',note:'<script>alert(1)</script>'}};
assert.ok(!vm.runInContext('detailsHTML(events)',Object.assign(view,{events:[inject]})).includes('<script>'));
assert.ok(vm.runInContext('detailsHTML(events)',view).includes('&lt;script&gt;'));
console.log('PASS: verified 58, mapped 10, row-local review, original inputs preserved, fail-closed data checks');
// Regression: a previously active SW can serve the old PDF schedule from its
// cache after the official source switches SHA. Updating the SW and retrying
// must recover without deleting or rewriting any event records.
async function checkStaleWorkerRecovery() {
  const oldPdf={...verified,source_pdf_sha256:'c67f4dbc16e38becd24dfee2cd651b3d6ff871f577506b00b35075f9d46825d8'};
  const status={textContent:'',classList:{add(){}}};
  const originalRows=JSON.stringify(originalAuto);
  const originalVerified=JSON.stringify(verified);
  let calls=0,refreshes=0;
  const listeners=new Set();
  const sw={controller:{version:4},
    getRegistration:async()=>({update:async()=>{
      refreshes++;
      sw.controller={version:6};
      for(const callback of [...listeners])callback();
    }}),
    addEventListener:(event,callback)=>{if(event==='controllerchange')listeners.add(callback);},
    removeEventListener:(event,callback)=>{if(event==='controllerchange')listeners.delete(callback);}
  };
  ctx.navigator={serviceWorker:sw};
  ctx.setTimeout=setTimeout;ctx.clearTimeout=clearTimeout;ctx.AbortController=AbortController;
  ctx.document={querySelector:()=>status};
  ctx.window.applyForumEventOverlay=transform=>transform(mergedManual);
  ctx.fetch=async()=>{
    calls++;
    return {ok:true,status:200,headers:{get:()=>calls===1?'stale':null},
      json:async()=>calls===1?oldPdf:verified};
  };
  await ctx.window.loadVerifiedForumSchedule();
  assert.equal(refreshes,1,'Service Worker must update once');
  assert.equal(calls,2,'Mismatched cached PDF must be fetched again once');
  assert.equal(status.textContent,'','Recovered PDF must not show a load failure');
  assert.equal(JSON.stringify(originalAuto),originalRows);
  assert.equal(JSON.stringify(verified),originalVerified);

  calls=0;
  status.textContent='';
  ctx.navigator={serviceWorker:{controller:null}};
  ctx.fetch=async()=>{calls++;return {ok:true,status:200,headers:{get:()=> 'stale'},json:async()=>oldPdf};};
  await ctx.window.loadVerifiedForumSchedule();
  assert.equal(calls,2,'Unrepairable stale PDF gets only one retry');
  assert.ok(status.textContent.includes('確認済み予定表の読込失敗'));
  assert.ok(status.textContent.includes('古い予定表キャッシュ'));
  assert.equal(JSON.stringify(verified),originalVerified);
}
checkStaleWorkerRecovery().then(
  ()=>console.log('PASS: stale Service Worker schedule recovery and fail-closed fallback'),
  error=>{console.error(error);process.exitCode=1;}
);

