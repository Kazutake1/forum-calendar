const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const ROOT=path.resolve(__dirname,'..');
const read=name=>JSON.parse(fs.readFileSync(path.join(ROOT,name),'utf8'));
const auto=read('events.json'),manual=read('manual_events.json');
const old=read('verified_schedule.json');
const future=read('verified_schedule_2026_12_2027_01.json');
const ctx={window:{FORUM_EVENT_POLICY:read('event-policy.json')},
  URL,console,linkInfo:()=>({url:'',label:''})};
vm.createContext(ctx);
for(const file of ['manual-events.js','verified-schedule.js','verified-future-schedule.js'])
  vm.runInContext(fs.readFileSync(path.join(ROOT,file),'utf8'),ctx);
const base=ctx.window.mergeVerifiedForumSchedule(
  ctx.window.mergeForumEvents(auto,manual),old);
const originalFuture=JSON.stringify(future);
const all=ctx.window.mergeFutureForumSchedule(base,future);
assert.equal(future.events.length,45);
assert.equal(future.events.filter(x=>x.date.startsWith('2026-12')).length,24);
assert.equal(future.events.filter(x=>x.date.startsWith('2027-01')).length,21);
assert.equal(all.length,base.length+45-4,'only four individually established overlaps collapse');
assert.equal(all.filter(x=>/^schedule-(12|01)-/.test(x.id||'')).length,45);
assert.equal(all.filter(x=>x.source_confirmed===true).length,58+45);
const correctedIds=['schedule-12-19','schedule-01-20','schedule-01-21'];
assert.deepEqual(Array.from(all.reviewWarnings),correctedIds,'only the three source conflicts should be flagged');
assert.equal(all.filter(x=>x.date==='2026-12-13'&&x.hall==='大ホール').length,1);
const highSchool=all.filter(x=>x.date==='2026-12-20'&&x.hall==='大ホール');
assert.equal(highSchool.length,1,'the division must not add a second event');
assert.equal(highSchool[0].id,'schedule-12-19');
assert.equal(highSchool[0].title,"令和8年度　愛知県アンサンブルコンテスト西尾張地区大会（高等学校の部）");
const highSchoolOriginal=future.events.find(x=>x.id==='schedule-12-19');
assert.equal(highSchool[0].schedule_title,highSchoolOriginal.title);
assert.equal(highSchool[0].time,'開演9:55／終演18:10');
assert.equal(highSchool[0].schedule_time,highSchoolOriginal.time);
assert.equal(highSchool[0].schedule_source_url,highSchoolOriginal.source_url);
assert.equal(highSchool[0].field_sources.time.source_url,'https://www.aiba.cloud/wowari-e-h2026.html');
assert.equal(highSchool[0].field_sources.time.verified,true);
assert.equal(highSchool[0].field_sources.hall.source_url,highSchoolOriginal.source_url);
for(const [id,hall,division] of [
  ['schedule-01-20','大ホール','重奏'],
  ['schedule-01-21','中ホール','個人']
]){
  const row=all.find(e=>e.id===id);
  const original=future.events.find(e=>e.id===id);
  assert.equal(row.date,'2027-01-31');
  assert.equal(row.hall,hall);
  assert.equal(row.title,'第39回 中部日本個人・重奏コンテスト 西尾張地区大会（高等学校・'+division+'の部）');
  assert.equal(row.schedule_title,original.title);
  assert.equal(row.time,original.time);
  assert.equal(row.field_sources.title.source_url,'https://aiba.cloud/hb2026-36.pdf#page=1');
  assert.equal(row.field_sources.time.source_url,original.source_url);
  assert.equal(row.field_sources.time.source_type,'city_schedule');
}
for(const id of correctedIds){
  const row=all.find(e=>e.id===id);
  assert.equal(all.filter(e=>e.id===id).length,1);
  assert.equal(row.detail_review.status,'要確認');
  assert.equal(row.detail_review.conflicting_source_url,future.source_url);
  assert.equal(row.official_url,row.field_sources.title.source_url);
}
for(const date of ['2026-12-24','2026-12-25']){
  const middle=base.find(e=>e.date===date&&e.id?.includes('nishiowari-ensemble-middle'));
  assert.ok(middle,'the existing middle-school event must remain present');
  assert.deepEqual(all.filter(e=>e.id===middle.id),[middle]);
}
assert.equal(JSON.stringify(future),originalFuture,'the original PDF transcription must remain unchanged');
const differentTime={...future,events:future.events.map(e=>e.id==='schedule-12-19'?{...e,time:'11:00-15:00'}:e)};
const notOverridden=ctx.window.mergeFutureForumSchedule(base,differentTime).find(e=>e.id==='schedule-12-19');
assert.equal(notOverridden.time,'11:00-15:00','do not apply the correction to changed source time');
const chorus=all.find(x=>x.id==='schedule-12-10');
assert.equal(chorus.title,'劇団四季「コーラスライン」');
// Daily data may add an officially verified doors time after the schedule is
// reviewed. If present, the overlay must retain it, not just the start and end.
const chorusOfficial=base.find(x=>x.date==='2026-12-13'&&x.hall==='大ホール'&&x.title===chorus.title);
assert.ok(chorusOfficial,'the event must still match the official listing');
const chorusTime=chorusOfficial.time;
assert.match(chorusTime,/^(?:16:30〜|開場(?:[01]?\d|2[0-3]):[0-5]\d／開演16:30)$/);
assert.equal(chorus.time,`${chorusTime}（終演18:55）`);
assert.equal(chorus.time_supplement.end_time,'18:55');
assert.equal(chorus.source_type,'city_event_guide');
assert.equal(all.filter(x=>x.date==='2027-01-10'&&x.hall==='中ホール').length,1);
assert.equal(all.find(x=>x.id==='schedule-01-05').source_type,'city_event_guide');
assert.equal(all.filter(x=>x.date==='2027-01-17'&&x.hall==='大ホール').length,1);
assert.equal(all.find(x=>x.id==='schedule-01-10').title,
  '落合博満×森繁和 プロ野球トークショー2027');
