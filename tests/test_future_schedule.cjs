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
const all=ctx.window.mergeFutureForumSchedule(base,future);
assert.equal(future.events.length,45);
assert.equal(future.events.filter(x=>x.date.startsWith('2026-12')).length,24);
assert.equal(future.events.filter(x=>x.date.startsWith('2027-01')).length,21);
assert.equal(all.length,base.length+45-4,'only four individually established overlaps collapse');
assert.equal(all.filter(x=>/^schedule-(12|01)-/.test(x.id||'')).length,45);
assert.equal(all.filter(x=>x.source_confirmed===true).length,58+45);
assert.equal(all.reviewWarnings.length,0,'approved events must not display spurious warnings');
assert.equal(all.filter(x=>x.date==='2026-12-13'&&x.hall==='大ホール').length,1);
assert.equal(all.find(x=>x.id==='schedule-12-10').title,'劇団四季「コーラスライン」');
assert.equal(all.find(x=>x.id==='schedule-12-10').time,'16:30〜（終演18:55）');
assert.equal(all.find(x=>x.id==='schedule-12-10').time_supplement.end_time,'18:55');
assert.equal(all.find(x=>x.id==='schedule-12-10').source_type,'city_event_guide');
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
assert.deepEqual(replay.map(x=>x.id),all.map(x=>x.id));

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
console.log('PASS: 45 verified future rows and 58 protected old rows; four individually mapped identities, provenance and no data loss');
