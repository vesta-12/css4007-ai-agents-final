'use strict';
// The detailed view shares the case header, file viewer and activity log with the overview.
function versionLinks(){
  const rev=info.revision, copies=info.copies||[];
  const parent=rev?`<a class="plain" href="${desk(rev.parent)}">${icon('back')}Предыдущая версия</a>`:'';
  const back=advanced?`<a class="plain" href="${desk(id)}">${icon('back')}К сводке</a>`:parent;
  const children=copies.length?`<details class="versions"><summary>Копии · ${copies.length}</summary>
    ${copies.map(c=>`<a class="plain" href="${desk(c.id)}">${icon('file')}${esc(c.name)}</a>`).join('')}</details>`:'';
  return back||children?`<div class="version-links">${back}${children}</div>`:'';
}
function versionSummary(total,complete){
  const rev=info.revision;
  if(!rev)return '';
  const before=rev.previous_count;
  const counts=complete&&Number.isInteger(before)?`Замечания: <strong>${before} → ${total}</strong>`:'';
  return `<div class="comparison"><span>${icon('edit')}Копия №${esc(rev.version.slice(0,8).toUpperCase())} · ${plural(rev.edits,'правка','правки','правок')}</span><span>${counts}</span></div>`;
}
const postJSON=(url,body)=>api(url,body);
const shownValue=v=>v===''||v==null?'<span class="small">Пусто</span>':'<code>'+esc(JSON.stringify(v))+'</code>';
function casePlan(p){
  if(!p)return '';
  const list=(p.needed||[]).map(item=>`<li>${esc(item)}</li>`).join('');
  return `<details class="case-plan"><summary>Как решить · ${esc(p.owner)}</summary>
    <p>${esc(p.next_action)}</p>${p.dependency?`<p class="notice">${esc(p.dependency)}</p>`:''}
    ${list?`<ul>${list}</ul>`:''}
    <p><b>Действие агента</b> · ${esc(p.agent_action)}</p><p><b>Критерий решения</b> · ${esc(p.done_when)}</p>
    ${p.request_text?`<textarea rows="5" readonly aria-label="Черновик запроса">${esc(p.request_text)}</textarea>
    <button class="button" data-copy>Скопировать запрос</button><span role="status" class="small"></span>`:''}
  </details>`;
}
function planList(){
  const steps=overview.next_steps||[];
  return steps.length?`<details class="task-list"><summary>План действий · ${steps.length}</summary>
    ${steps.map((p,i)=>`<article><strong>${i+1}. ${esc(p.title)}</strong><p class="small">${esc(p.context)}</p>
      ${casePlan(p)}<a class="inline" href="${link('&run='+encodeURIComponent(p.run_id)+'&index='+p.index)}">К замечанию ${icon('right')}</a></article>`).join('')}</details>`:'';
}
function advancedOverview(){
  const o=overview;
  const cards=o.reviews.map(r=>{
    const canRun=r.mode!=='tables'||o.capabilities.tables;
    const status=stages[r.state==='finished'?r.status:r.state]||stages[r.state];
    return `<article class="check-card"><div><strong>${esc(modes[r.mode])}</strong>
      <small>${esc(status)}${r.created_at?' · '+fmtDate(r.created_at):''}</small></div>
      <div>${r.run_id?`<a class="button" href="${link('&run='+r.run_id)}">Открыть</a>`:''}
      ${canRun?`<button class="button" data-review="${esc(r.mode)}" ${o.status==='running'?'disabled':''}>Проверить</button>`:''}</div></article>`;
  }).join('');
  return `<h2>Расширенный режим</h2>
    <div class="check-list">${cards}</div>
    ${o.capabilities.can_configure?`<button data-map class="plain">${icon('sliders')}${canMap()?'Настроить сверку':'Правила сверки'}</button>`:''}
    ${o.capabilities.tables&&!o.capabilities.baseline?'<label class="check"><input type="checkbox" id="repairs">Подготовить исправления в копии при сверке таблиц</label>':''}
    <div class="links">${eventsLink}<button class="plain" id="view-report">${icon('file')}Отчёт</button></div>
    ${planList()}`;
}
const reviewLabels={supported:'Подтверждено',contradiction:'Противоречие',ambiguous:'Нужно уточнить',
  missing_input:'Не хватает данных',unknown:'Недостаточно оснований',confirmed:'Проблема подтверждена',
  no_issue:'Противоречия не выявлены',incomplete:'Проверка неполная'};