assert.equal(all.find(x=>x.id==='schedule-01-10').time,'開場12:00／開演13:00');
assert.equal(all.find(x=>x.id==='schedule-01-10').source_type,'promoter');
assert.equal(all.find(x=>x.id==='schedule-01-10').price,
  '全席指定11,000円／アンダー19割5,500円');
assert.equal(all.some(x=>x.id==='manual-20270117-ochiai-mori-talkshow'),false);
assert.equal(all.filter(x=>x.date==='2027-01-23'&&x.hall==='小ホール').length,1);
assert.equal(all.find(x=>x.id==='schedule-01-14').title,'古今亭文菊独演会');
assert.equal(all.filter(x=>x.date==='2027-01-23'&&x.hall==='大ホール').length,1);
assert.ok(all.find(x=>x.id==='schedule-01-13').time.includes('③16:30-'));
assert.equal(all.filter(x=>x.date==='2027-01-31').length,2);
assert.equal(all.filter(x=>x.date==='2026-12-12').length,3);
assert.equal(all.filter(x=>x.date==='2026-12-15').length,3);

const replay=ctx.window.mergeFutureForumSchedule(all,future);
assert.equal(replay.length,all.length,'repeated loading must never add duplicate events');
assert.equal(replay.filter(x=>/^schedule-(12|01)-/.test(x.id||'')).length,45);
assert.deepEqual(replay,all);
assert.deepEqual(replay.reviewWarnings,all.reviewWarnings);

const snapshot=JSON.stringify({auto,manual,old,future});
assert.equal(JSON.stringify({auto:read('events.json'),manual:read('manual_events.json'),
  old:read('verified_schedule.json'),future:read('verified_schedule_2026_12_2027_01.json')}),snapshot);
assert.throws(()=>ctx.window.mergeFutureForumSchedule(base,{...future,source_pdf_sha256:'invalid'}),
  /原本/);
assert.throws(()=>ctx.window.mergeFutureForumSchedule(base,{...future,events:future.events.slice(1)}),
  /原本/);
assert.throws(()=>ctx.window.mergeFutureForumSchedule(base,{
  ...future,events:future.events.map((x,i)=>i===2?{...x,id:future.events[1].id}:x)
}),/不正|件数/);
const ambiguous=base.concat([{date:'2027-01-17',hall:'大ホール',
  title:'同一時間に行われる別公演',time:'13:00〜'}]);
const conflict=ctx.window.mergeFutureForumSchedule(ambiguous,future);
assert.equal(conflict.filter(x=>x.id==='schedule-01-10').length,1);
assert.equal(conflict.filter(x=>x.title==='同一時間に行われる別公演').length,1);
assert.equal(conflict.find(x=>x.id==='schedule-01-10').detail_review,undefined,
  'individually mapped organizer event wins without merging an unrelated listing');
