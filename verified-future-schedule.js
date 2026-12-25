/* Second, visually checked official PDF period. The original 58 remain intact. */
(() => {
  'use strict';
  const SOURCE = 'https://www.city.inazawa.aichi.jp/ica/cmsfiles/contents/0000004/4875/event2612-2701.pdf';
  const SHA = '42bbd47077a27dd8cc51b12c0cd7012dd83723e20b4dae3d3dd5fbff0f66b1a1';
  const JSON_PATH = './verified_schedule_2026_12_2027_01.json';
  const HALLS = new Set(['大ホール','中ホール','小ホール']);
  const SOURCES = window.FORUM_EVENT_SOURCES;
  if (!SOURCES || typeof SOURCES.sourceRank !== 'function' ||
      typeof SOURCES.timeParts !== 'function' || typeof SOURCES.reconcileScheduleTime !== 'function') {
    throw new Error('確認済み予定表に必要な出典判定がありません');
  }
  const hasOwn = (o,k) => Object.prototype.hasOwnProperty.call(o,k);
  const known = Object.freeze({
    'schedule-12-10': {title:'劇団四季「コーラスライン」'},
    'schedule-01-05': {title:'音楽家の集いVol.114「尾髙詩音里＆新庄龍馬デュオリサイタル」'},
    'schedule-01-10': {id:'manual-20270117-ochiai-mori-talkshow'},
    'schedule-01-14': {title:'古今亭文菊独演会'}
  });
  const normalized = text => String(text || '').normalize('NFKC')
    .replace(/[\s「」『』～〜ー・\/／\-]/g,'').toLowerCase();
  const starts = text => SOURCES.timeParts(String(text||'')).starts;
  const sameStart = (a,b) => {
    const x=starts(a),y=starts(b);
    return x.length===1 && y.length===1 && x[0]===y[0];
  };
  const validDate = text => {
    if (!/^20\d{2}-\d{2}-\d{2}$/.test(String(text))) return false;
    const date=new Date(text+'T00:00:00Z');
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0,10)===text;
  };
  function validate(data) {
    if (!data || data.schema_version!==1 ||
        data.source_pdf_sha256!==SHA || data.source_url!==SOURCE ||
        !Array.isArray(data.months) ||
        data.months.join(',')!=='2026-12,2027-01' ||
        !Array.isArray(data.events) || data.events.length!==45) {
      throw new Error('12月・1月予定表の原本を確認できません');
    }
    const seen=new Set(),slots=new Set();
    let dec=0,jan=0;
    for (const event of data.events) {
      if (!event || typeof event!=='object' ||
          !/^schedule-(12|01)-\d{2}$/.test(event.id) || seen.has(event.id) ||
          !validDate(event.date) ||
          !/^(2026-12|2027-01)-\d{2}$/.test(event.date) ||
          !HALLS.has(event.hall) || !Array.isArray(event.venues) ||
          event.venues.length!==1 || event.venues[0]!==event.hall ||
          typeof event.title!=='string' || !event.title.trim() ||
          typeof event.time!=='string' ||
          event.source_type!=='city_schedule' || event.source_confirmed!==true ||
          event.source_pdf_sha256!==SHA || event.source_url!==SOURCE ||
          typeof event.source_row!=='string' ||
          !/^PDF page 1, month (12|1), row \d+$/.test(event.source_row)) {
        throw new Error('12月・1月予定表の行が不正です');
      }
      const month=event.date.slice(5,7);
      const number=parseInt(event.id.slice(-2),10);
      const expectedMonth=month==='12'?'12':'01';
      const expectedRow='PDF page 1, month '+(month==='12'?'12':'1')+', row '+number;
      if (event.id.slice(9,11)!==expectedMonth || event.source_row!==expectedRow)
        throw new Error('12月・1月予定表の行番号が一致しません');
      const slot=[event.date,event.hall,event.title,event.time].join('|');
      if (slots.has(slot)) throw new Error('予定表の同一公演が重複しています');
      slots.add(slot);
      seen.add(event.id);
      if(month==='12')dec++;else jan++;
    }
    if(dec!==24||jan!==21 ||
       !Array.from({length:24},(_,i)=>'schedule-12-'+String(i+1).padStart(2,'0')).every(x=>seen.has(x)) ||
       !Array.from({length:21},(_,i)=>'schedule-01-'+String(i+1).padStart(2,'0')).every(x=>seen.has(x))) {
      throw new Error('確認済みの月別件数と行番号が一致しません');
    }
    return data.events;
  }

  // Corrections confirmed by the organizer for exact rows in the city PDF.
  // Keep the original transcription and do not carry corrections to new rows.
  const contestTitle='令和8年度　愛知県アンサンブルコンテスト西尾張地区大会';
  const highSchoolProgram='https://www.aiba.cloud/wowari-e-h2026.html';
  const januaryProgram='https://aiba.cloud/hb2026-36.pdf#page=1';
  const januaryTitle='第39回 中部日本個人・重奏コンテスト 西尾張地区大会';
  const contestCorrections=Object.freeze({
    'schedule-12-19':{
      date:'2026-12-20',hall:'大ホール',url:highSchoolProgram,
      title:contestTitle+'（高等学校の部）',time:'開演9:55／終演18:10',
      note:'主催者プログラムの開演・終演時刻を優先。催事予定表には10:00〜15:00と記載されています。'
    },
    'schedule-01-20':{
      date:'2027-01-31',hall:'大ホール',url:januaryProgram,
      title:januaryTitle+'（高等学校・重奏の部）',
      note:'大会名は主催者要項を優先。時間は市の催事予定表の記載です（主催者要項に時刻の記載なし）。'
    },
    'schedule-01-21':{
      date:'2027-01-31',hall:'中ホール',url:januaryProgram,
      title:januaryTitle+'（高等学校・個人の部）',
      note:'大会名は主催者要項を優先。時間は市の催事予定表の記載です（主催者要項に時刻の記載なし）。'
    }
  });
  const applyContestCorrection = (event,warnings) => {
    const correction=contestCorrections[event.id];
    if(!correction || event.date!==correction.date || event.hall!==correction.hall ||
       event.title!==contestTitle || event.source_type!=='city_schedule' ||
       event.source_url!==SOURCE || event.detail_review ||
       (correction.time && (event.time!=='10:00-15:00' ||
                            SOURCES.sourceRank(event,'time')>2))) return event;
    const evidence={source_type:'organizer',source_url:correction.url,
      verified:true,event_specific:true};
    const cityProof={...event,source_verified:true,
      verified_fields:['date','hall','title','time']};
    const updated={...event,title:correction.title,official_url:correction.url,
      source_type:'organizer',source_url:correction.url,
      schedule_source_url:SOURCE,schedule_title:event.title,
      field_sources:{...(event.field_sources||{}),
        date:SOURCES.fieldEvidence(cityProof,'date'),
        hall:SOURCES.fieldEvidence(cityProof,'hall'),
        title:evidence,time:SOURCES.fieldEvidence(cityProof,'time')},
      detail_review:{status:'要確認',note:correction.note,conflicting_source_url:SOURCE}
    };
    if(correction.time){
      updated.time=correction.time;
      updated.schedule_time=event.time;
      updated.field_sources.time=evidence;
    }
    warnings.push(event.id);
    return updated;
  };
  // Add verified details only to the exact, unchanged source rows.
  // Keep the pinned PDF data and never overwrite newer or conflicting times.
  const supplements=Object.freeze({
    'schedule-01-13':{
      date:'2027-01-23',hall:'大ホール',
      title:'恐竜ラボ！ギガ・ミッションfrom DINO-A-LIVE',
      originalTime:'①10:30- ②13:30- ③16:30-',
      time:'①開場9:45／開演10:30／終演目安11:30　②開場12:45／開演13:30／終演目安14:30　③開場15:45／開演16:30／終演目安17:30',
      source_type:'event_official',url:'https://www.ctv.co.jp/kyoryulabo/venue/inazawa/',
      note:'公演公式サイトで各公演の開場は45分前（予定）、公演時間は約60分と確認。終演は目安。',
      performance_count:3
    },
    'schedule-01-18':{
      date:'2027-01-30',hall:'小ホール',title:'防災講演会いなざわ',
      originalTime:'10:00-11:30',
      time:'受付開始9:30／開始10:00／終了11:30',
      source_type:'city_official',url:'https://www.city.inazawa.aichi.jp/0000002973.html',
      lecturer:'向井利明氏（名古屋地方気象台）',
      note:'稲沢市公式案内で受付開始時刻・講師を確認。'
    }
  });
  const applyConfirmedSupplement=event=>{
    const detail=supplements[event.id];
    if(!detail || event.date!==detail.date || event.hall!==detail.hall ||
       event.title!==detail.title || event.time!==detail.originalTime ||
       event.source_type!=='city_schedule' || event.source_url!==SOURCE ||
       event.detail_review || SOURCES.sourceRank(event,'time')>2) return event;
    const cityProof={...event,source_verified:true,verified_fields:['date','hall','title','time']};
    const evidence={source_type:detail.source_type,source_url:detail.url,
      verified:true,event_specific:true};
    return {...event,time:detail.time,source_type:detail.source_type,
      source_url:detail.url,official_url:detail.url,source_verified:true,
      event_specific:true,verified_fields:['date','title','hall','time'],
      schedule_source_url:SOURCE,schedule_time:event.time,
      field_sources:{...(event.field_sources||{}),
        date:SOURCES.fieldEvidence(cityProof,'date'),
        hall:SOURCES.fieldEvidence(cityProof,'hall'),
        title:SOURCES.fieldEvidence(cityProof,'title'),time:evidence},
      source_note:detail.note,
      ...(detail.performance_count?{performance_count:detail.performance_count}:{}),
      ...(detail.lecturer?{lecturer:detail.lecturer,lecturer_source_url:detail.url}:{})
    };
  };
  function merge(existing,data) {
    if(!Array.isArray(existing))throw new Error('既存イベントを確認できません');
    const verified=validate(data).map(e=>({...e}));
    const untouched=existing.map(e=>({...e}));
    const accepted=[],warnings=[];
    const conflict=(source,other,note)=>{
      warnings.push(source.id);
      source.detail_review={status:'要確認',note,
        conflicting_source_url:other?.official_url||other?.source_url||''};
      if(other && !other.detail_review)
        other.detail_review={status:'要確認',note,conflicting_source_url:SOURCE};
    };
    for(const event of verified){
      // Re-running an overlay must never create a duplicate confirmed row.
      const priorIndex=untouched.findIndex(e=>e.id===event.id);
      if(priorIndex!==-1){
        const prior=untouched[priorIndex];
        if(prior.source_pdf_sha256!==SHA)
          throw new Error('既存の確認済み予定表IDに異なる原本が登録されています');
        accepted.push(untouched.splice(priorIndex,1)[0]);
        continue;
      }
      const map=known[event.id];
      let matches=[];
      if(map){
        matches=untouched.map((e,i)=>({e,i})).filter(({e})=>
          e.date===event.date && e.hall===event.hall &&
          (map.id ? e.id===map.id :
            (!e.id && (e.title===map.title ||
                        (Array.isArray(e.previous_titles) && e.previous_titles.includes(map.title))))));
      }else{
        matches=untouched.map((e,i)=>({e,i})).filter(({e})=>
          e.date===event.date && e.hall===event.hall &&
          normalized(e.title)===normalized(event.title) &&
          (sameStart(e.time,event.time) ||
            (event.id==='schedule-01-13' && event.time===supplements[event.id].originalTime &&
             SOURCES.sourceRank(e,'time')>=2 &&
             JSON.stringify(starts(e.time))===JSON.stringify(['10:30','13:30','16:30']))));
      }
      if(matches.length>1 || (map && matches.length!==1)){
        conflict(event,matches[0]?.e,'確認済み催事予定表と既存公演の同一性を一意に確認できません。');
        accepted.push(event);
        continue;
      }
      if(matches.length===1){
        const {e:prior,i}=matches[0];
        // Only a reviewed mapping may identify a performance across changed
        // start times. Generic matches above still require the same start.
        const scheduleProof={...event,source_verified:true,
                             verified_fields:['date','title','hall','time']};
        const strongerTitle=SOURCES.sourceRank(prior,'title')>
                            SOURCES.sourceRank(scheduleProof,'title');
        const strongerTime=Boolean(String(prior.time||'').trim()) && SOURCES.sourceRank(prior,'time')>
                           SOURCES.sourceRank(scheduleProof,'time');
        const merged={...event};
        // Preserve metadata not represented in the image-only schedule.
        for(const [key,value] of Object.entries(prior)){
          if(!hasOwn(merged,key))merged[key]=value;
        }
        // Set field-level evidence even when the top-level source changes.
        merged.field_sources={...(prior.field_sources||{})};
        for(const field of ['date','title','hall','time']){
          const usePrior=field==='title'?strongerTitle:field==='time'?strongerTime:false;
          merged.field_sources[field]=SOURCES.fieldEvidence(usePrior?prior:scheduleProof,field);
        }
        if(strongerTitle)merged.title=prior.title;
        if(strongerTime)merged.time=prior.time;
        if(strongerTitle||strongerTime){
          merged.source_type=prior.source_type;
          merged.source_url=prior.source_url;
          if(prior.source_verified===true)merged.source_verified=true;
          if(Array.isArray(prior.verified_fields))
            merged.verified_fields=[...prior.verified_fields];
        }
        // Apply the same time rules as the earlier verified schedule.
        const resolved=SOURCES.reconcileScheduleTime(prior.time,event.time,SOURCES.fieldEvidence(scheduleProof,'time'));
        delete merged.time_supplement;
        if(strongerTime){
          merged.time=resolved.time;
          if(resolved.supplement)merged.time_supplement=resolved.supplement;
        }
        if(SOURCES.sourceRank(prior,'time')>=2 && resolved.conflict){
          warnings.push(event.id);
          const chosen=strongerTime?'確認済み公式情報の時刻'+prior.time+'を優先。':'催事予定表の時刻を維持。';
          merged.detail_review={status:'要確認',
            note:chosen+'催事予定表の時刻は'+event.time+'。既存公式情報は'+prior.time+'。',
            conflicting_source_url:strongerTime?SOURCE:SOURCES.fieldEvidence(prior,'time').source_url};
        }
        merged.id=event.id;
        merged.source_confirmed=true;
        merged.schedule_source_url=SOURCE;
        merged.schedule_pdf_sha256=SHA;
        merged.schedule_row=event.source_row;
        if(merged.title!==event.title)merged.schedule_title=event.title;
        if(merged.time!==event.time)merged.schedule_time=event.time;
        untouched.splice(i,1);
        accepted.push(merged);
        continue;
      }
      // A different performance may legitimately occupy the same hall/day.
      // Never erase it merely because the stage and day coincide.
      const nearby=untouched.filter(e=>e.date===event.date&&e.hall===event.hall);
      if(nearby.length && nearby.some(e=>sameStart(e.time,event.time)))
        conflict(event,nearby[0],'同日・同会場・同時刻の別名催事を確認してください。');
      accepted.push(event);
    }
    const combined=untouched.concat(accepted.map(event=>applyConfirmedSupplement(applyContestCorrection(event,warnings))));
    const oldWarnings=Array.isArray(existing.reviewWarnings)?existing.reviewWarnings:[];
    Object.defineProperty(combined,'reviewWarnings',{value:[...new Set([...oldWarnings,...warnings])]});
    return combined;
  }
  window.mergeFutureForumSchedule=merge;
  window.loadFutureForumSchedule=async()=>{
    const status=document.querySelector('#autoUpdated');
    try{
      let result,lastError;
      for(let attempt=0;attempt<2;attempt++){
        try{
          result=await window.withForumDeadline(async signal=>{
            const response=await fetch(JSON_PATH+'?ts='+Date.now()+'-'+attempt,{cache:'no-store',signal});
            if(!response.ok)throw new Error('HTTP '+response.status);
            return {data:await response.json(),usingCache:response.headers?.get('X-Forum-Future-Cache')==='stale'};
          },8000);
          break;
        }catch(error){lastError=error;}
      }
      if(!result)throw lastError;
      const data=result.data;
      const updated=window.applyForumEventOverlay(current=>merge(current,data));
      if(updated.reviewWarnings.length && status){
        status.classList.add('stale');
        status.textContent+=' ・ 12月・1月催事の照合要確認：'+updated.reviewWarnings.length+'件';
      }
      if(result.usingCache&&status){
        status.classList.add('stale');
        status.textContent+=' ・ 12月・1月催事：保存済みデータを表示';
      }
    }catch(error){
      console.error('12月・1月催事予定表の読み込みに失敗しました',error);
      if(status){
        status.classList.add('stale');
        status.textContent+=' ・ 12月・1月催事予定表の読込失敗（'+
          String(error?.message||'原因不明').slice(0,100)+'）';
      }
    }
  };
})();