function findingDetails(r,entry,index){
  const doc=r.mode==='documents', plan=r.next_steps?.items?.find(p=>p.index===index);
  const pending=doc&&entry.semantic_status!=='model_reviewed';
  const title=pending?'Нужна проверка источников':(entry.requirement||entry.title||'Выполнимость расчёта спреда');
  const text=pending?'Вывод не подтверждён. Сопоставьте его с источниками.':entry.analysis||entry.finding||entry.action;
  const evidence=[...(entry.evidence||[])];
  const addRef=ref=>{
    if(ref?.file&&ref.line&&!evidence.some(e=>e.file===ref.file&&e.line===ref.line))evidence.push(ref);
  };
  addRef(entry);addRef(entry.source);(entry.source_rows||[]).forEach(addRef);
  const verified=evidence.map(e=>({...e,source_sha256:e.source_sha256||r.source_hashes?.[e.file]}));
  const key=Object.entries(entry.key||{}).map(([k,v])=>esc(k)+' = '+esc(JSON.stringify(v))).join(' · ');
  const label=pending?'Не проверено':reviewLabels[entry.report_status||entry.status];
  const detail=pending?'':[
    ['Влияние',entry.impact],['Следующее действие',entry.next_action||(entry.action!==text?entry.action:'')],
    ['Уточнить у автора',entry.question],['Возможная формулировка',entry.proposed_wording],['Ограничение',entry.proposal_warning]
  ].filter(([,v])=>v).map(([label,v])=>`<p><b>${label}</b><br>${esc(v)}</p>`).join('');
  return `<details class="finding" id="finding-${index}"><summary><span>${esc(title)}
    ${key||label?`<small>${key||esc(label)}</small>`:''}</span></summary>
    <p>${esc(text)}</p>${detail}
    ${entry.source_value!=null?`<p>В таблице: ${shownValue(entry.before)} · В источнике: ${shownValue(entry.source_value)}</p>`:''}
    ${refs(verified)}
    ${entry.semantic_review?`<details><summary>Результат перепроверки</summary><p>${esc(entry.semantic_review.reason)}</p>${refs(entry.semantic_review.evidence)}</details>`:''}
    ${entry.unverified_candidate?rawDetails('Исходный вывод · не подтверждён',entry.unverified_candidate):''}
    ${casePlan(plan)}
  </details>`;
}

