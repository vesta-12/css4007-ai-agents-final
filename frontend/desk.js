'use strict';
const $ = id => document.getElementById(id);
const esc = x => String(x ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths = {
  sidebar:'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M9 4v16',
  plus:'M5 12h14M12 5v14', close:'M6 6l12 12M6 18 18 6', check:'m4 12 5 5L20 6',
  back:'m14 6-6 6 6 6', arrow:'M4 12h15m-6-6 6 6-6 6', right:'m10 6 6 6-6 6',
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
const params = new URLSearchParams(location.search);
const id = params.get('case');
const advanced = location.pathname==='/workspace';
const link = (extra='') => '/workspace?case='+encodeURIComponent(id)+extra;
const desk = key => '/?case='+encodeURIComponent(key);
const modes={documents:'Условия и данные',tables:'Проверка таблиц',spread:'Расчёт спреда'};
const stages={...modes, balance_exhausted:'Исчерпан баланс или лимит расходов API',skipped:'Этап пропущен',
  planning:'Изучаем состав кейса', inventory:'Состав материалов', configuring:'Сохраняем правило сверки',
  confirm_mapping:'Правило подтверждено',skip_mapping:'Сверка пропущена',finish:'Сводка подготовлена', queued:'Начинаем проверку',
  reading:'Читаем материалы',requirements:'Сравниваем условия с данными', verifying:'Проверяем выводы по источникам',
  correcting_analysis:'Уточняем спорные выводы',reasoning:'Выбираем следующее действие',checking:'Сверяем записи',
  retrying:'Повторяем запрос после временного сбоя',repairing:'Готовим исправленную копию',tool_complete:'Получен результат инструмента', discovering:'Изучаем файлы',
  finished:'Проверка завершена',failed:'Проверка прервана',running:'Идёт проверка',waiting:'Нужно подтверждение',
  reviewed:'Проверка завершена',needs_attention:'Есть замечания',checked:'Проверено',needs_input:'Есть замечания',partial:'Проверка неполная',stale:'Версия изменилась',not_started:'Не запускалась'};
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
  const group=(label,items)=>items.length?`<h3>${label}</h3>${items.map(c=>`<a class="nav-link" href="${desk(c.id)}" title="${esc(c.name)}" ${c.id===id?'aria-current="page"':''}>${icon(c.copy?'file':'folder')}<span>${esc(c.name)}</span>${c.copy?`<small class="copy-id">Копия · ${esc(c.copy.slice(0,4))}</small>`:''}</a>`).join('')}`:'';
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
  $('upload-summary').textContent=fileCount(uploads.length)+' · Проверить состав и роли';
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
    $('upload-files').open=combined.length<=3;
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
const sourceButton=({file,line,source_sha256})=>`<button class="source-ref" data-file="${esc(file)}" data-line="${Number(line)}" data-hash="${esc(source_sha256)}">${esc(file)} · строка ${esc(line)}${icon('right')}</button>`;
const refs=items=>(items||[]).map(r=>`<blockquote>${sourceButton(r)}${esc(r.quote)}</blockquote>`).join('');
const groups={problems:['Противоречия','attention'],missing_inputs:['Недостающие данные','file'],questions:['Вопросы к организатору','question']};
const eventsLink='<button id="trace" class="plain">'+icon('trace')+'Как проходила проверка</button>';
const workspaceLink=()=>`<a class="plain" href="${link()}">${icon('sliders')}Расширенный режим</a>`;
const spinner='<i class="spinner"></i>';
const canMap=()=>overview.capabilities.can_configure&&!overview.capabilities.tables;
const internalFile=name=>['_otk_reconciliation.md','_otk_import_scope.md'].includes(name);
const numberOfFiles=()=>info.materials.filter(f=>!internalFile(f.file)).length;
const mapLink=()=>`<button class="plain" data-map>${icon('sliders')}${flow.state==='waiting'?'Изменить правило':'Настроить сверку'}</button>`;
function waitView(){
  const p=flow.suggestion,c=p.configuration, readOnly=flow.repairs===false;
  return `<div class="card"><h2>Использовать этот источник?</h2>
    ${p.hypothesis?'<p>Связь найдена по полям и описанию. Подтвердите, что этому источнику можно доверять. При сомнениях выберите «Без сверки».</p>':''}
    <p>${readOnly?'Только сверка, без изменений. Сравнить':'Заполнять только пропуски в'} <strong>${esc(c.target)}</strong> при единственном совпадении с <strong>${esc(c.source)}</strong>.</p>
    <div class="mapping"><span>Из источника</span><span></span><span>${readOnly?'Для сверки':'В копию'}</span>
    <strong>${esc(c.source_value)}</strong>${icon('arrow')}<strong>${esc(c.target_value)}</strong></div>
    <p class="small">Ключ: ${c.key_pairs.map(k=>esc(k.target)).join(' + ')} · Значения: ${c.allowed_values?c.allowed_values.map(esc).join(', '):'числовая цена'}</p>
    <p>${readOnly?'Исправления отключены':plural(p.repairable_now,'правка доступна','правки доступны','правок доступно')+' сразу'} · ${p.needs_decision} на уточнении</p>
    ${!readOnly&&c.trim_column?`<p class="small">Убирать внешние пробелы в ${esc(c.trim_column)} только без конфликтов.</p>`:''}
    <details><summary>Поля и основания</summary>${c.key_pairs.map(k=>`<p>${esc(k.source)} → ${esc(k.target)}</p>`).join('')}${refs(p.evidence)}</details>
    <div class="actions"><button class="primary" id="confirm">Подтвердить и продолжить</button><button class="plain" id="skip">Без сверки</button></div></div>
    <div class="actions">${mapLink()}${eventsLink}</div>`;
}
function progressView(){
  const plan=flow.plan?.length?flow.plan:['planning'];
  return `<div class="card progress" role="status"><h2>${spinner} ${esc(stages[flow.detail]||stages[flow.stage]||'Проверяем кейс')}</h2>
    <p class="small">Эту страницу можно закрыть. Проверка продолжится, пока работает локальный сервер.</p>
    ${[...plan,'finish'].map(mode=>`<div class="phase">${flow.runs?.[mode]?icon('check'):flow.stage===mode?spinner:'<i></i>'}${esc(mode==='finish'?'Сводка результатов':stages[mode])}</div>`).join('')}</div>
    <div class="links">${eventsLink}</div>`;
}
function paint(){
  const repairsAllowed=$('repairs')?.checked??flow.repairs??!info.revision;
  $('load').hidden=true;$('result').hidden=false;
  const o=overview, m=o.metrics;
  const heading=versionLinks()+`<h1>${esc(info.revision?.base||info.name)}</h1><p class="lead">${fileCount(numberOfFiles())}${o.history.length?' · Последний запуск '+fmtDate(o.history[0].created_at):''}</p>`;
  if(flow.state==='running'||flow.state==='waiting'){
    $('result').innerHTML=heading+(flow.state==='running'?progressView():waitView());
    return;
  }
  if(advanced){paintAdvanced(heading,repairsAllowed);return;}
  if(o.status==='running'){
    const running=o.reviews.find(r=>r.state==='running');
    $('result').innerHTML=heading+`<div class="card progress" role="status"><h2>${spinner} ${esc(modes[running.mode])}</h2><p>Результаты появятся здесь.</p></div><div class="links">${eventsLink}</div>`;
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
  const blockedFile=o.capabilities?.csv_profiles?.find(p=>p.state==='invalid'||(p.state==='empty'&&!p.paired));
  const message=o.balance_exhausted?'На счёте API закончились средства или исчерпан лимит расходов.':
    failed?(done?'Часть проверок не завершилась. Ниже — доступные результаты.':'Проверка не завершилась. Материалы сохранены, их не нужно загружать заново.'):
    unstarted?'ОТК проверит условия и данные. Оригиналы останутся без изменений.':
    blockedFile?(blockedFile.state==='empty'?'В файле '+blockedFile.file+' есть только заголовки. Добавьте строки данных.':'Не удалось прочитать '+blockedFile.file+'. Проверьте формат CSV.'):
    first?first.title:partial?'Не все этапы завершены. Откройте ход проверки, чтобы увидеть подробности.':'В пределах выполненных проверок замечаний нет.';
  const exportable=done&&o.status!=='running'&&!failed;
  const retry=o.reviews.some(r=>r.state==='failed'||r.status==='partial'||r.status==='failed');
  const startButton=`<button id="run" class="${unstarted||!exportable?'primary':'button'}" ${o.status==='running'?'disabled':''}>${icon(unstarted?'arrow':'retry')}${unstarted?'Проверить кейс':retry?'Доделать проверку':'Проверить снова'}</button>`;
  const changes=bundle.changes.length;
  const texts=bundle.text_groups||[];
  const editCount=changes+choices.size;
  const deadline=texts.find(group=>group.options.length===2&&first?.mode==='documents'&&group.index===first.index);
  const picked=deadline&&choices.get(deadline.index);
  const statusHead=`<div class="summary-top">${tag(unstarted?'folder':partial?'clock':count?'attention':'check',diagnosis)}
    ${count?`<span class="small">${partial?'Найдено: ':''}${plural(count,'замечание','замечания','замечаний')}</span>`:''}</div>`;
  $('result').innerHTML=heading+versionSummary(count,!partial&&done)+`<div class="card">${statusHead}
    <h2 class="focus">${esc(message)}</h2>
    ${o.balance_exhausted?'<p class="advice" role="status">Материалы и результаты завершённых этапов сохранены. Пополните баланс или увеличьте лимит, затем нажмите «Доделать проверку».</p>':''}
    ${first?.action&&!failed&&!blockedFile&&!o.balance_exhausted?`<p class="advice">${esc(first.action)}</p>`:''}
    ${first&&!failed&&!blockedFile&&!o.balance_exhausted?'<button class="text-btn" id="first">Посмотреть основания '+icon('arrow')+'</button>':''}
    ${deadline?`<div class="time-options" role="group" aria-label="Согласовать время сдачи">
      ${deadline.options.map(o=>`<button class="button" data-time="${o.id}" data-index="${deadline.index}" aria-pressed="${picked===o.id}">${esc(o.label)}</button>`).join('')}
      ${picked?'<button class="plain" data-time="" data-index="'+deadline.index+'">Отменить</button>':'<small>Выберите время для копии</small>'}</div>`:''}
    ${changes?row('edit',pending?'Исправления в копии':'Принятые исправления','id="diff"',changes):''}
    ${texts.length?row('file',choices.size?'Текстовые правки · выбрано '+choices.size:'Предложения по тексту','id="texts"',choices.size?'':texts.length):''}
    <div class="actions">
      ${exportable&&editCount?`<button class="${choices.size?'primary':'button'}" id="recheck">${icon('retry')}Проверить копию</button>`:''}
      ${exportable?`<button id="zip" class="${choices.size?'button':'primary'}">${icon('download')}${pending||choices.size?'Принять и скачать ZIP':partial||count?'Скачать рабочий ZIP':'Скачать кейс'}</button>`:''}
      ${!exportable||!editCount||retry?startButton:''}</div>
    ${exportable&&editCount?`<p class="small">В копии: ${plural(editCount,'правка','правки','правок')}. ${choices.size?'Чтобы обновить выводы после правок текста, проверьте копию.':'Оригиналы сохранятся.'}</p>`:''}
    ${!unstarted?'<details class="run-settings"><summary>Настройки запуска</summary>':''}
    ${exportable&&editCount&&!retry?startButton.replace('Проверить снова','Проверить текущую версию'):''}
    <label class="check"><input type="checkbox" id="repairs" checked>Подготовить исправления в копии</label>
    ${!unstarted?'</details>':''}</div>
    ${done&&canMap()?`<div class="notice">Сверка таблиц не настроена. ${mapLink()}</div>`:''}
    ${done?`<section class="groups"><h2>Что требует внимания</h2>
      ${Object.entries(groups).filter(([k])=>m[k].value!==0).map(([k,[label,n]])=>row(n,label,'data-group="'+k+'"',m[k].value??'—')).join('')||
      '<p class="small">Открытых замечаний нет.</p>'}
      ${partial?'<p class="small">Показаны только найденные замечания. Прочерк означает, что итог ещё неизвестен.</p>':''}</section>`:''}
    <div class="links">${o.history.length?eventsLink:''}${done?`<button class="plain" id="view-report">${icon('file')}Отчёт</button>`:''}${workspaceLink()}</div>`;
  $('repairs').checked=repairsAllowed;
  if($('first'))$('first').onclick=()=>showIssues(first.group,first);
}
async function refresh(){
  clearTimeout(updateTimer);
  const was=bundle?.token;
  ({overview,flow,package:bundle}=await api('/api/desk?case='+encodeURIComponent(id)));
  if(was!==bundle.token){
    const saved=JSON.parse(sessionStorage.getItem('otk-edits-'+id)||'[]');
    choices=new Map(saved.filter(([i,k])=>(bundle.text_groups||[]).some(g=>g.index===i&&g.options.some(o=>o.id===k))));
  }
  paint();
  syncLivePanel();
  if(flow.state==='running'||overview.status==='running')updateTimer=setTimeout(poll,1100);
}
async function poll(){
  try{
    const latest=await api('/api/flow?case='+encodeURIComponent(id));
    if(latest.state!=='running'||latest.current_run!==flow.current_run||latest.stage!==flow.stage)return await refresh();
    const changed=latest.detail!==flow.detail, newEvents=latest.event_count!==flow.event_count;
    flow=latest;
    if(changed)paint();
    if(changed||newEvents)syncLivePanel();
    updateTimer=setTimeout(poll,1100);
  }catch(e){fail(e);}
}

let livePanel=null;
function syncLivePanel(){
  if(!$('drawer').open||!livePanel)return;
  if(livePanel==='history')showHistory(true);
  else showRun(livePanel,true);
}
function drawer(title,content,panel=null,preserve=false){
  const body=$('drawer-content');
  const keep=preserve&&panel===livePanel&&$('drawer').open;
  const top=keep?body.scrollTop:0;
  const opened=keep?[...body.querySelectorAll('details')].map(d=>d.open):[];
  const focused=keep?[...body.querySelectorAll('summary')].indexOf(document.activeElement):-1;
  $('drawer-title').textContent=title;body.innerHTML=content;
  livePanel=panel;
  if(!$('drawer').open)$('drawer').showModal();
  if(keep){
    body.querySelectorAll('details').forEach((d,i)=>{if(opened[i])d.open=true;});
    if(focused>=0)body.querySelectorAll('summary')[focused]?.focus({preventScroll:true});
  }
  body.scrollTop=top;
  return ++drawerToken;
}
$('close').onclick=()=>$('drawer').close();
$('drawer').onclose=()=>drawerToken++;
$('drawer').onclick=e=>{if(e.target===$('drawer')&&e.clientX<$('drawer').getBoundingClientRect().left)$('drawer').close();};
const rawDetails=(title,data)=>`<details><summary>${esc(title)}</summary><pre>${esc(JSON.stringify(data,null,2))}</pre></details>`;
function showIssues(key,one){
  const items=one?[one]:overview.findings.filter(f=>f.group===key);
  drawer(groups[key][0],items.map((f,i)=>{
    const list=f.members||[f];
    const targets=list.filter(m=>m.file&&m.line).map(m=>m.file+':'+m.line);
    const label=[...new Set(targets)].join(', ');
    const citations=refs(f.evidence);
    const sources=f.evidence?.length>3?'<details class="issue-origins"><summary>Источники · '+f.evidence.length+'</summary>'+citations+'</details>':citations;
    const links=list.map(item=>{
      const name=modes[item.mode]+(item.file?' · '+item.file+':'+item.line:'');
      return '<a class="inline" href="'+link('&run='+encodeURIComponent(item.run_id)+'&mode='+item.mode+'&index='+item.index)+'">'+esc(name)+' '+icon('arrow')+'</a>';
    }).join('');
    return `<details class="issue" ${i?'':'open'}><summary>${esc(f.title)}${label?'<span class="issue-location">'+esc(label)+'</span>':''}</summary>
      <p>${esc(f.text)}</p>${f.action?`<p><b>Что сделать</b><br>${esc(f.action)}</p>`:''}
      ${sources}
      ${list.length>1?'<details class="issue-origins"><summary>Исходные наблюдения · '+list.length+'</summary>'+links+'</details>':links}</details>`;
  }).join('')||'Откройте расширенный режим для проверки полного списка.');
}
function showChanges(){
  drawer('Исправления в копии',bundle.changes.map(c=>`<article><strong>${esc(c.column)} · строка ${esc(c.line??c.row+2)}</strong>
    <p class="small">${esc(c.file)}</p><p><code>${esc(JSON.stringify(c.before))}</code> → <code>${esc(JSON.stringify(c.after))}</code></p>
    ${c.source?`<p>Источник: ${sourceButton(c.source)}</p>`:''}
    <details><summary>Основание</summary>${refs(c.evidence)}</details></article>`).join('')+`<a class="inline" href="${link('&mode=tables')}">Черновики в расширенном режиме ${icon('arrow')}</a>`);
}
function showHistory(preserve=false){
  const h=overview.history.slice();
  if(flow.current_run&&!h.some(r=>r.run_id===flow.current_run))h.unshift({run_id:flow.current_run,mode:flow.stage,state:'running'});
  const current=new Set([...overview.reviews.map(r=>r.run_id),flow.current_run].filter(Boolean));
  const previous=h.filter(r=>!current.has(r.run_id));
  const runRow=r=>{
    const review=overview.reviews.find(item=>item.run_id===r.run_id);
    const state=r.sources_current===false?'Предыдущая версия':
      review?.balance_exhausted?stages.balance_exhausted:stages[review?.status]||stages[r.state]||r.state;
    return row('clock',modes[r.mode]+' · '+state,'data-run="'+esc(r.run_id)+'"',fmtDate(r.created_at));
  };
  const steps=flow.steps||[];
  const profiles=steps.find(s=>s.stage==='inventory')?.csv_profiles||[];
  drawer('Как проходила проверка',`
    ${steps.length?`<h3>Последний маршрут · LangGraph</h3>
      ${steps.map(s=>{
        const label=stages[s.stage]||s.stage;
        const detail=s.stage==='inventory'?s.plan.map(k=>modes[k]).join(', '):
          s.stop_reason==='balance_exhausted'&&s.stage!=='finish'?
            (s.status==='skipped'?'Пропущено · ':'')+stages.balance_exhausted:
          s.skipped?.length?'Пропущено: '+s.skipped.map(k=>modes[k]).join(', '):stages[s.status];
        return rawDetails(detail?label+' · '+detail:label,s);
      }).join('')}`:''}
    ${flow.state==='running'||flow.state==='waiting'?'<p class="small">'+esc(stages[flow.detail]||stages[flow.state])+'</p>':''}
    ${profiles.length?
      '<h3>Исходные таблицы</h3>'+profiles.map(p=>
        '<p><b>'+esc(p.file)+'</b><br><span class="small">'+(p.state==='invalid'?'Ошибка чтения':
        'Строк: '+p.rows+' · Столбцов: '+p.columns+' · Пустых ячеек: '+p.blanks+' · Повторов строк: '+p.repeats)+'</span></p>').join(''):''}
    <h3>Проверки в сводке</h3>
    ${h.filter(r=>current.has(r.run_id)).map(runRow).join('')||'<p class="small">Нет доступных запусков.</p>'}
    ${previous.length?`<details><summary>Ранние запуски · ${previous.length}</summary>${previous.map(runRow).join('')}</details>`:''}`,'history',preserve);
}
const stopLabels={model_finished:'Проверка завершена',step_limit:'Достигнут лимит шагов',tool_limit:'Достигнут лимит вызовов',
  repeated_tool_failure:'Инструмент повторно вернул ошибку',api_error:'Ошибка подключения к модели',
  verification_incomplete:'Не все выводы удалось подтвердить',invalid_model_output:'Ответ модели не прошёл проверку'};
const toolLabels={list_materials:'Список материалов',find_evidence:'Поиск оснований',inspect_table:'Сверка таблиц',
  repair_table:'Исправление в копии',run_baseline:'Базовая проверка'};
function toolSummary(step){
  const value=step.result||{},args=step.arguments||{};
  if(value.status==='error')return 'Ошибка · '+(value.error||step.tool);
  if(step.tool==='list_materials'&&value.materials)return fileCount(value.materials.length)+' с учётом служебных';
  if(step.tool==='find_evidence')return [args.file_id,args.query].filter(Boolean).join(' · ');
  if(step.tool==='inspect_table'&&value.findings)return 'Версия '+value.revision+' · '+(value.findings_truncated?'не менее ':'')+plural(value.findings.length,'замечание','замечания','замечаний');
  if(step.tool==='repair_table'&&value.diff?.length>1)return plural(value.diff.length,'правка','правки','правок')+' · '+value.diff[0].column;
  const change=value.diff?.[0];
  if(step.tool==='repair_table'&&change)return 'Строка '+change.line+' · '+change.column+': '+JSON.stringify(change.before)+' → '+JSON.stringify(change.after);
  return value.status||'';
}
function toolStep(step,index){
  return `<div class="step"><em>${index+1}</em><details><summary>${esc(toolLabels[step.tool]||step.tool)}
    <small>${esc(toolSummary(step))}</small></summary>
    <p class="small">${esc(step.tool)} · шаг модели ${esc(step.model_step)}</p>
    <h3>Аргументы</h3><pre>${esc(JSON.stringify(step.arguments,null,2))}</pre>
    <h3>Результат</h3><pre>${esc(JSON.stringify(step.result,null,2))}</pre>
    </details></div>`;
}
async function showRun(rid,preserve=false){
  const seq=preserve?++drawerToken:drawer('Ход проверки',spinner);
  const back='<button class="text-btn" data-back>← Все запуски</button>';
  try{
    const r=await api('/api/run?id='+encodeURIComponent(rid));
    if(seq!==drawerToken)return;
    const result=r.result||{},out=result.outcome||{},events=r.events||[];
    const calls=events.map(e=>e.event).filter(Boolean);
    if(!calls.length&&Array.isArray(result.trace))calls.push(...result.trace);
    const trace=calls.length?calls.map(toolStep).join(''):
      out.review_stages?.length?out.review_stages.map(s=>rawDetails(s.title,s)).join(''):
      events.map((evt,i)=>`<div class="step"><em>${i+1}</em><span>${esc(stages[evt.stage]||evt.stage)}</span></div>`).join('');
    const summary=[stages[out.status]||stages[r.state],result.model||info.models[r.mode],
      calls.length?plural(calls.length,'вызов инструмента','вызова инструментов','вызовов инструментов'):''].filter(Boolean);
    drawer(modes[r.mode],`${back}<p>${esc(summary.join(' · '))}</p>
      ${r.sources_current===false?'<p class="notice">Это предыдущая версия материалов.</p>':''}
      ${trace||'<p class="small">Нет записанных шагов.</p>'}
      ${out.coverage?rawDetails('Охват материалов',out.coverage):''}
      ${out.grounding_audits?.length?rawDetails('Проверка цитат и выводов',out.grounding_audits):''}
      ${events.length?rawDetails('Все события · '+events.length,events):''}
      ${r.state==='running'?`<button class="plain" data-run="${esc(rid)}">${icon('retry')}Обновить журнал</button>`:
        `<p class="small">${esc(r.error==='balance_exhausted'?stages.balance_exhausted:stopLabels[result.stop_reason]||result.stop_reason||r.error||stages[r.state])}</p>`}
      ${r.state==='finished'?`<a class="inline" href="${link('&run='+rid+'&mode='+r.mode)}">Полный результат в расширенном режиме ${icon('arrow')}</a>`:''}`,rid,preserve);
  }catch(e){if(seq===drawerToken)drawer('Ход проверки',back+esc(e.message));}
}
$('drawer-content').onclick=e=>{
  if(e.target.closest('[data-back]'))showHistory();
  const b=e.target.closest('[data-run]');if(b)showRun(b.dataset.run);
};

$('result').addEventListener('click',flag(async e=>{
  const b=e.target.closest('button');
  if(!b||busy)return;
  if(b.hasAttribute('data-time')){
    if(b.dataset.time)choices.set(+b.dataset.index,b.dataset.time);
    else choices.delete(+b.dataset.index);
    sessionStorage.setItem('otk-edits-'+id,JSON.stringify([...choices]));
    paint();
    return;
  }
  if(b.matches('[data-review],[data-log],[data-copy],[data-decision]'))return advancedAction(b);
  if(b.hasAttribute('data-map'))return openMapping();
  if(b.dataset.group)return showIssues(b.dataset.group);
  if(b.id==='view-report'){
    $('report-scope').hidden=!choices.size;
    $('report-preview').src='/api/report/view?case='+encodeURIComponent(id);
    $('report-download').href='/api/report/download?case='+encodeURIComponent(id);
    $('report').showModal();return;
  }
  if(b.id==='trace')return showHistory();
  if(b.id==='texts')return showTexts();
  if(b.id==='diff')return showChanges();
  if(!['run','confirm','skip','zip','recheck'].includes(b.id))return;
  busy=true;b.disabled=true;$('error').hidden=true;
  const label=b.innerHTML;
  const selection={case_id:id,token:bundle.token,approve_drafts:!!bundle.drafts.length,text_ids:[...choices.values()]};
  b.innerHTML=spinner+(b.id==='zip'?' Собираем ZIP':b.id==='recheck'?' Готовим копию':' Запускаем…');
  try{
    if(b.id==='recheck'){
      const copy=await api('/api/recheck',selection);
      location.assign(desk(copy.id));return;
    }else if(b.id==='zip'){
      const response=await request('/api/package',selection);
      if(!response.headers.get('content-type')?.includes('application/zip'))throw Error('Сервер не вернул ZIP. Повторите скачивание.');
      const blob=await response.blob();
      if(!blob.size)throw Error('Архив пуст. Повторите скачивание.');
      const a=document.createElement('a');
      a.href=URL.createObjectURL(blob);
      a.download='ОТК — '+info.name+'.zip';
      document.body.append(a);
      a.click();
      a.remove();
      sessionStorage.setItem('otk-edits-'+id,JSON.stringify([...choices]));
      // Keep an explicit download link if the browser blocks automatic saves.
      // The link points to the exact approved bytes, never a second model run.
      const note=document.createElement('div');
      note.setAttribute('role','status');
      note.className='notice';
      a.textContent='Скачать ещё раз';
      a.style.textDecoration='underline';
      note.append('ZIP готов.',a);
      setTimeout(()=>{URL.revokeObjectURL(a.href);note.remove();},60000);
      try{await refresh();}finally{$('zip')?.parentElement.after(note);}
      return;
    }else if(b.id==='run'){
      await api('/api/flow/start',{case_id:id,allow_repairs:$('repairs').checked,focused_retry:overview.reviews.some(r=>r.state==='failed'||r.status==='partial'||r.status==='failed')});
    }else{
      await api('/api/flow/resume',{case_id:id,flow_id:flow.flow_id,decision:b.id==='skip'?'skip':flow.suggestion.preview_id});
    }
    await refresh();
  }finally{busy=false;b.disabled=false;b.innerHTML=label;}
}));
const init=flag(async()=>{
  cases=(await api('/api/cases')).cases;
  renderNav();
  if(!id){$('load').hidden=true;$('upload').hidden=false;return;}
  info=await api('/api/case?case='+encodeURIComponent(id));
  document.title=info.name+' · ОТК.ai';
  $('crumb').textContent=info.name;
  $('top-actions').innerHTML=`<button id="open-files" class="plain" aria-haspopup="dialog">${icon('folder')}Материалы <b>${numberOfFiles()}</b></button>
    <button id="past" class="icon-btn" title="История проверок" aria-label="История проверок">${icon('clock')}</button>`;
  $('open-files').onclick=()=>showMaterials();
  $('past').onclick=()=>{if(overview)showHistory();};
  await refresh();
  if(advanced){
    if(params.has('file'))showMaterials(params.get('file'),Number(params.get('line')),params.get('sha256'));
    else if(params.has('mapping'))await openMapping();
  }
  const prior=sessionStorage.getItem('desk-error-'+id);
  if(prior){sessionStorage.removeItem('desk-error-'+id);fail(Error(prior));}
});
$('close-report').onclick=()=>$('report').close();
setupMappingUI({busy:()=>busy,info:()=>info,suggestion:()=>flow.state==='waiting'?flow.suggestion?.configuration:null,
  error:fail,saved:async()=>{
    const repairs=flow.state==='waiting'?flow.repairs:$('repairs')?.checked??false;
    try{await api('/api/flow/start',{case_id:id,allow_repairs:repairs});}
    finally{await refresh();}
  }});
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
  sessionStorage.setItem('otk-edits-'+id,JSON.stringify([...choices]));
  paint();
});

// Keep the previous drawer (including its scroll position) under the source viewer.
const reader=$('materials'), sourceList=$('source-list'), sourceQuery=$('source-query');
const fileLabels={'brief.md':'Условия','rubric.md':'Критерии','data_dictionary.md':'Словарь данных',
  '_otk_reconciliation.md':'Правила сверки','_otk_import_scope.md':'Состав кейса'};
const isTable=name=>/\.csv$/i.test(name);
const sourceLabel=name=>fileLabels[name]||(/\.docx\.txt$/i.test(name)?'Текст из Word':isTable(name)?'Таблица':'Документ');
const pageSize=100;
let sourceRequest, sourceRows=[], visibleRows=[], columnNames, sourcePage=0, citedLine;
function showMaterials(file,line,hash){
  const names=info.materials.map(m=>m.file);
  const files=names.filter(n=>!internalFile(n)).sort((a,b)=>sourceRank(a)-sourceRank(b));
  function sourceRank(n){return n==='brief.md'?0:n==='rubric.md'?1:n==='data_dictionary.md'?2:isTable(n)?4:3;}
  const extra=names.filter(internalFile);
  const entry=name=>`<button data-file="${esc(name)}" title="${esc(name)}">${icon(isTable(name)?'table':'file')}
    <span>${esc(name.replace(/\.docx\.txt$/i,'.docx'))}<small>${esc(sourceLabel(name))}</small></span></button>`;
  sourceList.innerHTML=files.map(entry).join('')+(extra.length?
    `<details ${extra.includes(file)?'open':''}><summary>Служебные файлы</summary>${extra.map(entry).join('')}</details>`:'');
  $('materials-title').textContent='Материалы · '+files.length;
  reader.classList.toggle('reading',!!file);
  reader.showModal();
  sourceList.scrollTop=0;
  const name=file||files[0]||extra[0];
  if(name)openSource(name,line,hash);
  else sourceList.textContent='Материалов пока нет.';
}
async function openSource(file,line,hash){
  sourceRequest?.abort();
  const req=sourceRequest=new AbortController();
  const buttons=sourceList.querySelectorAll('[data-file]');
  for(const b of buttons){
    if(b.dataset.file===file){
      b.setAttribute('aria-current','true');
      b.scrollIntoView({block:'nearest'});
    }else b.removeAttribute('aria-current');
  }
  $('source-title').textContent=file;
  $('source-count').textContent=sourceLabel(file);
  sourceQuery.value='';sourceQuery.disabled=true;
  $('source-pages').hidden=true;
  $('source-body').innerHTML='<span class="splash" role="status">'+spinner+' Открываем файл…</span>';
  try{
    const params=new URLSearchParams({case:id,name:file});
    if(hash)params.set('sha256',hash);
    const response=await fetch('/api/material?'+params,{signal:req.signal});
    const data=await response.json();
    if(req.signal.aborted)return;
    if(!response.ok)throw Error(data.error||({size_limit:'Файл слишком большой для просмотра.',unsupported:'Формат файла не поддерживается.'})[data.status]||'Не удалось открыть файл.');
    columnNames=data.table?.[0]?.cells;
    sourceRows=columnNames?data.table.slice(1):data.evidence;
    visibleRows=sourceRows;
    citedLine=line;
    const target=line?sourceRows.findIndex(r=>r.line===line):-1;
    sourcePage=Math.max(0,Math.floor(target/pageSize));
    sourceQuery.disabled=sourceRows.length===0;
    renderSource();
  }catch(e){
    if(req.signal.aborted)return;
    $('source-body').innerHTML='<p class="notice" role="alert">'+esc(e instanceof SyntaxError?'Не удалось прочитать файл.':e.message)+'</p>';
  }
}
function renderSource(){
  const body=$('source-body'), count=visibleRows.length, pages=Math.ceil(count/pageSize);
  const rows=visibleRows.slice(sourcePage*pageSize,(sourcePage+1)*pageSize);
  const active=n=>n===citedLine?' class="cited"':'';
  const missing=citedLine&&!(columnNames&&citedLine===1)&&!rows.some(r=>r.line===citedLine);
  const total=columnNames?plural(sourceRows.length,'запись','записи','записей'):plural(sourceRows.length,'строка','строки','строк');
  $('source-count').textContent=sourceQuery.value.trim()?'Найдено: '+count+' из '+sourceRows.length:
    total+(missing?' · Строка из цитаты не найдена':citedLine?' · Строка '+citedLine:'');
  const empty='<p class="small">'+(sourceRows.length?'Совпадений нет.':'Файл не содержит записей.')+'</p>';
  if(columnNames){
    const cell=v=>v===''?'<span class="blank" title="Пустое значение" aria-label="Пустое значение">—</span>':esc(v);
    body.innerHTML=`<table aria-labelledby="source-title"><thead><tr${active(1)}><th scope="col">№</th>${columnNames.map(v=>`<th scope="col">${cell(v)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(r=>`<tr${active(r.line)}><th scope="row">${r.line}</th>${r.cells.map(v=>`<td>${cell(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`+(count?'':empty);
  }else{
    body.innerHTML=rows.map(r=>{
      const heading=r.quote.match(/^(#{1,3})\s+(.+)$/);
      return `<div${active(r.line)}><span>${r.line}</span><p>${heading?`<strong>${esc(heading[2])}</strong>`:esc(r.quote)}</p></div>`;
    }).join('')||empty;
  }
  $('source-pages').hidden=pages<=1;
  $('page-number').textContent=(sourcePage+1)+' / '+pages;
  $('prev-page').disabled=!sourcePage;
  $('next-page').disabled=sourcePage>=pages-1;
  body.scrollTo(0,0);
  body.querySelector('.cited')?.scrollIntoView({block:'center',inline:'nearest'});
}
sourceQuery.oninput=()=>{
  const query=sourceQuery.value.trim().toLowerCase();
  visibleRows=query?sourceRows.filter(r=>(r.cells||[r.quote]).some(v=>v.toLowerCase().includes(query))):sourceRows;
  sourcePage=0;citedLine=null;renderSource();
};
$('prev-page').onclick=()=>{sourcePage--;citedLine=null;renderSource();};
$('next-page').onclick=()=>{sourcePage++;citedLine=null;renderSource();};
$('close-files').onclick=()=>reader.close();
reader.onclose=()=>sourceRequest?.abort();
$('all-files').onclick=()=>{
  reader.classList.remove('reading');
  sourceList.querySelector('[aria-current]')?.focus();
};
sourceList.onclick=e=>{
  const el=e.target.closest('button[data-file]');
  if(!el)return;
  reader.classList.add('reading');
  openSource(el.dataset.file);
  if($('all-files').offsetWidth)$('all-files').focus();
};
document.addEventListener('click',e=>{
  const ref=e.target.closest('.source-ref');
  if(ref)showMaterials(ref.dataset.file,Number(ref.dataset.line),ref.dataset.hash);
});
