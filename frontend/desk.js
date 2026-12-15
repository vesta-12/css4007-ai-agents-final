'use strict';
const $ = id => document.getElementById(id);
const esc = x => String(x ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths = {
  sidebar:'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M9 4v16',
  plus:'M5 12h14M12 5v14', close:'M6 6l12 12M6 18 18 6', check:'m4 12 5 5L20 6',
  arrow:'M4 12h15m-6-6 6 6-6 6', right:'m10 6 6 6-6 6',
  file:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4',
  table:'M3 4h18v16H3zM3 10h18M3 15h18M10 10v10',
  folder:'M3 7q0-2 2-2h5l2 2h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2zM3 10h18',
  upload:'M12 15V3M7 8l5-5 5 5M4 14v5q0 1 2 1h12q2 0 2-1v-5',
  download:'M12 3v12M7 10l5 5 5-5M4 14v5q0 1 2 1h12q2 0 2-1v-5',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  lock:'M6 10h12v10H6zM8 10V7a4 4 0 1 1 8 0v3M12 14v2',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  sliders:'M4 7h6m4 0h6M4 17h10m4 0h2M10 5h4v4h-4zM14 15h4v4h-4z',
  trace:'M3 5h5v5H3zM16 14h5v5h-5zM6 10v4q0 3 3 3h7M12 5h8M12 9h6',
  attention:'M12 3 2 20h20zM12 9v4M12 16v.2', edit:'m4 16-1 5 5-1L21 7l-4-4zM14 6l4 4',
  question:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 5 2l-2 2v1M12 17v.2',
  retry:'M4 11a8 8 0 1 1 2 7M4 5v6h6'
};
const icon = n=>`<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[n]}"/></svg>`;
document.querySelectorAll('[data-icon]').forEach(el=>el.outerHTML=icon(el.dataset.icon));
let cases=[], info, overview, flow, bundle, uploads=[], busy=false, updateTimer, drawerToken=0;
let choices=new Map();
const id = new URLSearchParams(location.search).get('case');
const link = (extra='') => '/workspace?case='+encodeURIComponent(id)+extra;
const desk = key => '/?case='+encodeURIComponent(key);
const modes={documents:'Условия и данные',tables:'Проверка таблиц',spread:'Расчёт спреда'};
const stages={...modes, planning:'Изучаем состав кейса', inventory:'Состав материалов', configuring:'Сохраняем правило сверки',
  confirm_mapping:'Правило подтверждено',skip_mapping:'Сверка пропущена',finish:'Сводка подготовлена', queued:'Начинаем проверку',
  reading:'Читаем материалы',requirements:'Сравниваем условия с данными', verifying:'Проверяем выводы по источникам',
  correcting_analysis:'Уточняем спорные выводы',reasoning:'Выбираем следующее действие',checking:'Сверяем записи',
  repairing:'Готовим исправленную копию',tool_complete:'Получен результат инструмента', discovering:'Изучаем файлы',
  finished:'Проверка завершена',failed:'Проверка прервана',running:'Идёт проверка',waiting:'Нужно подтверждение',
  checked:'Проверено',needs_input:'Есть замечания',partial:'Проверка неполная',stale:'Версия изменилась',not_started:'Не запускалась'};
const fmtDate=t=>t?new Date(t*1000).toLocaleString('ru',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'';
const plural=(n,one,two,many)=> n+' '+(n%100>=11&&n%100<=14?many:n%10===1?one:n%10>=2&&n%10<=4?two:many);
const fileCount=n=>plural(n,'файл','файла','файлов');
const flag = (fn)=>async(...args)=>{try{await fn(...args);}catch(e){fail(e);}};
function fail(e) {
  $('error').textContent=e.message||'Не удалось выполнить действие.';
  $('error').hidden=false;$('load').hidden=true;
  $('error').scrollIntoView({block:'nearest'});
}
async function request(url,body){
  const response=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json','X-BondScope-Action':'review'},body:JSON.stringify(body)}:{});
  if(!response.ok) throw Error((await response.json()).error||'Сервер отклонил запрос.');
  return response;
}
const api=async(...a)=>(await request(...a)).json();
function renderNav(){
  const query=$('search').value.toLowerCase().trim();
  const filtered=cases.filter(c=>c.name.toLowerCase().includes(query));
  const group=(label,items)=>items.length?`<h3>${label}</h3>${items.map(c=>`<a class="nav-link" href="${desk(c.id)}" title="${esc(c.name)}" ${c.id===id?'aria-current="page"':''}>${icon('folder')}<span>${esc(c.name)}</span></a>`).join('')}`:'';
  $('cases').innerHTML=group('Мои кейсы',filtered.filter(c=>c.id.startsWith('upload_')).sort((a,b)=>b.added-a.added))+
    group('Примеры',filtered.filter(c=>!c.id.startsWith('upload_')))||'<p class="small">Кейсов не найдено</p>';
  if(!id)$('new').setAttribute('aria-current','page');
}
function toggleMenu(){
  const narrow=matchMedia('(max-width: 800px)').matches;
  $('layout').classList.toggle('toggle');
  $('shade').hidden=!(narrow&&$('layout').classList.contains('toggle'));
}
matchMedia('(max-width: 800px)').addEventListener('change',()=>{
  $('shade').hidden=true;
  $('layout').classList.remove('toggle');
});
$('search').oninput=renderNav;
$('menu').onclick=$('shade').onclick=toggleMenu;
document.addEventListener('keydown',e=>{
  if($('drawer').open)return;
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){
    e.preventDefault();
    if($('sidebar').getBoundingClientRect().right<=0)toggleMenu();
    $('search').focus();
  }else if(e.key==='Escape'&&!$('shade').hidden)toggleMenu();
});

const roles={brief:'Условия',rubric:'Критерии',dictionary:'Словарь данных',data:'Таблица',attachment:'Приложение'};
const detect=n=>/\.csv$/i.test(n)?'data':/rubric|критери/i.test(n)?'rubric':/dictionary|словар|описание данных/i.test(n)?'dictionary':/brief|услов|положение|задание/i.test(n)?'brief':'attachment';
function renderFiles(){
  $('selected').hidden=!uploads.length;
  $('drop').classList.toggle('compact',!!uploads.length);
  $('drop').innerHTML=uploads.length?icon('plus')+'Добавить материалы':emptyDrop;
  $('start').disabled=!uploads.length||busy;
  $('file-list').innerHTML=uploads.map(({name,role},i)=>`<div class="file-row">${icon(role==='data'?'table':'file')}<strong title="${esc(name)}">${esc(name)}</strong>
    <select aria-label="Роль файла ${esc(name)}" data-role="${i}">${Object.entries(roles).map(([k,v])=>`<option value="${k}" ${k===role?'selected':''}>${v}</option>`).join('')}</select>
    <button class="icon-btn" data-remove="${i}" aria-label="Убрать ${esc(name)}">${icon('close')}</button></div>`).join('');
}
const emptyDrop=$('drop').innerHTML;
$('file-list').onchange=e=>{if(e.target.matches('select'))uploads[e.target.dataset.role].role=e.target.value;};
$('file-list').onclick=e=>{
  const btn=e.target.closest('[data-remove]');
  if(!btn||busy)return;
  uploads.splice(+btn.dataset.remove,1);
  if(!uploads.length)$('name').value='';
  renderFiles();
};
const encode=file=>new Promise((resolve,reject)=>{
  const reader=new FileReader();
  reader.onload=()=>resolve(reader.result.split(',')[1]);
  reader.onerror=()=>reject(Error('Не удалось открыть файл.'));
  reader.readAsDataURL(file);
});
const add=flag(async list=>{
  if(!list.length||busy)return;
  busy=true;$('error').hidden=true;$('start').disabled=true;
  try{
    const zip=list.length===1&&/\.zip$/i.test(list[0].name);
    if(list.some(f=>!f.size||!/\.(md|txt|docx|csv)$/i.test(f.name)&&!zip||f.size>(zip?5242880:512000))||list.length>20)
      throw Error('Выберите один ZIP до 5 МБ или до 20 файлов MD, TXT, DOCX, CSV по 500 КБ каждый.');
    const items=zip?(await api('/api/unpack',{content:await encode(list[0])})).files:
      await Promise.all(list.map(async f=>({name:f.name.normalize('NFC'),content:await encode(f)})));
    const combined=[...uploads,...items.map(f=>({...f,role:detect(f.name)}))];
    if(new Set(combined.map(f=>f.name.toLowerCase())).size!==combined.length)throw Error('В подборке повторяются имена файлов.');
    if(combined.length>20||combined.reduce((s,f)=>s+atob(f.content).length,0)>5242880)throw Error('Лимит: 20 файлов и 5 МБ на кейс.');
    if(!$('name').value.trim()){
      const brief=combined.find(f=>f.role==='brief'&&/\.(md|txt)$/i.test(f.name));
      const heading=brief?new TextDecoder().decode(Uint8Array.from(atob(brief.content.slice(0,600)),c=>c.charCodeAt(0))).match(/^#\s+([^·|\n\r]+)/m)?.[1]:'';
      $('name').value=(heading||list[0].name.replace(/\.\w+$/,'').replace(/[_ -](?:materials|материалы)$/i,'')).trim().slice(0,100);
    }
    uploads=combined;
  }finally{busy=false;renderFiles();}
});
$('drop').onclick=()=>$('files').click();
$('files').onchange=e=>{add([...e.target.files]);e.target.value='';};
for(const event of ['dragover','dragleave','drop']) $('upload').addEventListener(event,e=>{
  e.preventDefault();$('drop').classList.toggle('over',event==='dragover');
  if(event==='drop')add([...e.dataTransfer.files]);
});
$('start').onclick=flag(async()=>{
  if(busy)return;
  busy=true;$('start').disabled=true;$('error').hidden=true;
  try{
    const name=$('name').value.trim()||'Новый кейс';
    const {id:key}=await api('/api/cases/import',{name,files:uploads});
    try{await api('/api/flow/start',{case_id:key,allow_repairs:$('drafts').checked});}
    catch(e){sessionStorage.setItem('desk-error-'+key,e.message);}
    location.assign(desk(key));
  }catch(e){busy=false;renderFiles();throw e;}
});


const row=(n,label,attrs,count='')=>`<button class="row" ${attrs}>${icon(n)}<span>${esc(label)}</span>${count!==''?`<b>${esc(count)}</b>`:''}${icon('right')}</button>`;
const tag=(n,label)=>`<span class="tag">${icon(n)}${esc(label)}</span>`;
const refs=items=>(items||[]).map(r=>`<blockquote><a href="${link('&file='+encodeURIComponent(r.file)+'&line='+encodeURIComponent(r.line)+(r.source_sha256?'&sha256='+encodeURIComponent(r.source_sha256):''))}">${esc(r.file)} · ${esc(r.line)}</a>${esc(r.quote)}</blockquote>`).join('');
const groups={problems:['Противоречия','attention'],missing_inputs:['Недостающие данные','file'],questions:['Вопросы к организатору','question']};
const eventsLink='<button id="trace" class="plain">'+icon('trace')+'Как проходила проверка</button>';
const workspaceLink=()=>`<a class="plain" href="${link()}">${icon('sliders')}Расширенный режим</a>`;
const spinner='<i class="spinner"></i>';
const canMap=()=>overview.capabilities.can_configure&&!overview.capabilities.tables;
const numberOfFiles=()=>info.materials.filter(f=>!/^_otk_/.test(f.file)).length;
const mapLink=()=>`<a class="button" href="${link('&mapping')}">Настроить вручную</a>`;
function waitView(){
  const p=flow.suggestion,c=p.configuration;
  return `<div class="card"><h2>Использовать этот источник?</h2>
    <p>Заполнять только пропуски в <strong>${esc(c.target)}</strong> при единственном совпадении с <strong>${esc(c.source)}</strong>.</p>
    <div class="mapping"><span>Из источника</span><span></span><span>В копию</span>
    <strong>${esc(c.source_value)}</strong>${icon('arrow')}<strong>${esc(c.target_value)}</strong></div>
    <p class="small">Ключ: ${c.key_pairs.map(k=>esc(k.target)).join(' + ')} · Значения: ${c.allowed_values.map(esc).join(', ')}</p>
    ${c.trim_column?`<p class="small">Убирать внешние пробелы в ${esc(c.trim_column)} только без конфликтов.</p>`:''}
    <details><summary>Поля и основания</summary>${c.key_pairs.map(k=>`<p>${esc(k.source)} → ${esc(k.target)}</p>`).join('')}${refs(p.evidence)}</details>
    <div class="actions"><button class="primary" id="confirm">Подтвердить и продолжить</button><button class="plain" id="skip">Без сверки</button></div></div>
    <div class="actions">${mapLink()}${workspaceLink()}</div>`;
}
function progressView(){
  const plan=flow.plan?.length?flow.plan:['planning'];
  return `<div class="card progress" role="status"><h2>${spinner} ${esc(stages[flow.detail]||stages[flow.stage]||'Проверяем кейс')}</h2>
    <p class="small">Эту страницу можно закрыть. Проверка продолжится, пока работает локальный сервер.</p>
    ${[...plan,'finish'].map(mode=>`<div class="phase">${flow.runs?.[mode]?icon('check'):flow.stage===mode?spinner:'<i></i>'}${esc(mode==='finish'?'Сводка результатов':stages[mode])}</div>`).join('')}</div>
    <div class="links">${eventsLink}</div>`;
}
function paint(){
  const repairsAllowed=$('repairs')?.checked??true;
  $('load').hidden=true;$('result').hidden=false;
  const o=overview, m=o.metrics;
  const heading=`<h1>${esc(info.name)}</h1><p class="lead">${fileCount(numberOfFiles())}${o.history.length?' · Последний запуск '+fmtDate(o.history[0].created_at):''}</p>`;
  if(flow.state==='running'||flow.state==='waiting'){
    $('result').innerHTML=heading+(flow.state==='running'?progressView():waitView());
    return;
  }
  const partial=!o.counts_complete||canMap()||flow.state==='failed';
  const pending=bundle.drafts.some(d=>!d.approved);
  const count=Object.keys(groups).reduce((n,k)=>n+(m[k].value||0),0);
  const done=o.reviews.some(r=>r.state==='finished');
  const unstarted=o.status==='not_started';
  const failed=flow.state==='failed'||o.reviews.some(r=>r.state==='failed'||r.status==='failed');
  const diagnosis=failed?'Проверка прервана':o.status==='not_started'?'Кейс добавлен':
    o.status==='running'?'Идёт отдельная проверка':o.reviews.some(r=>r.state==='stale')?'Материалы изменились':
    partial?'Проверка неполная':count?'Есть замечания':'Проверка завершена';
  const first=o.findings.find(f=>f.mode==='documents'&&!f.verification_pending)||o.findings[0];
  const message=failed?(done?'Часть проверок не завершилась. Ниже — доступные результаты.':'Проверка не завершилась. Материалы сохранены, их не нужно загружать заново.'):
    unstarted?'ОТК проверит условия и данные. Оригиналы останутся без изменений.':
    first?first.title:partial?'Не все этапы завершены. Откройте ход проверки, чтобы увидеть подробности.':'В пределах выполненных проверок замечаний нет.';
  const exportable=done&&o.status!=='running'&&!failed;
  const retry=o.reviews.some(r=>r.state==='failed'||r.status==='partial'||r.status==='failed');
  const startButton=`<button id="run" class="${unstarted||!exportable?'primary':'button'}" ${o.status==='running'?'disabled':''}>${icon(unstarted?'arrow':'retry')}${unstarted?'Проверить кейс':retry?'Доделать проверку':'Проверить снова'}</button>`;
  const changes=bundle.changes.length;
  const texts=bundle.text_groups||[];
  const deadline=texts.find(group=>group.options.length===2&&first?.mode==='documents'&&group.index===first.index);
  const picked=deadline&&choices.get(deadline.index);
  const statusHead=`<div class="summary-top">${tag(unstarted?'folder':partial?'clock':count?'attention':'check',diagnosis)}
    ${count?`<span class="small">${partial?'Найдено: ':''}${plural(count,'замечание','замечания','замечаний')}</span>`:''}</div>`;
  $('result').innerHTML=heading+`<div class="card">${statusHead}
    <h2 class="focus">${esc(message)}</h2>
    ${first?.action&&!failed?`<p class="advice">${esc(first.action)}</p>`:''}
    ${first&&!failed?'<button class="text-btn" id="first">Посмотреть основания '+icon('arrow')+'</button>':''}
    ${deadline?`<div class="time-options" role="group" aria-label="Согласовать время сдачи">
      ${deadline.options.map(o=>`<button class="button" data-time="${o.id}" data-index="${deadline.index}" aria-pressed="${picked===o.id}">${esc(o.label)}</button>`).join('')}
      ${picked?'<button class="plain" data-time="" data-index="'+deadline.index+'">Отменить</button>':'<small>Выберите время для копии</small>'}</div>`:''}
    ${changes?row('edit',pending?'Исправления в копии':'Принятые исправления','id="diff"',changes):''}
    ${texts.length?row('file',choices.size?'Текстовые правки · выбрано '+choices.size:'Предложения по тексту','id="texts"',texts.length):''}
    ${choices.size?'<p class="small">Текст изменится только в ZIP. Новую версию нужно проверить повторно.</p>':''}
    <div class="actions">${exportable?`<button id="zip" class="primary">${icon('download')}${pending||choices.size?'Принять правки и скачать ZIP':partial||count?'Скачать рабочий ZIP':'Скачать кейс'}</button>`:''}
    ${startButton}</div>
    ${exportable&&pending&&(partial||count)?'<p class="small">В комплекте останутся открытые замечания. Штамп отразит статус проверки.</p>':''}
    ${!unstarted?'<details class="run-settings"><summary>Настройки запуска</summary>':''}
    <label class="check"><input type="checkbox" id="repairs" checked>Подготовить исправления в копии</label>
    ${!unstarted?'</details>':''}</div>
    ${done&&canMap()?`<div class="notice">Сверка таблиц не настроена. ${mapLink()}</div>`:''}
    ${done?`<section class="groups"><h2>Что требует внимания</h2>
      ${Object.entries(groups).filter(([k])=>m[k].value!==0).map(([k,[label,n]])=>row(n,label,'data-group="'+k+'"',m[k].value??'—')).join('')||
      '<p class="small">Открытых замечаний нет.</p>'}
      ${partial?'<p class="small">Показаны только найденные замечания. Прочерк означает, что итог ещё неизвестен.</p>':''}</section>`:''}
    <div class="links">${o.history.length?eventsLink:''}${done?`<a class="plain" href="/api/report/download?case=${encodeURIComponent(id)}">${icon('download')}Отчёт</a>`:''}${workspaceLink()}</div>`;
  $('repairs').checked=repairsAllowed;
  if($('first'))$('first').onclick=()=>showIssues(first.group,first);
}
async function refresh(){
  clearTimeout(updateTimer);
  const was=bundle?.token;
  ({overview,flow,package:bundle}=await api('/api/desk?case='+encodeURIComponent(id)));
  if(was!==bundle.token){
    const saved=JSON.parse(sessionStorage.getItem('otk-edits-'+bundle.token)||'[]');
    choices=new Map(saved.filter(([i,k])=>(bundle.text_groups||[]).some(g=>g.index===i&&g.options.some(o=>o.id===k))));
  }
  paint();
  if(flow.state==='running'||overview.status==='running')updateTimer=setTimeout(poll,1100);
}
async function poll(){
  try{
    const latest=await api('/api/flow?case='+encodeURIComponent(id));
    if(latest.state!=='running')return await refresh();
    if(latest.detail!==flow.detail||latest.stage!==flow.stage){ flow=latest;paint(); }
    else flow=latest;
    updateTimer=setTimeout(poll,1100);
  }catch(e){fail(e);}
}

function drawer(title,content){
  $('drawer-title').textContent=title;$('drawer-content').innerHTML=content;
  if(!$('drawer').open)$('drawer').showModal();
  $('drawer-content').scrollTop=0;
  return ++drawerToken;
}
$('close').onclick=()=>$('drawer').close();
$('drawer').onclose=()=>drawerToken++;
$('drawer').onclick=e=>{if(e.target===$('drawer')&&e.clientX<$('drawer').getBoundingClientRect().left)$('drawer').close();};
const rawDetails=(title,data)=>`<details><summary>${esc(title)}</summary><pre>${esc(JSON.stringify(data,null,2))}</pre></details>`;
function showIssues(key,one){
  const items=one?[one]:overview.findings.filter(f=>f.group===key);
  const groupsByTitle=new Map();
  for(const f of items){
    const key=f.mode==='tables'?f.title:f.run_id+'-'+f.index;
    if(!groupsByTitle.has(key))groupsByTitle.set(key,[]);
    groupsByTitle.get(key).push(f);
  }
  drawer(groups[key][0],[...groupsByTitle.values()].map((list,i)=>{
    const f=list[0];
    return `<details class="issue" ${i?'':'open'}><summary>${esc(f.title)}${list.length>1?' · '+list.length:''}</summary>
      <p>${esc(f.text)}</p>${f.action?`<p><b>Что сделать</b><br>${esc(f.action)}</p>`:''}
      ${refs(f.evidence)}
      ${list.map((item,j)=>`<a class="inline" href="${link('&run='+item.run_id+'&mode='+item.mode+'&index='+item.index)}">${list.length===1?'Открыть в проверке':'Открыть запись '+(j+1)} ${icon('arrow')}</a>`).join('')}</details>`;
  }).join('')||'Откройте расширенный режим для проверки полного списка.');
}
function showChanges(){
  drawer('Исправления в копии',bundle.changes.map(c=>`<article><strong>${esc(c.column)} · строка ${esc(c.line??c.row+2)}</strong>
    <p class="small">${esc(c.file)}</p><p><code>${esc(JSON.stringify(c.before))}</code> → <code>${esc(JSON.stringify(c.after))}</code></p>
    ${c.source?`<p>Источник: ${esc(c.source.file)} · ${esc(c.source.line)}</p>`:''}
    <details><summary>Основание</summary>${refs(c.evidence)}</details></article>`).join('')+`<a class="inline" href="${link()}">Управление черновиками ${icon('arrow')}</a>`);
}
function history(){
  const h=overview.history.slice();
  if(flow.current_run&&!h.some(r=>r.run_id===flow.current_run))h.unshift({run_id:flow.current_run,mode:flow.stage,state:'running'});
  drawer('Как проходила проверка',`<h3>Этапы</h3>
    ${(flow.steps||[]).map(s=>rawDetails(stages[s.stage]||s.stage,s)).join('')||'<p class="small">Детали сохранены в отдельных запусках.</p>'}
    <h3>История запусков</h3>${h.map(r=>row('clock',modes[r.mode]+' · '+(r.sources_current===false?'Предыдущая версия':stages[r.state]),'data-run="'+esc(r.run_id)+'"',fmtDate(r.created_at))).join('')}`);
}
async function showRun(rid){
  const seq=drawer('Ход проверки',spinner);
  try{
    const r=await api('/api/run?id='+encodeURIComponent(rid));
    if(seq!==drawerToken)return;
    const result=r.result||{},out=result.outcome||{},events=r.events||[];
    const trace=events.map((evt,i)=>{
      const step=evt.event;
      return `<div class="step"><em>${i+1}</em>${step?rawDetails(step.tool,step):`<span>${esc(stages[evt.stage]||evt.stage)}</span>`}</div>`;
    }).join('');
    drawer(modes[r.mode],`<button class="text-btn" data-back>← Все запуски</button>
      <p>${esc(stages[out.status]||stages[r.state])} · ${esc(result.model||info.models[r.mode])}</p>
      ${trace||'<p class="small">Журнал шагов не сохранён.</p>'}
      ${!events.some(e=>e.event)&&result.trace?rawDetails('Вызовы инструментов',result.trace):''}
      ${out.coverage?rawDetails('Охват материалов',out.coverage):''}
      ${out.grounding_audits?rawDetails('Проверка цитат и выводов',out.grounding_audits):''}
      <p class="small">${r.state==='running'?'Проверка продолжается':'Причина остановки: '+esc(result.stop_reason||r.error||r.state)}</p>
      ${r.state==='finished'?`<a class="inline" href="${link('&run='+rid+'&mode='+r.mode)}">Полный результат ${icon('arrow')}</a>`:''}`);
  }catch(e){if(seq===drawerToken)drawer('Ход проверки',esc(e.message));}
}
$('drawer-content').onclick=e=>{
  if(e.target.closest('[data-back]'))history();
  const b=e.target.closest('[data-run]');if(b)showRun(b.dataset.run);
};

$('result').addEventListener('click',flag(async e=>{
  const b=e.target.closest('button');
  if(!b||busy)return;
  if(b.hasAttribute('data-time')){
    if(b.dataset.time)choices.set(+b.dataset.index,b.dataset.time);
    else choices.delete(+b.dataset.index);
    sessionStorage.setItem('otk-edits-'+bundle.token,JSON.stringify([...choices]));
    paint();
    return;
  }
  if(b.dataset.group)return showIssues(b.dataset.group);
  if(b.id==='trace')return history();
  if(b.id==='texts')return showTexts();
  if(b.id==='diff')return showChanges();
  if(!['run','confirm','skip','zip'].includes(b.id))return;
  busy=true;b.disabled=true;$('error').hidden=true;
  try{
    if(b.id==='zip'){
      const response=await request('/api/package',{case_id:id,token:bundle.token,approve_drafts:!!bundle.drafts.length,text_ids:[...choices.values()]});
      const a=document.createElement('a');a.href=URL.createObjectURL(await response.blob());
      a.download='ОТК — '+info.name+'.zip';a.click();sessionStorage.setItem('otk-edits-'+bundle.token,JSON.stringify([...choices]));setTimeout(()=>URL.revokeObjectURL(a.href),30000);
    }else if(b.id==='run'){
      await api('/api/flow/start',{case_id:id,allow_repairs:$('repairs').checked,focused_retry:overview.reviews.some(r=>r.state==='failed'||r.status==='partial'||r.status==='failed')});
    }else{
      await api('/api/flow/resume',{case_id:id,flow_id:flow.flow_id,decision:b.id==='skip'?'skip':flow.suggestion.preview_id});
    }
    await refresh();
  }finally{busy=false;b.disabled=false;}
}));
const init=flag(async()=>{
  cases=(await api('/api/cases')).cases;
  renderNav();
  if(!id){$('load').hidden=true;$('upload').hidden=false;return;}
  info=await api('/api/case?case='+encodeURIComponent(id));
  document.title=info.name+' · ОТК.ai';
  $('crumb').textContent=info.name;
  $('top-actions').innerHTML=`<a href="${link('&file=')}" class="plain">${icon('folder')}Материалы <b>${numberOfFiles()}</b></a>
    <button id="past" class="icon-btn" title="История проверок" aria-label="История проверок">${icon('clock')}</button>`;
  $('past').onclick=()=>{if(overview)history();};
  await refresh();
  const prior=sessionStorage.getItem('desk-error-'+id);
  if(prior){sessionStorage.removeItem('desk-error-'+id);fail(Error(prior));}
});
init();

function showTexts(){
  const content=bundle.text_groups.map(g=>{
    const selected=choices.get(g.index);
    const options=g.options.map(o=>`<label class="choice">
      <input type="radio" name="edit-${g.index}" value="${o.id}" data-edit="${g.index}" ${selected===o.id?'checked':''}>
      <span><strong>${esc(o.label)}</strong><small>${esc(o.file)} · строка ${o.line}</small>
      <span class="before">${esc(o.before)}</span><span class="after">${esc(o.after)}</span></span></label>`).join('');
    return `<article><strong>${esc(g.title)}</strong>${options}
      <label class="choice"><input type="radio" name="edit-${g.index}" value="" data-edit="${g.index}" ${selected?'':'checked'}>Оставить как есть</label></article>`;
  }).join('');
  drawer('Предложения по тексту',`<p class="small">Выберите изменения для скачиваемой копии. Оригиналы и результаты проверки сохранятся.</p>${content}
    <div class="drawer-bottom"><button class="primary" id="texts-done">Готово</button></div>`);
  $('texts-done').onclick=()=>$('drawer').close();
}
$('drawer-content').addEventListener('change',e=>{
  const el=e.target;
  if(!el.matches('input[data-edit]'))return;
  if(el.value)choices.set(+el.dataset.edit,el.value);
  else choices.delete(+el.dataset.edit);
  sessionStorage.setItem('otk-edits-'+bundle.token,JSON.stringify([...choices]));
  paint();
});