function advancedDrafts(r,out){
  if(!out.drafts?.length&&!out.changes?.length)return '';
  const changes=(out.changes||[]).map(c=>`<tr><td>${sourceButton({...c,source_sha256:r.source_hashes[c.file]})}
    <small>${esc(c.column)}</small></td><td>${shownValue(c.before)}</td><td>${shownValue(c.after)}</td>
    <td>${c.source?sourceButton({...c.source,source_sha256:r.source_hashes[c.source.file]}):'Правило ключа'}</td></tr>`).join('');
  const drafts=out.drafts.map((d,i)=>{
    const status=r.decisions[d.draft_id]?.decision;
    const label={approved:'Принят',rejected:'Отклонён'}[status]||'Ожидает решения';
    const download='/api/draft/download?'+new URLSearchParams({run:r.run_id,draft:d.draft_id,sha256:d.sha256});
    const act=(decision,text)=>status===decision?'':`<button class="button" data-decision="${decision}" data-draft="${i}">${text}</button>`;
    return `<div class="draft-actions"><div><strong>${esc(d.file)}</strong><small>${esc(label)} · версия ${esc(d.revision)}</small></div>
      ${out.export_eligible&&r.sources_current?act('approved','Принять')+act('rejected','Отклонить')+
        (status==='approved'?`<a class="button" href="${esc(download)}" download>Скачать CSV</a>`:''):'<small>Эту версию нельзя скачать.</small>'}</div>`;
  }).join('');
  return `<section><h3>Исправления</h3>${drafts}
    <details><summary>Сравнить ячейки · ${out.changes.length}</summary><div class="csv-scroll">
    <table><thead><tr><th>Ячейка</th><th>Было</th><th>Стало</th><th>Источник</th></tr></thead><tbody>${changes}</tbody></table></div></details></section>`;
}
let advancedRequest=0, activeJob=null;
function paintAdvanced(heading,repairs){
  const sequence=++advancedRequest;
  const rid=params.get('run')||overview.reviews.find(r=>r.mode===params.get('mode'))?.run_id;
  activeJob=null;
  if(!rid){
    $('result').innerHTML=heading+advancedOverview();
    if($('repairs'))$('repairs').checked=repairs;
    return;
  }
  $('result').innerHTML=heading+'<div id="inspection" class="inspection"></div>';
  const container=$('inspection');
  const back=`<a class="plain" href="${link()}">${icon('back')}Все проверки</a>`;
  container.innerHTML=back+spinner;
  api('/api/run?id='+encodeURIComponent(rid)).then(r=>{
    if(sequence!==advancedRequest||!container.isConnected)return;
    if(r.case_id!==id)throw Error('Этот запуск относится к другому кейсу.');
    activeJob=r;
    const out=r.result?.outcome;
    const heading=`<div class="report-head">${back}<button class="plain" data-log>${icon('trace')}Журнал</button></div>
      <h2>${esc(modes[r.mode])}</h2>
      <p class="small">${esc(stages[out?.status]||stages[r.state])} · ${fmtDate(r.created_at)} · ${esc(r.result?.model||info.models[r.mode])}</p>`;
    const notice=r.sources_current?'':'<p class="notice">Материалы изменились. Это результат предыдущей версии.</p>';
    if(!out){
      container.innerHTML=heading+notice+(r.state==='running'?`<p class="splash">${spinner}${esc(stages[r.stage]||stages.running)}</p>`:'<p>Не удалось завершить запуск. Откройте журнал для подробностей.</p>');
      return;
    }
    const entries=out.document_checks||out.recommendations||(r.mode==='spread'?[out]:[]);
    const baseline=out.baseline?`<p class="notice">Базовая точность: ${esc(out.baseline.accuracy)} · верных прогнозов ${esc(out.baseline.correct)} из ${esc(out.baseline.validation_records)}. Прогноз большинства: ${esc(out.baseline.prediction)}.</p>`:'';
    const extra=['coverage','review_stages','grounding_audits','audit_decisions','aspect_coverage','limitations'].filter(k=>out[k]!=null);
    container.innerHTML=heading+notice+baseline+advancedDrafts(r,out)+
      (entries.length?`<div class="inspection-search"><h3 id="found-count">Результаты · ${entries.length}</h3>
      <label class="search">${icon('search')}<input id="find-result" type="search" placeholder="Найти в результатах" aria-label="Найти в результатах"></label></div>
      ${entries.map((v,i)=>findingDetails(r,v,i)).join('')}<p id="nothing-found" hidden>Совпадений нет</p>`:
      '<p>'+(out.status==='checked'?'В проверенном объёме замечаний нет.':'Нет достаточных данных для вывода.')+'</p>')+
      (out.findings_truncated?'<p class="notice">Показана только часть замечаний.</p>':'')+
      (extra.length?rawDetails('Охват проверки и основания',Object.fromEntries(extra.map(k=>[k,out[k]]))):'');
    const search=$('find-result');
    if(search)search.oninput=()=>{
      let count=0;
      for(const el of container.querySelectorAll('.finding')){
        el.hidden=!el.textContent.toLowerCase().includes(search.value.trim().toLowerCase());
        if(!el.hidden)count++;
      }
      $('nothing-found').hidden=!!count;
      $('found-count').textContent=search.value.trim()?'Найдено: '+count+' из '+entries.length:'Результаты · '+entries.length;
    };
    const focused=$('finding-'+params.get('index'));
    if(focused){focused.open=true;focused.scrollIntoView({block:'start'});}
  }).catch(err=>{if(sequence===advancedRequest)container.innerHTML=back+'<p class="notice">'+esc(err.message)+'</p>';});
}
async function advancedAction(b){
  if(b.hasAttribute('data-log'))return showRun(activeJob.run_id);
  if(b.hasAttribute('data-copy')){
    const area=b.previousElementSibling, status=b.nextElementSibling;
    try{await navigator.clipboard.writeText(area.value);status.textContent='Скопировано';}
    catch{area.focus();area.select();status.textContent='Нажмите ⌘C или Ctrl+C';}
    return;
  }
  busy=true;b.disabled=true;$('error').hidden=true;
  const old=b.innerHTML;
  b.innerHTML=spinner+' Проверяем…';
  try{
    if(b.dataset.decision){
      const d=activeJob.result.outcome.drafts[Number(b.dataset.draft)];
      await api('/api/draft/decision',{run_id:activeJob.run_id,draft_id:d.draft_id,sha256:d.sha256,decision:b.dataset.decision});
    }else{
      const mode=b.dataset.review;
      if(mode==='spread')await api('/api/review',{case_id:id});
      else await api('/api/runs/start',{case_id:id,mode,allow_repairs:mode==='tables'&&!!$('repairs')?.checked});
    }
    await refresh();
  }finally{b.disabled=false;b.innerHTML=old;busy=false;}
}