// Known identity: new official start must replace the old start without
// creating a duplicate or carrying over the now-unreliable schedule end.
const changed=base.map(e=>e.date==='2026-12-13'&&e.hall==='大ホール'
  ?{...e,time:'17:00〜'}:e);
const changedAll=ctx.window.mergeFutureForumSchedule(changed,future);
const revised=changedAll.find(e=>e.id==='schedule-12-10');
assert.equal(changedAll.filter(e=>e.date==='2026-12-13'&&e.hall==='大ホール').length,1);
assert.equal(revised.time,'17:00〜');
assert.equal(revised.time_supplement,undefined);
assert.equal(revised.detail_review.status,'要確認');
assert.equal(revised.detail_review.conflicting_source_url,future.source_url);
assert.equal(revised.field_sources.time.source_type,'city_event_guide');
assert.equal(revised.field_sources.date.source_type,'city_schedule');
assert.equal(changedAll.reviewWarnings.includes('schedule-12-10'),true);
const changedReplay=ctx.window.mergeFutureForumSchedule(changedAll,future);
assert.equal(changedReplay.length,changedAll.length);
assert.deepEqual(changedReplay.find(e=>e.id==='schedule-12-10'),revised);
// End-time conflict: official end wins; warning preserved.
const endChanged=base.map(e=>e.date==='2026-12-13'&&e.hall==='大ホール'
  ?{...e,time:'16:30〜19:30'}:e);
const endResult=ctx.window.mergeFutureForumSchedule(endChanged,future)
  .find(e=>e.id==='schedule-12-10');
assert.equal(endResult.time,'16:30〜19:30');
assert.equal(endResult.detail_review.status,'要確認');
// Unmapped same-title different start remains a separate record.
const unmapped=future.events.find(e=>e.id==='schedule-12-01');
const another={date:unmapped.date,hall:unmapped.hall,title:unmapped.title,time:'23:00〜'};
const unrelated=ctx.window.mergeFutureForumSchedule(base.concat([another]),future);
assert.equal(unrelated.some(e=>e.id===unmapped.id),true);
assert.equal(unrelated.some(e=>e.title===another.title&&e.time===another.time),true);
// Missing fields must never erase verified schedule times.
for(const [time,expected,warning,start,end] of [
  ['終演18:55','開演16:30（終演18:55）',false,'16:30',undefined],
  ['終演19:00','開演16:30（終演19:00）',true,'16:30',undefined],
  ['終演16:00','終演16:00',true,undefined,undefined],
  ['開演未定','開演未定',true,undefined,undefined],
  ['開場16:00／開演未定','開場16:00／開演未定',true,undefined,undefined],
  ['開演16:30／終演未定','開演16:30／終演未定',true,undefined,undefined],
  ['開場17:00／開演16:30','開場17:00／開演16:30',true,undefined,undefined],
  ['開演16:30／終演16:00','開演16:30／終演16:00',true,undefined,undefined],
  ['開場16:00（入場は整理券順）','開場16:00（入場は整理券順）／開演16:30（終演18:55）',false,'16:30','18:55'],
  ['開場16:00','開場16:00／開演16:30（終演18:55）',false,'16:30','18:55'],
  ['開場16:00／終演19:00','開場16:00／開演16:30（終演19:00）',true,'16:30',undefined],
  ['','16:30-18:55',false,undefined,undefined],
  ['   ','16:30-18:55',false,undefined,undefined],
  ['開場17:00','開場17:00',true,undefined,undefined],
  ['開場15:45／開演16:30','開場15:45／開演16:30（終演18:55）',false,undefined,'18:55'],
  ['16:30〜','16:30〜（終演18:55）',false,undefined,'18:55']
]){
  const input=base.map(e=>e.date==='2026-12-13'&&e.hall==='大ホール'?{...e,time}:e);
  const result=ctx.window.mergeFutureForumSchedule(input,future);
  const row=result.find(e=>e.id==='schedule-12-10');
  assert.equal(result.length,all.length);
  assert.equal(row.time,expected);
  assert.equal(row.detail_review?.status==='要確認',warning);
  assert.equal(row.time_supplement?.start_time,start);
  assert.equal(row.time_supplement?.end_time,end);
  if(!time.trim())assert.equal(row.field_sources.time.source_type,'city_schedule');
}
console.log('PASS: 45 verified future rows; reviewed changes merge, unknown performances remain separate');
