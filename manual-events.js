/* Manual events overlay. Never writes to or replaces events.json. */
(() => {
  'use strict';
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
  const POLICY=window.FORUM_EVENT_POLICY;
  if(!validPolicyData(POLICY))throw new Error('イベント出典ポリシーの形式が不正です');
  const CITY_HOST=POLICY.city_host;
  const X_HOSTS=new Set(POLICY.x_hosts);
  const MERGE_FIELDS=[...POLICY.merge_fields];
  const MANUAL_SOURCE_TYPES=new Set(POLICY.manual_source_types);
  const CITY_SOURCE_TYPES=new Set(
    POLICY.source_groups.filter(group=>Array.isArray(group.hosts)&&group.hosts.includes(CITY_HOST))
      .flatMap(group=>group.source_types||[]));
  if(!CITY_SOURCE_TYPES.size)throw new Error('市公式出典ポリシーがありません');
  const SOURCE_GROUPS=POLICY.source_groups.map(group=>({...group,
    source_types:new Set(group.source_types||[]),
    hosts:Array.isArray(group.hosts)?new Set(group.hosts):null,
    forbidden_hosts:Array.isArray(group.forbidden_hosts)?new Set(group.forbidden_hosts):null}));
  const normalizeTitle = value => String(value || '').normalize('NFKC').toLowerCase()
    .replace(/[\s\u3000「」『』【】（）()・.,。,:：!?！？"'“”‘’]/g, '');
  const validDate = value => {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const d = new Date(`${value}T00:00:00Z`);
    return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === value;
  };
  const sourceUrl = event => {
    const value=event.source_url||event.official_url||'';
    return validHttpsUrl(value)?new URL(value).href:'';
  };
  const verifiedCity = event => {
    const url=sourceUrl(event);
    return CITY_SOURCE_TYPES.has(event.source_type) && event.source_verified===true &&
      Boolean(url) && new URL(url).hostname===CITY_HOST;
  };
  const fieldEvidence = (e,field) => {
    const stored=e.field_sources && e.field_sources[field];
    if (stored && typeof stored==='object') return stored;
    const allowed=e.verified_fields;
    return {source_type:e[`${field}_source_type`]||e.source_type||e.source||'other',
      source_url:e[`${field}_source_url`]||e.source_url||e.official_url||'',
      verified:(e[`${field}_source_verified`]??e.source_verified)===true &&
        (!Array.isArray(allowed)||allowed.includes(field)),
      event_specific:(e[`${field}_event_specific`]??e.event_specific)===true};
  };
  const sourceRank = (e,field) => {
    const info=fieldEvidence(e,field);
    if(info.verified!==true)return 0;
    let url;
    try{if(!validHttpsUrl(info.source_url))return 0;url=new URL(info.source_url);}catch(_){return 0;}
    const kind=String(info.source_type||'');
    for(const group of SOURCE_GROUPS){
      if(!group.source_types.has(kind))continue;
      if(group.require_event_specific===true&&info.event_specific!==true)continue;
      if(group.hosts&&group.hosts.size&&!group.hosts.has(url.hostname))continue;
      if(group.forbidden_hosts&&group.forbidden_hosts.has(url.hostname))continue;
      return Number.isInteger(group.rank)?group.rank:0;
    }
    return 0;
  };
  const recordOfficialChanges = (target,previous,fields,checkedAt='') => {
    const history=[...(target.official_change_history||previous.official_change_history||[])];
    for(const field of fields){
      const old=previous[field],value=target[field],proof=fieldEvidence(target,field);
      if(!old||!value||old===value||sourceRank(target,field)<2)continue;
      if(!history.some(x=>x.field===field&&x.previous===old&&x.official===value&&x.source_url===proof.source_url))
        history.push({field,previous:old,official:value,source_url:proof.source_url,
          checked_at:checkedAt||target.checked_at||new Date().toISOString()});
      if(field==='title')target.previous_titles=[...new Set([...(target.previous_titles||previous.previous_titles||[]),old])];
    }
    if(history.length)target.official_change_history=history;
  };
  const venues = event => Array.isArray(event.venues) && event.venues.length
    ? event.venues : [event.hall].filter(Boolean);
  const timeParts = value => {
    const text=String(value||'').normalize('NFKC');
    const collect=pattern=>[...text.matchAll(pattern)].map(m=>[Number(m[1]),Number(m[2])])
      .filter(([h,m])=>h<24&&m<60)
      .map(([h,m])=>`${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}`);
    let starts=collect(/(?:開演|開始)\s*(\d{1,2}):(\d{2})/g);
    const doors=collect(/開場\s*(\d{1,2}):(\d{2})/g);
    if(!starts.length){const first=text.match(/^\s*(\d{1,2}):(\d{2})(?!\s*開場)/);
      if(first){starts=[`${first[1].padStart(2,'0')}:${first[2]}`];
        if(text.includes('/'))starts=collect(/(\d{1,2}):(\d{2})/g);}}
    return {starts:[...new Set(starts)],doors:[...new Set(doors)]};
  };
  const singleTimeComponents=value=>{
    const text=String(value||'').normalize('NFKC').trim();
    const match=text.match(/^(?:開場\s*(?<door>\d{1,2}:\d{2})\s*\/\s*)?(?:開演|開始)?\s*(?<start>\d{1,2}:\d{2})(?:\s*[〜~\-]\s*(?<range_end>\d{1,2}:\d{2})?)?(?:\s*(?:\/\s*(?:終演|終了)\s*(?<slash_end>\d{1,2}:\d{2})|\(\s*(?:終演|終了)\s*(?<paren_end>\d{1,2}:\d{2})\s*\)))?(?:\s*\(\s*開場\s*(?<post_door>\d{1,2}:\d{2})\s*\))?$/);
    if(!match)return null;
    const normalize=v=>{
      if(!v)return '';
      const [h,m]=v.split(':').map(Number);
      return h<24&&m<60?String(h).padStart(2,'0')+':'+String(m).padStart(2,'0'):'';
    };
    const g=match.groups,start=normalize(g.start);
    const doors=[g.door,g.post_door].filter(Boolean).map(normalize);
    const ends=[g.range_end,g.slash_end,g.paren_end].filter(Boolean).map(normalize);
    if(!start||doors.length>1||ends.length>1)return null;
    const door=doors[0]||'',end=ends[0]||'';
    if(door&&door>start)return null;
    return {start,door,end:end>=start?end:''};
  };
  const componentEvidence=(record,key,value)=>{
    const item=record.time_component_sources?.[key];
    if(item&&item.value===value&&item.proof&&typeof item.proof==='object')return {...item.proof};
    const old=record.opening_time_sources;
    if(key==='door'&&Array.isArray(old)&&old.length===1&&old[0]&&typeof old[0]==='object')return {...old[0]};
    return {...fieldEvidence(record,'time')};
  };
  const sameProof=(a,b)=>['source_type','source_url','verified','event_specific'].every(k=>a[k]===b[k]);
  const mergeSingleTimes=(current,incoming,selected,preferIncoming=false)=>{
    const a=singleTimeComponents(current.time),b=singleTimeComponents(incoming.time),chosen=singleTimeComponents(selected);
    if(!a||!b||!chosen||a.start!==b.start||chosen.start!==a.start)return null;
    if(!a.door&&!b.door&&!a.end&&!b.end)return null;
    const values={},proofs={},conflicts=[];
    for(const key of ['start','door','end']){
      let x=a[key],y=b[key];
      const xp=componentEvidence(current,key,x),yp=componentEvidence(incoming,key,y);
      const xr=sourceRank({field_sources:{time:xp}},'time'),yr=sourceRank({field_sources:{time:yp}},'time');
      if(key==='end'&&x!==y&&!(x&&y)){
        if(x&&xr<2&&chosen[key]!==x)x='';
        if(y&&yr<2&&chosen[key]!==y)y='';
      }
      const useNew=!x||Boolean(y&&(yr>xr||(preferIncoming&&yr===xr)));
      if(x&&y&&x!==y&&xr===yr&&xr>0&&!preferIncoming){
        conflicts.push({field:key==='door'?'opening_time':'end_time',existing:x,incoming:y,source_url:yp.source_url||''});
      }
      const value=useNew?y:x,proof=useNew?yp:xp;
      if(value){values[key]=value;proofs[key]={value,proof};}
    }
    const start=values.start,door=values.door||'',end=values.end||'';
    const time=door?'開場'+door+'／開演'+start+(end?'（終演'+end+'）':''):
      end?(chosen.end===end?selected:start+'〜'+end):
      (!chosen.end&&!chosen.door?selected:start+'〜');
    return {time,proofs,conflicts};
  };
  const applyTimeComponentEvidence=(record,proofs)=>{
    const start=proofs.start.proof;
    record.field_sources={...(record.field_sources||{}),time:start};
    if(Object.values(proofs).some(item=>!sameProof(item.proof,start)))record.time_component_sources=proofs;
    else delete record.time_component_sources;
    if(proofs.door)record.opening_time_sources=[proofs.door.proof];
    else delete record.opening_time_sources;
  };
  // A reviewed identity is required by the caller before supplementing time.
  const reconcileScheduleTime = (officialValue, scheduleValue, evidence, keepScheduleFormat=false) => {
    const officialText=String(officialValue||'').trim();
    const scheduleText=String(scheduleValue||'').trim();
    const normalizeClock=value=>value.normalize('NFKC').replace(/(\d{1,2})\s*時\s*(\d{1,2})\s*分/g,
      (_,h,m)=>h+':'+m.padStart(2,'0'));
    const officialClock=normalizeClock(officialText);
    const official=timeParts(officialClock), scheduled=timeParts(scheduleText);
    const rangeEnd=value=>{
      const text=value.normalize('NFKC');
      const clock=text.match(/(?:終演|終了)\s*(\d{1,2}:\d{2})/)?.[1] ||
        text.match(/(?:^|開演|開始)\s*\d{1,2}:\d{2}\s*[-〜～~–]\s*(\d{1,2}:\d{2})/)?.[1] || '';
      return clock && Number(clock.split(':')[0])<24 && Number(clock.split(':')[1])<60 ? clock.padStart(5,'0') : '';
    };
    const officialEnd=rangeEnd(officialClock), scheduleEnd=rangeEnd(scheduleText);
    const differs=(a,b)=>a.length>0&&b.length>0&&JSON.stringify(a)!==JSON.stringify(b);
    const conflict=differs(official.starts,scheduled.starts)||differs(official.doors,scheduled.doors)||
      Boolean(officialEnd&&scheduleEnd&&officialEnd!==scheduleEnd);
    let time=officialText||scheduleText;
    let supplement;
    // An explicit pending/cancelled time is not a missing field. Keep the
    // original official wording instead of converting it into a fixed time.
    const pending=/(?:未定|未確定|調整中|確認中|変更予定|中止|延期|後日|TBD)/i.test(officialText.normalize('NFKC'));
    if(pending)return {time,conflict:conflict||Boolean(scheduled.starts.length||scheduled.doors.length||scheduleEnd)};
    // Reject internally inconsistent single-performance times before adding
    // any schedule data. Preserve the official wording for manual review.
    if(official.starts.length===1 &&
       (official.doors.some(door=>door>official.starts[0])||
        (officialEnd&&official.starts[0]>officialEnd)))
      return {time,conflict:true};
    if(officialText&&!official.starts.length&&!official.doors.length&&!officialEnd&&
       (scheduled.starts.length||scheduled.doors.length||scheduleEnd))return {time,conflict:true};
    const sameStart=official.starts.length===1&&scheduled.starts.length===1&&official.starts[0]===scheduled.starts[0];
    const doorsOnly=official.starts.length===0&&official.doors.length===1&&scheduled.starts.length===1;
    if(doorsOnly){
      const chosenEnd=officialEnd||scheduleEnd;
      const start=scheduled.starts[0];
      // Do not create a contradictory time sequence from two sources.
      if(official.doors[0]<=start&&(!chosenEnd||start<=chosenEnd)){
        const simple=/^開場\s*\d{1,2}:\d{2}(?:\s*[/／]\s*(?:終演|終了)\s*\d{1,2}:\d{2})?$/.test(officialText);
        const startText='開演'+start;
        time=simple?'開場'+official.doors[0]+'／'+startText+(chosenEnd?'（終演'+chosenEnd+'）':''):
          officialText+'／'+startText+(!officialEnd&&scheduleEnd?'（終演'+scheduleEnd+'）':'');
        supplement={start_time:start,...(!officialEnd&&scheduleEnd?{end_time:scheduleEnd}:{}),...evidence};
      }else return {time,conflict:true};
    }else if(!official.starts.length&&!official.doors.length&&officialEnd&&scheduled.starts.length===1){
      const start=scheduled.starts[0];
      if(start>officialEnd)return {time,conflict:true};
      time=/^(?:終演|終了)\s*\d{1,2}:\d{2}$/.test(officialText)?
        '開演'+start+'（終演'+officialEnd+'）':'開演'+start+'／'+officialText;
      supplement={start_time:start,...evidence};
    }else if(sameStart&&!officialEnd&&scheduleEnd&&scheduled.starts[0]<=scheduleEnd){
      time=keepScheduleFormat&&!official.doors.length&&/^(?:(?:開演|開始)\s*)?\d{1,2}:\d{2}\s*[-〜～~–]?$/.test(officialText)?scheduleText:officialText+'（終演'+scheduleEnd+'）';
      supplement={end_time:scheduleEnd,...evidence};
    }
    return {time,conflict,supplement};
  };
  const sameShowtime=(a,b)=>{
    if(a.performance_id&&b.performance_id)return a.performance_id===b.performance_id;
    const x=timeParts(a.time),y=timeParts(b.time);
    if(x.starts.length===1&&y.starts.length===1)return x.starts[0]===y.starts[0];
    if(x.starts.length>1||y.starts.length>1)return Boolean(a.time&&a.time===b.time);
    if(x.doors.length===1&&y.doors.length===1&&!x.starts.length&&!y.starts.length)
      return x.doors[0]===y.doors[0];
    return false;
  };
  const sameIdentity=(existing,match,requireTime)=> existing.date===match.date &&
    normalizeTitle(existing.title)===normalizeTitle(match.title) &&
    (!match.hall||venues(existing).includes(match.hall)) &&
    (!requireTime||sameShowtime(existing,match));
  const validated = (raw, ids) => {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw) ||
        !validDate(raw.date) || typeof raw.title !== 'string' ||
        raw.title.trim().length < 2 || typeof raw.hall !== 'string' ||
        !raw.hall.trim() || typeof raw.id !== 'string' || !raw.id.trim() ||
        ids.has(raw.id) || !MANUAL_SOURCE_TYPES.has(raw.source_type) ||
        (raw.distinct_performance !== undefined && typeof raw.distinct_performance !== 'boolean') ||
        !sourceUrl(raw)) throw new Error('手動イベントデータの形式が不正です');
    if (raw.source_type === 'x' && !X_HOSTS.has(new URL(sourceUrl(raw)).hostname)) {
      throw new Error('X投稿の出典URLが不正です');
    }
    ids.add(raw.id);
    if(raw.match){
        const good=validHttpsUrl(raw.match.evidence_url);
        if(!validDate(raw.match.date)||typeof raw.match.title!=='string'||
           !raw.match.title.trim()||raw.match.confirmed!==true||!good||
           (raw.match.correct_fields!==undefined&&(!Array.isArray(raw.match.correct_fields)||
             raw.match.correct_fields.some(field=>!MERGE_FIELDS.includes(field)))))
          throw new Error('重複照合には確認済みの公演と根拠URLが必要です');
      }
      if(raw.distinct_performance){
        const good=validHttpsUrl(raw.distinct_performance_evidence_url);
        if(raw.match||typeof raw.performance_id!=='string'||!raw.performance_id.trim()||!good)
          throw new Error('別公演には固有IDと根拠URLが必要です');
      }
    if (CITY_SOURCE_TYPES.has(raw.source_type) && !verifiedCity(raw)) {
      throw new Error('市公式情報の出典が確認できません');
    }
    return { ...raw, venues: venues(raw),
      ...(verifiedCity(raw) ? { official_url: sourceUrl(raw) } : {}),
      _manualSourceUrl: sourceUrl(raw), _manualSourceType: raw.source_type };
  };
  function merge(auto,manual){
    if(!Array.isArray(auto)||!Array.isArray(manual))throw new Error('イベント配列が不正です');
    const result=auto.map(e=>({...e})); const ids=new Set();
    for(const raw of manual){
      const incoming=validated(raw,ids);
      const find=(target,withTime)=>result.map((e,i)=>sameIdentity(e,target,withTime)?i:-1).filter(i=>i>=0);
      let matches=incoming.distinct_performance?[]:find(incoming,true);
      if(incoming.match){matches=find(incoming.match,Boolean(incoming.match.time));
        if(matches.length!==1)throw new Error(`照合対象を一意に特定できません: ${incoming.title}`);}
      if(!matches.length&&find(incoming,false).length&&!incoming.distinct_performance)
        throw new Error(`同日同名の公演に食い違いがあります。確認してください: ${incoming.title}`);
      if(matches.length>1)throw new Error(`重複候補が複数あります: ${incoming.title}`);
      if(!matches.length){result.push(incoming);continue;}
      const current=result[matches[0]], combined={...current,field_sources:{...(current.field_sources||{})}};
      const corrected=Array.isArray(incoming.match?.correct_fields)?incoming.match.correct_fields:[];
      for(const field of MERGE_FIELDS){
        const value=incoming[field];if(value===undefined||value===null||value==='')continue;
        const a=sourceRank(current,field),b=sourceRank(incoming,field);
        if(!current[field]||(b>a&&!(a===0&&b===1))||(incoming.match&&corrected.includes(field)&&b>=a&&!(a===0&&b===1))){
          combined[field]=value;combined.field_sources[field]=fieldEvidence(incoming,field);
          if(field==='hall')combined.venues=venues(incoming);
        }else if(current[field]===value&&b>a)combined.field_sources[field]=fieldEvidence(incoming,field);
        else if(current[field]!==value&&a===b&&a>0&&!corrected.includes(field)&&
           !(field==='time'&&timeParts(current[field]).starts.length===1&&
             timeParts(value).starts.length===1&&
             timeParts(current[field]).starts[0]===timeParts(value).starts[0]))
          throw new Error(`同順位の出典が食い違います。確認してください: ${field}`);
      }
      const resolved=mergeSingleTimes(current,incoming,combined.time,Boolean(incoming.match&&corrected.includes('time')));
      if(resolved){
        combined.time=resolved.time;
        applyTimeComponentEvidence(combined,resolved.proofs);
        if(resolved.conflicts.length){
          const conflicts=[...(current.review_conflicts||[])];
          for(const conflict of resolved.conflicts){
            if(!conflicts.some(old=>JSON.stringify(old)===JSON.stringify(conflict)))conflicts.push(conflict);
          }
          combined.review_conflicts=conflicts;
          combined.detail_review={status:'要確認',note:'同順位の公式時刻情報に食い違いがあります。既存の時刻を保持しました。',
            conflicting_source_url:resolved.conflicts[0].source_url};
        }
      }else if(combined.time!==current.time){
        for(const name of ['time_component_sources','opening_time_sources']){
          delete combined[name];
          if(incoming[name]!==undefined)combined[name]=incoming[name];
        }
      }
      recordOfficialChanges(combined,current,MERGE_FIELDS,incoming.checked_at||'');
      result[matches[0]]=combined;
    }
    return result;
  }
  window.FORUM_EVENT_SOURCES = Object.freeze({fieldEvidence,sourceRank,timeParts,recordOfficialChanges,reconcileScheduleTime});
  window.mergeForumEvents = merge;
  const previousLinkInfo = linkInfo;
  linkInfo = function(event) {
    if (validHttpsUrl(event._manualSourceUrl) && !CITY_SOURCE_TYPES.has(event._manualSourceType)) {
      return { url: event._manualSourceUrl,
        label: event._manualSourceType === 'x' ? '出典のX投稿' : 'イベントの出典' };
    }
    return previousLinkInfo(event);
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
  window.withForumDeadline=withForumDeadline;
  window.loadManualForumEvents = async () => {
  const status = document.querySelector('#autoUpdated');
  let stage = '取得';
  try {
    let manual, loaded = false, usingCache = false, lastError, lastStage = stage;
    // WebKit may resolve fetch() but fail while reading its response body.
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        stage = '取得';
        const result=await withForumDeadline(async signal=>{
          const response=await fetch(`./manual_events.json?ts=${Date.now()}-${attempt}`,{cache:'no-store',signal});
          if(!response.ok)throw new Error(`HTTP ${response.status}`);
          stage='JSON解析';
          const data=await response.json();
          return {data,usingCache:Boolean(response.headers&&response.headers.get&&response.headers.get('X-Forum-Manual-Cache')==='stale')};
        },8000);
        manual=result.data;
        usingCache=result.usingCache;
        loaded = true;
        break;
      } catch (error) {
        lastError = error;
        lastStage = stage;
        if (attempt === 0) console.warn('手動イベントの応答を再取得します', error);
      }
    }
    if (!loaded) {
      try {
        stage = '保存済みJSON解析';
        const saved=await withForumDeadline(async()=>{
          const cached=window.caches&&typeof window.caches.match==='function'?await window.caches.match('./manual_events.json'):null;
          return cached&&cached.ok?{data:await cached.json()}:null;
        });
        if(saved){
          manual=saved.data;
          usingCache = true;
          loaded = true;
        }
      } catch (cacheError) {
        console.warn('保存済み手動データの読み込みにも失敗しました', cacheError);
      }
    }
    if (!loaded) { stage = lastStage; throw lastError || new Error('手動データを取得できません'); }
    stage = '統合';
    window.applyForumEventOverlay(current => {
      const merged = merge(current, manual);
      stage = '表示';
      return merged;
    });
    if (usingCache && status) {
      status.classList.add('stale');
      status.textContent += ' ・ 手動登録：通信できないため保存済みデータを表示';
    }
  } catch (error) {
    console.error(`手動イベントの${stage}に失敗しました`, error);
    if (status) {
      const detail = String(error && error.message || '原因不明').slice(0, 100);
      status.classList.add('stale');
      status.textContent += ` ・ 手動登録データの${stage}失敗（${detail}）`;
    }
  }
};
})();
