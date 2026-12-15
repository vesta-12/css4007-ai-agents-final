let importSelection=[];
let importInProgress=false;
const importRoles={brief:'Условия',rubric:'Критерии',dictionary:'Описание данных',data:'Таблица',attachment:'Доп. материал'};

async function loadWorkspaceCase(id){
  state.info=await api('/api/case?case='+encodeURIComponent(id));
  state.job=null;state.runError=null;state.restoring=null;state.report=null;state.overview=null;state.overviewFilter='all';
  $('desk-link').href='/?case='+encodeURIComponent(id);
  $('case-select').value=id;sessionStorage.setItem('otk-case',id);
  updateCaseMenu(state.cases);selectCaseCheck();
  $('case-crumb').textContent=state.info.name;$('total').textContent=names().length;
  document.title=state.info.name+' · ОТК.ai';$('progress').textContent='';
  switchMode('overview');
}

function overviewMetric(o,key){
  const m=o?.metrics?.[key]||{value:null,state:'incomplete'};
  return {value:m.value??'—',hint:m.state==='not_applicable'?'Не применяется':m.state==='incomplete'?(m.value==null?'Итог не установлен':'Пока найдено; проверка неполная'):'В актуальных результатах'};
}

function overviewEmptyTitle(o,filter){
  if(o.status==='not_started')return 'Начните с проверки условий';
  if(!o.counts_complete)return 'Итог по этой группе ещё не установлен';
  return filter&&filter!=='all'?'В этой группе замечаний не найдено':'В выполненных проверках замечаний не найдено';
}

function overviewList(){
  const categories=[['all','Все замечания'],['problems','Проблемы и противоречия'],['missing_inputs','Недостающие данные'],['questions','Вопросы и уточнения']];
  const needle=$('searchbox').value.trim().toLowerCase();
  $('items').innerHTML=categories.filter(([,name])=>name.toLowerCase().includes(needle)).map(([key,name])=>'<button class="row '+((state.overviewFilter||'all')===key?'selected':'')+'" data-filter="'+key+'"><span><strong>'+name+'</strong><small>'+(key==='all'?'Результаты последних проверок':esc(overviewMetric(state.overview,key).value)+' · '+esc(overviewMetric(state.overview,key).hint))+'</small></span></button>').join('');
  $('items').querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>{state.overviewFilter=b.dataset.filter;overviewList();paintOverview();});
}

async function renderOverview(renderToken){
  $('thread').textContent='Собираем обзор…';
  $('context-title').textContent='О кейсе';
  $('details-body').innerHTML='<section><h3>Материалы</h3>'+names().map(n=>fileRow(n,'ref')).join('')+'</section><section><h3>Как читать обзор</h3><p class="muted">Обзор собирается из результатов проверок без нового обращения к модели. Завершённая проверка не означает автоматическую готовность к публикации.</p></section>';
  bindFiles($('details-body'));
  try{
    const data=await api('/api/overview?case='+encodeURIComponent(state.info.id));
    if(renderToken!==renderId||state.mode!=='overview')return;
    state.overview=data;overviewList();paintOverview();
  }catch(err){if(renderToken===renderId)$('thread').textContent=err.message;}
}

function paintOverview(){
  if(state.mode!=='overview'||!state.overview)return;
  const o=state.overview;
  const statuses={not_started:'Готов к первой проверке',running:'Проверка выполняется',partial:'Проверка неполная',needs_attention:'Нужны решения организатора',reviewed:'Проверки завершены в указанном объёме'};
  const modes={documents:'Условия и данные',tables:state.info.id==='attendance_demo'?'Baseline посещаемости':'Сопоставление таблиц',spread:'Расчёт спреда'};
  const reviewState=r=>r.state==='stale'?'Материалы или правила изменились':r.state==='not_started'?'Ещё не запускалась':r.state==='running'?'Выполняется':r.state==='failed'?'Запуск остановлен':(outcomeNames[r.status]||'Результат сохранён');
  let html='<div class="overview-heading"><span class="eyebrow">ОБЗОР КЕЙСА</span><h1>'+esc(state.info.name)+'</h1><p class="muted">'+names().length+' материалов · '+esc(statuses[o.status])+'</p></div>';
  html+='<div class="overview-report"><a class="secondary" href="'+esc('/api/report/download?'+new URLSearchParams({case:state.info.id}))+'" download="'+esc('otk-'+state.info.id+'-report.html')+'">Скачать отчёт</a><span class="muted">HTML · выводы, цитаты и исправления · без нового анализа</span></div>';
  html+='<div class="overview-metrics">' +[['problems','проблем'],['missing_inputs','пробелов в данных'],['questions','вопросов'],['draft_cells','правок в черновиках']].map(([key,label])=>{const m=overviewMetric(o,key);return '<div><strong>'+m.value+'</strong><span>'+label+'</span><small class="muted">'+esc(m.hint)+'</small></div>';}).join('')+'</div>';
  if(!o.counts_complete&&o.status!=='not_started')html+='<div class="note" role="status"><strong>Проверка ещё не дала полного результата.</strong><p>'+(o.pending_review_count?'Выводов на ручной проверке: '+o.pending_review_count+'. Они учтены в вопросах; наличие проблемы ещё не подтверждено. ':'')+'Прочерк не означает отсутствие проблем. Откройте проверку, чтобы увидеть сохранённые выводы и ограничения.</p></div>';
  html+='<section class="overview-section"><h2>Проверки</h2><div class="review-cards">'+o.reviews.map(r=>'<article class="review-card"><div><h3>'+esc(modes[r.mode])+'</h3><p>'+esc(reviewState(r))+'</p>'+(r.archived?'<small>Сохранённый запуск</small>':'')+'</div><div class="review-buttons">'+(r.run_id?'<button class="secondary" data-open-run="'+esc(r.run_id)+'" data-mode="'+r.mode+'">Открыть</button>':'')+'<button class="'+(r.run_id?'secondary':'primary')+'" data-start-mode="'+r.mode+'" '+(state.busy||o.status==='running'||(r.mode==='tables'&&!o.capabilities.tables)?'disabled':'')+'>Проверить</button></div></article>').join('')+'</div></section>';
  if(o.capabilities.can_configure)html+='<div class="mapping-entry"><p>Укажите, какие записи и значения подтверждают друг друга.</p><button class="secondary" id="configure-mapping" '+(state.busy?'disabled':'')+'>'+(o.capabilities.tables?'Правила сопоставления':'Настроить сопоставление')+'</button></div>';
  if(o.capabilities.has_csv&&!o.capabilities.tables)html+='<p class="note">Таблицы доступны в материалах и анализе условий. Для автоматического сопоставления нужно отдельно задать ключи и подтверждающий источник; для этого кейса правила ещё не настроены.</p>';
  if(o.reviews.some(r=>r.state==='stale'))html+='<p class="note">Есть результаты по прежней версии материалов или правил. Они сохранены в истории и не включены в счётчики актуальных замечаний.</p>';
  if(o.next_steps?.length)html+='<section class="overview-section"><h2>С чего начать</h2><p class="muted">Сначала ключи, правила и основания; затем уточнение данных и разрешённые исправления. Порядок рекомендован, задачи никому не назначены.</p><ol class="action-order">'+o.next_steps.slice(0,5).map(p=>'<li><strong>'+esc(p.title)+'</strong><p>'+esc(p.next_action)+'</p><small>'+esc(p.owner)+' · '+esc(p.context)+'</small><button class="back" data-open-run="'+esc(p.run_id)+'" data-mode="'+p.mode+'" data-index="'+p.index+'">План и основания →</button></li>').join('')+'</ol>'+(o.next_steps.length>5?'<p class="muted">Показаны первые 5 из '+o.next_steps.length+' действий. Полный план — в проверках и скачиваемом отчёте.</p>':'')+'</section>';
  const findings=o.findings.filter(f=>!state.overviewFilter||state.overviewFilter==='all'||f.group===state.overviewFilter);
  const groupNames={problems:'Проблема',missing_inputs:'Не хватает данных',questions:'Нужно уточнить'};
  html+='<section class="overview-section"><h2>Что требует внимания</h2>';
  html+=findings.length?findings.map(f=>'<article class="overview-finding"><span class="tag">'+(f.verification_pending?'На проверке':groupNames[f.group])+'</span><h3>'+esc(f.title)+'</h3><p>'+esc(f.text)+'</p>'+(f.action?'<p class="muted"><strong>Следующее действие.</strong> '+esc(f.action)+'</p>':'')+'<button class="back" data-open-run="'+esc(f.run_id)+'" data-mode="'+f.mode+'" data-index="'+f.index+'">Открыть замечание и источники →</button></article>').join(''):'<div class="overview-empty"><strong>'+esc(overviewEmptyTitle(o,state.overviewFilter))+'</strong><p>'+(o.status==='not_started'?'Агент сопоставит требования с материалами. Здесь появятся выводы и следующие действия.':'Учитывайте выполненные проверки и их ограничения; ещё не запущенные проверки не считаются пройденными.')+'</p></div>';
  html+='</section>';
  if(o.counts.draft_cells)html+='<div class="note"><h3>Исправления находятся в черновиках</h3><p>'+o.counts.draft_cells+' изменений ячеек · '+o.counts.approved_drafts+' принятых версий. Исходники сохранены. Откройте проверку таблиц для сравнения версий. Перед скачиванием сохранённой версии программа проверяет исходники, правила и исправления без нового обращения к модели.</p></div>';
  if(o.history.length)html+='<details class="run-log"><summary>История проверок · '+o.history.length+'</summary>'+o.history.map(r=>'<div><span>'+esc(modes[r.mode])+' · '+esc(new Date(r.created_at*1000).toLocaleString('ru-RU'))+(r.sources_current?'':' · прежние материалы')+'</span><button class="back" data-open-run="'+esc(r.run_id)+'" data-mode="'+r.mode+'">Открыть</button></div>').join('')+'</details>';
  html+='<p class="muted overview-note">'+o.notes.map(esc).join(' ')+'</p>';
  $('thread').innerHTML=runningNotice()+html;
  if($('configure-mapping'))$('configure-mapping').onclick=openMapping;
  $('thread').querySelectorAll('[data-open-run]').forEach(b=>{b.disabled=state.busy;b.onclick=()=>openWorkspaceRun(b.dataset.openRun,b.dataset.mode,b.dataset.index);});
  $('thread').querySelectorAll('[data-start-mode]').forEach(b=>b.onclick=async()=>{if(state.busy)return;state.check=b.dataset.startMode;state.job=null;state.runError=null;state.restoring=null;state.mode='checks';await render();await run();});
}

async function openWorkspaceRun(id,mode,index){
  try{
    const job=await api('/api/run?id='+encodeURIComponent(id));
    if(job.case_id!==state.info.id)throw Error('Результат относится к другому кейсу.');
    state.check=mode;state.job=job;state.mode='checks';
    if(mode==='spread')state.report={...job.result.outcome,status:job.result.outcome.report_status};
    sessionStorage.setItem('otk-run-'+state.info.id+'-'+mode,id);
    await render();
    if(index!==undefined){const finding=$('finding-'+index);const plan=finding?.querySelector('.next-step');if(plan)plan.open=true;finding?.scrollIntoView({block:'center',behavior:'smooth'});}
    if(job.state==='running'){state.busy=true;await pollRun(id);state.busy=false;render();}
  }catch(err){$('progress').textContent=err.message;state.busy=false;}
}

function renderImportSelection(){
  $('import-file-list').innerHTML=importSelection.map((item,index)=>'<div class="import-file"><div><strong title="'+esc(item.file.name)+'">'+esc(item.file.name)+'</strong><small>'+Math.ceil(item.file.size/1024)+' КБ</small></div><select aria-label="Роль файла '+esc(item.file.name)+'" data-role-index="'+index+'">'+Object.entries(importRoles).map(([key,label])=>'<option value="'+key+'" '+(key===item.role?'selected':'')+'>'+label+'</option>').join('')+'</select><button type="button" data-remove-file="'+index+'" aria-label="Убрать '+esc(item.file.name)+'">'+icon('close')+'</button></div>').join('');
  $('import-file-list').querySelectorAll('[data-remove-file]').forEach(b=>b.onclick=()=>{if(importInProgress)return;importSelection.splice(Number(b.dataset.removeFile),1);renderImportSelection();});
  $('import-file-list').querySelectorAll('[data-role-index]').forEach(s=>s.onchange=()=>{importSelection[Number(s.dataset.roleIndex)].role=s.value;});
}

function addImportFiles(files){
  if(importInProgress)return;
  $('import-error').textContent='';
  for(const file of files){
    if(!/\.(md|txt|csv|docx)$/i.test(file.name)||file.size>512000||!file.size){$('import-error').textContent='Нужны непустые MD, TXT, CSV или DOCX до 500 КБ.';continue;}
    if(importSelection.some(x=>x.file.name.normalize('NFC').toLowerCase()===file.name.normalize('NFC').toLowerCase())){$('import-error').textContent='Файл с таким именем уже добавлен.';continue;}
    if(importSelection.length>=20||importSelection.reduce((n,x)=>n+x.file.size,0)+file.size>5*1024*1024){$('import-error').textContent='Лимит: 20 файлов и 5 МБ на кейс.';break;}
    const role=/\.csv$/i.test(file.name)?'data':/rubric|критери/i.test(file.name)?'rubric':/dictionary|словар|описание/i.test(file.name)?'dictionary':/brief|услов|положение/i.test(file.name)?'brief':'attachment';
    importSelection.push({file,role});
  }
  renderImportSelection();
}

function setupImportUI(){
  const dialog=$('import-dialog');
  $('add-case').onclick=()=>{if(state.busy)return;importSelection=[];renderImportSelection();$('import-name').value='';$('import-error').textContent='';dialog.showModal();$('import-name').focus();};
  const close=()=>{if(!importInProgress)dialog.close();};
  $('close-import').onclick=close;$('cancel-import').onclick=close;
  dialog.addEventListener('cancel',e=>{if(importInProgress)e.preventDefault();});
  $('import-files').onchange=e=>{addImportFiles(e.target.files);e.target.value='';};
  const drop=$('drop-zone');
  drop.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('import-files').click();}};
  drop.ondragover=e=>{e.preventDefault();drop.classList.add('dragging');};
  drop.ondragleave=()=>drop.classList.remove('dragging');
  drop.ondrop=e=>{e.preventDefault();drop.classList.remove('dragging');addImportFiles(e.dataTransfer.files);};
  $('import-form').onsubmit=async e=>{
    e.preventDefault();if(importInProgress)return;
    if(!importSelection.length){$('import-error').textContent='Добавьте материалы кейса.';return;}
    importInProgress=true;$('submit-import').disabled=true;$('submit-import').textContent='Сохраняем…';$('import-error').textContent='';
    try{
      const files=await Promise.all(importSelection.map(item=>new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve({name:item.file.name.normalize('NFC'),role:item.role,content:String(reader.result).split(',')[1]});reader.onerror=()=>reject(Error('Не удалось прочитать файл.'));reader.readAsDataURL(item.file);})));
      const imported=await postJSON('/api/cases/import',{name:$('import-name').value.trim(),files});
      state.cases=(await api('/api/cases')).cases;setupCaseMenu(state.cases);dialog.close();await loadWorkspaceCase(imported.id);
    }catch(err){$('import-error').textContent=err.message;}
    finally{importInProgress=false;$('submit-import').disabled=false;$('submit-import').textContent='Добавить кейс';}
  };
}
