"use strict";
const $ = id => document.getElementById(id);
const state = {check:"documents", job:null, info:null, mode:"overview", cases:[], overview:null, file:null, target:null, report:null, busy:false, detail:innerWidth > 1150};
const labels = {"_otk_reconciliation.md":"Правила сопоставления · организатор","_otk_import_scope.md":"Состав загруженного кейса","brief.md":"Задание участникам","brief_kk.md":"Задание · қазақша","brief_en.md":"Задание · English","rubric.md":"Критерии жюри","README.md":"Описание данных","taxonomy.md":"Категории и приоритеты","dataset_profile.md":"Сводка по данным","import_scope.md":"Состав и область импорта","daily_summary.csv":"Дневная сводка","data_dictionary.md":"Словарь полей","trade_register.csv":"Реестр сделок","assignments.csv":"Назначения волонтёров","checkins.csv":"Подтверждения участия"};
const statusNames = {confirmed:"Проблема подтверждена",no_issue:"Расхождений нет",incomplete:"Нужны материалы"};
const esc = x => String(x ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
const icon = (name,cls="") => '<svg aria-hidden="true" class="'+cls+'"><use href="#'+name+'"/></svg>';
const fileIcon = n => '<i class="fileicon '+(n.endsWith(".csv")?"csv":"")+'">'+icon(n.endsWith(".csv")?"grid":"doc")+'</i>';
const title = n => labels[n] || n;
const currentStatus = () => state.report ? statusNames[state.report.status] : "Ожидает запуска";
const badge = () => '<span class="tag '+esc(state.report?.status ?? "")+'">'+esc(currentStatus())+'</span>';
const names = () => state.info.materials.map(x => x.file);
function availableChecks(){
  const checks=[{id:"documents",name:"Условия и данные",sub:state.check==="documents"?workflowStatus():"Проверка требований"}];
  if(state.info.capabilities?.tables) checks.push({id:"tables",name:"Сопоставление таблиц",sub:state.check==="tables"?workflowStatus():"Проверка записей"});
  if(state.info.id==="bondscope") checks.push({id:"spread",name:"Расчёт спреда",sub:currentStatus()});
  return checks;
}
function selectCaseCheck(){
  const saved=sessionStorage.getItem("otk-check-"+state.info.id);
  const checks=availableChecks();
  state.check=checks.some(c=>c.id===saved)?saved:"documents";
  $("check-total").textContent=checks.length;
}
let renderId = 0;
async function api(path, options) {
  const response = await fetch(path,options);
  const body = await response.json();
  if (!response.ok) throw Error(body.error || "Источник недоступен.");
  return body;
}
function setDetails(open) {
  state.detail = open;
  document.querySelector(".shell").classList.toggle("closed",!open);
  $("details-toggle").setAttribute("aria-expanded",String(open));
}
function switchMode(mode,file=null,target=null) {
  if(mode==="files"&&state.mode!=="files")state.backMode=state.mode;
  state.mode=mode;
  state.target=target;
  state.file=mode==="files" ? (file || names().find(n=>n==="brief.md") || names().find(n=>n!=="_otk_import_scope.md") || names()[0]) : null;
  $("searchbox").value="";
  if(innerWidth<=1150) setDetails(false);
  render();
}
function fileRow(n, className="row") {
  return '<button class="'+className+(state.mode==="files" && state.file===n?" selected":"")+'" data-file="'+esc(n)+'" title="'+esc(n)+'">'+fileIcon(n)+'<span class="file-label"><strong>'+esc(title(n))+'</strong>'+(title(n)!==n?'<small>'+esc(n)+'</small>':'')+'</span>'+(className==="ref"?icon("arrow","end"):"")+'</button>';
}
function bindFiles(container) {
  container.querySelectorAll("[data-file]").forEach(b=>b.onclick=()=>switchMode("files",b.dataset.file));
}
function list() {
  if(state.mode==="overview")return overviewList();
  const needle=$("searchbox").value.trim().toLowerCase();
  const block=$("items");
  if(state.mode==="checks"){
    const checks = availableChecks();
    block.innerHTML=checks.filter(c=>(c.name+" "+c.sub).toLowerCase().includes(needle)).map(c=>
      '<button class="row '+(state.check===c.id?'selected':'')+'" data-check="'+c.id+'"><i class="checkicon">'+icon(c.id==="spread"?"spread":"grid")+'</i><span><strong>'+c.name+'</strong><small>'+esc(c.sub)+'</small></span></button>').join("");
    block.querySelectorAll("[data-check]").forEach(b=>b.onclick=async()=>{if(state.busy)return;state.runError=null;state.check=b.dataset.check;sessionStorage.setItem("otk-check-"+state.info.id,state.check);state.job=null;switchMode("checks");await restoreRun();});
  } else block.innerHTML=names().filter(n=>(title(n)+" "+n).toLowerCase().includes(needle)).map(n=>fileRow(n)).join("");
  if(!block.innerHTML) block.innerHTML='<div class="empty">Совпадений нет</div>';
  bindFiles(block);
}
function evidenceButton(item) {
  return '<button class="reference" data-source="'+esc(item.file)+'" data-line="'+Number(item.line)+'">'+
    '<strong>'+esc(title(item.file))+'<span>стр. '+Number(item.line)+'</span></strong>'+
    '<small>'+esc(item.quote)+'</small></button>';
}
function bindSources(panel) {
  for (const button of panel.querySelectorAll("[data-source]")) {
    button.onclick=()=>{
      const item=(state.check!=="spread"?workflowEvidence():state.report?.evidence || []).find(x=>x.file===button.dataset.source && x.line===Number(button.dataset.line));
      if(item) switchMode("files",item.file,{...item,source_sha256:item.source_sha256||state.job?.source_hashes?.[item.file]});
    };
  }
}
function details() {
  if(state.check!=="spread") return workflowDetails();
  const panel=$("details-body"), report=state.report;
  const inFile=state.mode==="files";
  $("context-title").textContent=inFile?"Связь с проверкой":"Основания";
  let body="";
  if (report) {
    const refs=inFile ? report.evidence.filter(x=>x.file===state.file) : report.evidence;
    const message=report.sources[state.file]==="unavailable" ? "Файл был недоступен при проверке." : "В выводе нет ссылок на этот файл.";
    body='<section><h3>'+(inFile?"Строки в выводе":"Цитаты из материалов")+'</h3>'+
      (refs.length ? refs.map(evidenceButton).join("") : '<p class="muted">'+(inFile?message:"Нет доступных цитат.")+'</p>')+'</section>';
    if (inFile) body+='<section><h3>Связанная проверка</h3><button class="back" data-review>Расчёт спреда →</button></section>';
  } else {
    body='<section><h3>Основания вывода</h3><p class="muted">После запуска здесь появятся ссылки на строки, которыми агент обосновал вывод.</p>'+
      (inFile?'<button class="back" data-review>К проверке →</button>':'')+'</section>';
  }
  panel.innerHTML=body+'<section><h3>Сведения</h3><dl><dt>Кейс</dt><dd>'+esc(state.info.name)+'</dd><dt>Модель</dt><dd>'+esc(displayModel())+'</dd></dl></section>';
  bindSources(panel);
  const back=panel.querySelector("[data-review]");
  if(back) back.onclick=()=>switchMode("checks");
}
function line(x) {
  const heading=x.quote.match(/^(#{1,6}) +(.+)$/);
  const content=heading ? '<strong>'+esc(heading[2])+'</strong>' : esc(x.quote);
  return '<div class="source-line" tabindex="-1" id="source-'+Number(x.line)+'"><span>'+Number(x.line)+'</span><span>'+content+'</span></div>';
}
function csvTable(records, filename) {
  if (!records.length) return '<p class="muted">Таблица пуста.</p>';
  const rows = records.map(({line, cells}, index) => {
    const header = index === 0;
    const tag = header ? 'th scope="col"' : 'td';
    const values = cells.map(value => {
      const content = value === ""
        ? '<span class="csv-empty" aria-label="Пустое значение" title="Пустое значение">—</span>'
        : esc(value);
      return '<' + tag + '>' + content + (header ? '</th>' : '</td>');
    }).join("");
    const number = header ? '<th scope="col" title="Номер строки в CSV">№</th>'
      : '<th scope="row">' + line + '</th>';
    return '<tr id="source-' + line + '" tabindex="-1">' + number + values + '</tr>';
  });
  return '<div class="csv-scroll"><table class="csv-table" aria-label="' + esc(filename) +
    '"><thead>' + rows[0] + '</thead><tbody>' + rows.slice(1).join("") + '</tbody></table></div>';
}
function reviewThread(){
  const report=state.report;
  let html='<div class="titleline"><i class="checkicon">'+icon("spread")+'</i><h1>Расчёт спреда</h1></div><div class="meta">'+esc(state.info.name)+' &nbsp;·&nbsp; Критерии жюри</div>';
  html+=runningNotice();
  if(report) {
    html+=(state.job?.mode==="spread"?runNotice(state.job):"")+badge()+'<p class="finding">'+esc(report.finding)+'</p><div class="note"><h3>Действие организатора</h3>'+esc(report.next_action)+'</div><h2>Влияние на оценку</h2><p>'+esc(report.impact)+'</p>';
    if(report.evidence.length) html+='<button id="first-source" class="back">Проверить по источнику →</button>';
  } else {
    if(!state.busy&&!state.runError)html+='<div class="author">Вопрос проверки</div><div class="bubble">'+esc(state.info.question)+'</div>'+
      '<p class="muted">Агент сопоставит критерий жюри с брифом и заголовками двух таблиц.</p>';
  }
  $("thread").innerHTML=html;
  const first=$("first-source");
  if(first) first.onclick=()=>switchMode("files",report.evidence[0].file,report.evidence[0]);
}
async function render() {
  const id=++renderId;
  const isCheck=state.mode==="checks";
  $("checks").setAttribute("aria-pressed",String(isCheck)); $("files").setAttribute("aria-pressed",String(state.mode==="files"));
  $("overview").setAttribute("aria-pressed",String(state.mode==="overview"));
  $("queue-title").textContent=$("crumb").textContent=isCheck?"Проверки":state.mode==="overview"?"Обзор кейса":"Материалы";
  $("actions").style.display=isCheck?"flex":"none";
  $("run").disabled=state.busy||Boolean(state.restoring);
  $("run").querySelector("span").textContent="Проверить";
  $("repair-choice").hidden=state.check!=="tables";
  $("allow-repairs").disabled=state.busy;
  $("case-picker-button").disabled=state.busy;
  $("add-case").disabled=state.busy;
  if(state.mode==="overview"){overviewList();await renderOverview(id);return;}
  list(); details();
  if(isCheck) {if(state.check!=="spread") workflowThread(); else reviewThread(); return;}
  if(!state.file){$("thread").textContent="В комплекте пока нет файлов.";return;}
  $("thread").textContent="Открываем материал…";
  try {
    const data=await api("/api/material?case="+encodeURIComponent(state.info.id)+"&name="+encodeURIComponent(state.file)+(state.target?.source_sha256?"&sha256="+encodeURIComponent(state.target.source_sha256):""));
    if(id!==renderId)return;
    const content = data.table ? csvTable(data.table, state.file) : data.evidence.map(line).join("");
    const count = data.table ? " · Записей: " + Math.max(0, data.table.length - 1) : "";
    $("thread").innerHTML='<div class="titleline">'+fileIcon(state.file)+'<h1>'+esc(title(state.file))+'</h1></div><div class="meta">'+esc(state.file)+count+'</div>'+content;
    if(state.target){
      const ref=state.target;
      if(ref.quote ? data.evidence.some(x=>x.line===ref.line && x.quote===ref.quote) : ref.fromDesk ? data.evidence.some(x=>x.line===ref.line) : data.table?.some(x=>x.line===ref.line)){
        const displayLine=data.table ? data.table.slice().reverse().find(r=>r.line<=ref.line)?.line : ref.line;
        const row=$("source-"+displayLine);
        if(!row)throw Error("Не удалось открыть указанную строку.");
        row.classList.add("cited");
        row.focus({preventScroll:true});
        row.scrollIntoView({block:"center"});
      } else {
        const warning=document.createElement("p");
        warning.className="note";
        warning.textContent="Цитата изменилась. Запустите проверку ещё раз по текущей версии файла.";
        $("thread").prepend(warning);
      }
    }
    const back=document.createElement("button");
    back.className="back"; back.textContent=state.backMode==="overview"?"← К обзору кейса":"← К проверке"; back.onclick=()=>switchMode(state.backMode||"checks");
    $("thread").prepend(back);
  } catch(err){if(id===renderId)$("thread").textContent=err.message;}
}
async function run() {
  if(state.busy||state.restoring)return;
  if(state.check!=="spread") return runWorkflow();
  state.busy=true;state.runError=null;state.startedAt=Date.now(); state.report=null;state.job=null;
  $("progress").textContent="Сверяем источники…";render();
  try {
    state.report=await api("/api/review",{method:"POST",headers:{"X-BondScope-Action":"review"}});
    if(state.report.run_id){sessionStorage.setItem("otk-run-"+state.info.id+"-spread",state.report.run_id);state.job=await api("/api/run?id="+state.report.run_id);}
    $("progress").textContent="Проверка завершена";
  } catch(err){state.runError=err.message;$("progress").textContent=err.message;}
  finally {state.busy=false;render();}
}
setDetails(state.detail);
$("details-toggle").onclick=()=>setDetails(!state.detail);
$("close-details").onclick=()=>setDetails(false);
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&!$("import-dialog").open&&!$("mapping-dialog").open)setDetails(false);});
$("run").onclick=run;
async function start(){
  try{
    state.cases=(await api("/api/cases")).cases;
    setupCaseMenu(state.cases);setupImportUI();setupMappingUI();
    $("case-select").onchange=()=>{if(!state.busy)loadWorkspaceCase($("case-select").value).catch(e=>$("progress").textContent=e.message);};
    $("searchbox").oninput=list;
    $("overview").onclick=()=>switchMode("overview");
    $("checks").onclick=async()=>{switchMode("checks");if(!state.busy)await restoreRun();};
    $("files").onclick=()=>switchMode("files");
    const route=new URLSearchParams(location.search);
    const saved=route.get("case")||sessionStorage.getItem("otk-case");
    const initial=state.cases.find(c=>c.id===saved)||state.cases[0];
    if(initial){
      await loadWorkspaceCase(initial.id);
      if(route.has("run")) await openWorkspaceRun(route.get("run"),route.get("mode"),route.get("index")??undefined);
      else if(route.has("file")){
        const file=route.get("file"),line=Number(route.get("line"));
        if(file&&Number.isInteger(line)&&line>0){
          const version=route.get('sha256');
          switchMode("files",file,{file,line,source_sha256:version,fromDesk:true});
        }else switchMode("files",file||null);
      }
      else if(route.has("mapping")) await openMapping();
    }
    else $("thread").textContent="Добавьте первый кейс, чтобы начать проверку.";
  } catch(err){$("thread").textContent="Не удалось открыть кейс. "+err.message;}
}
start();

// Replace the sprite drawings with local system symbols when the host provides them.
async function loadSystemSymbols() {
  try {
    const symbols = await api("/api/symbols");
    for (const [id, png] of Object.entries(symbols)) {
      const symbol = $(id);
      if (symbol?.localName !== "symbol") continue;
      const image = document.createElementNS("http://www.w3.org/2000/svg", "image");
      image.setAttribute("href", "data:image/png;base64," + png);
      image.setAttribute("width", "24");
      image.setAttribute("height", "24");
      const namespace = image.namespaceURI;
      const mask = document.createElementNS(namespace, "mask");
      mask.id = "symbol-mask-" + id;
      mask.style.maskType = "alpha";
      mask.append(image);
      const shape = document.createElementNS(namespace, "rect");
      shape.setAttribute("width", "24");
      shape.setAttribute("height", "24");
      shape.setAttribute("fill", "currentColor");
      shape.setAttribute("stroke", "none");
      shape.setAttribute("mask", "url(#" + mask.id + ")");
      symbol.before(mask);
      symbol.replaceChildren(shape);
    }
  } catch { /* The inline icons also work on hosts without SF Symbols. */ }
}
loadSystemSymbols();

function displayModel(){return state.job?.result?.model || state.info?.models?.[state.check === "documents" ? "documents" : "tables"] || state.info?.model || "";}
const outcomeNames={checked:"Проверено в указанном объёме",needs_input:"Нужны решения организатора",partial:"Проверка неполная",failed:"Проверка не выполнена"};
function workflowStatus(){return state.job?.state==="running" ? stageNames[state.job.stage] : outcomeNames[state.job?.result?.outcome?.status] || (state.job?.state==="failed"?"Выполнение остановлено":"Ожидает запуска");}
function workflowEvidence(){
  const o=state.job?.result?.outcome;
  if(!o)return [];
  if(o.document_checks)return [...o.document_checks,...o.document_checks.map(c=>c.semantic_review).filter(Boolean),...(o.audit_decisions||[])].flatMap(c=>c.evidence).filter((r,i,a)=>a.findIndex(x=>x.file===r.file&&x.line===r.line)===i);
  const refs=[];
  for(const x of [...o.changes,...o.recommendations]){
    refs.push({file:x.file,line:x.line,quote:null});
    refs.push(...(x.evidence||[]));
    if(x.source)refs.push({...x.source,quote:null});
    for(const r of x.source_rows||[])refs.push({...r,quote:null});
  }
  refs.push(...(o.baseline?.evidence||[]));
  return refs.filter((r,i)=>refs.findIndex(x=>x.file===r.file&&x.line===r.line)===i).map(r=>({...r,source_sha256:r.source_sha256||state.job?.source_hashes?.[r.file]}));
}
function workflowDetails(){
  $("context-title").textContent="Основания";
  const refs=workflowEvidence().filter(r=>state.mode!=="files"||r.file===state.file);
  $("details-body").innerHTML='<section><h3>Источники проверки</h3>'+(refs.length?refs.map(r=>evidenceButton({...r,quote:r.quote||"Открыть исходную запись"})).join(""):'<p class="muted">После проверки здесь появятся ссылки на исходные строки и правила.</p>')+'</section><section><h3>Объём проверки</h3><p class="muted">Выводы относятся к выбранной проверке. Завершение запуска не означает автоматическую готовность кейса к публикации.</p><dl><dt>Кейс</dt><dd>'+esc(state.info.name)+'</dd><dt>Модель</dt><dd>'+esc(displayModel())+'</dd></dl></section>';
  bindSources($("details-body"));
}
function sourceLink(file,line){return '<button class="back" data-source="'+esc(file)+'" data-line="'+Number(line)+'">'+esc(file)+' · строка '+Number(line)+'</button>';}
function shownValue(v){return v===""||v===null||v===undefined?'<span class="muted">пусто</span>':'<code>'+esc(JSON.stringify(v))+'</code>';}
function runningNotice(){
  if(state.runError)return '<div class="note" role="alert"><h3>Не удалось обновить проверку</h3>'+esc(state.runError)+'<p>Нажмите «Проверить», чтобы '+(state.job?.state==='running'?'восстановить отображение этого запуска.':'повторить запуск.')+'</p></div>';
  const p=runProgressData(state.job,state.busy,state.startedAt);
  if(!p)return '';
  return '<section class="run-progress" aria-label="Ход проверки"><div class="run-progress-head"><span class="run-spinner" aria-hidden="true"></span><h2 role="status" aria-live="polite">'+esc(p.title)+'</h2><span class="run-elapsed" aria-label="Время с начала запуска">'+p.elapsed+'</span></div><p>'+esc(p.description)+'</p>'+
    (p.events.length?'<ol class="run-events" aria-label="Последние события">'+p.events.map(e=>'<li>'+esc(e)+'</li>').join('')+'</ol>':'')+
    (p.toolCount?'<p>Получено результатов инструментов: '+p.toolCount+'</p>':'')+'</section>';
}

function workflowThread(){
  if(state.check==="documents")return documentThread();
  const job=state.job, o=job?.result?.outcome;
  let html='<div class="titleline"><i class="checkicon">'+icon("grid")+'</i><h1>Сопоставление таблиц</h1></div><div class="meta">'+esc(state.info.name)+' · Проверка и исправления</div>';
  html+=runningNotice();
  if(!job){
    if(!state.busy&&!state.runError)html+='<p class="finding">Какие данные можно подтвердить — и что нужно уточнить?</p><p>Агент прочитает правила, сопоставит таблицы по полному ключу и покажет проблемы с основаниями.</p><div class="note"><h3>Исправления под вашим контролем</h3>Включите создание черновиков внизу, чтобы разрешить подтверждённые правки. После проверки можно сравнить изменения и принять конкретную версию для скачивания.</div>';
  }else{
    html+=runNotice(job)+(job.state==='running'?'':'<span class="tag">'+esc(workflowStatus())+'</span>');
    if(o){
      html+='<div class="metrics"><div><strong>'+o.changed_cells+'</strong><span>изменений ячеек</span></div><div><strong>'+(o.unresolved_count??'—')+'</strong><span>нерешённых замечаний'+(o.findings_truncated?' (показана часть)':'')+'</span></div><div><strong>'+o.revision+'</strong><span>версия черновика</span></div></div>';
      if(o.baseline)html+='<div class="note"><h3>Проверенный baseline</h3>Accuracy: '+esc(o.baseline.accuracy)+' · верных прогнозов '+o.baseline.correct+' из '+o.baseline.validation_records+'. Предсказание большинства: '+esc(o.baseline.prediction)+'.</div>';
      if(o.changes.length){
        html+='<h2>Проверенные изменения</h2><div class="csv-scroll"><table class="csv-table"><thead><tr><th>Ячейка</th><th>Было</th><th>Стало</th><th>Основание</th></tr></thead><tbody>'+o.changes.map(c=>'<tr><td>'+sourceLink(c.file,c.line)+'<br><code>'+esc(c.column)+'</code></td><td>'+shownValue(c.before)+'</td><td>'+shownValue(c.after)+'</td><td>'+(c.source?sourceLink(c.source.file,c.source.line):'Правило нормализации')+'</td></tr>').join('')+'</tbody></table></div>';
      }
      html+='<h2 class="section-heading">Что требует внимания</h2>';
      html+=o.recommendations.length?o.recommendations.map((r,index)=>'<article class="issue" id="finding-'+index+'"><h3>'+esc(r.title)+'</h3><div class="meta">'+esc(Object.entries(r.key).map(([k,v])=>k+' = '+JSON.stringify(v)).join(' · '))+'</div>'+sourceLink(r.file,r.line)+'<p>'+esc(r.action)+'</p>'+(r.source_value!==undefined&&r.source_value!==null?'<p>В таблице: '+shownValue(r.before)+' · в источнике: '+shownValue(r.source_value)+'</p>':'')+(r.source?sourceLink(r.source.file,r.source.line):'')+(r.source_rows||[]).map(x=>'<div>'+sourceLink(x.file,x.line)+'<code> '+esc(JSON.stringify(x.values))+'</code></div>').join('')+nextStepHTML(jobPlan(index))+'</article>').join(''):'<p class="muted">'+(o.reconciliation_current?'В проверенном сопоставлении нерешённых замечаний нет.':o.baseline?'Результат относится только к объявленному baseline. Согласованность всего кейса отдельно не проверялась.':'Нет полного результата сопоставления. Это не подтверждает отсутствие ошибок.')+'</p>';
      for(const d of o.drafts){
        const decision=job.decisions[d.draft_id]?.decision;
        html+='<article class="issue"><h3>Исправленный файл · '+esc(d.file)+'</h3><p class="muted">Версия '+d.revision+' · '+esc(d.sha256.slice(0,12))+'…</p><p>Скачивается копия с подтверждёнными правками. Нерешённые замечания остаются; исходники сохранены.</p>';
        if(o.export_eligible){
          html+='<div class="draft-actions"><button class="secondary" data-decision="approved" data-draft="'+esc(d.draft_id)+'">Принять версию</button><button class="secondary" data-decision="rejected" data-draft="'+esc(d.draft_id)+'">Отклонить</button>';
          if(decision==='approved')html+='<a class="primary" data-download="'+esc(d.draft_id)+'" href="'+esc('/api/draft/download?'+new URLSearchParams({run:job.run_id,draft:d.draft_id,sha256:d.sha256}))+'" download="'+esc(d.file.replace(/\.csv$/i,'-reviewed.csv'))+'">Скачать CSV</a>';
          html+='</div><p class="muted">'+(decision==='approved'?'Эта версия принята.':decision==='rejected'?'Эта версия отклонена.':'Ожидает вашего решения.')+'</p>';
        }else html+='<p class="muted">Скачивание недоступно: требуется завершённая проверка актуальной версии.</p>';
        html+='</article>';
      }
      html+='<p class="muted">'+o.limitations.map(esc).join(' ')+'</p>';
    }
    if(job.state==='failed')html+='<div class="note">Запуск остановлен ('+esc(job.error)+'). Проверьте журнал и повторите запуск после устранения причины.</div>';
    if(job.result?.stop_reason&&job.result.stop_reason!=='model_finished')html+='<div class="note">Причина остановки: '+esc(job.result.stop_reason)+'. Часть действий могла выполниться; полный результат не подтверждён.</div>';
    const events=job.events.filter(e=>e.event);
    if(events.length)html+='<details class="run-log" '+(job.state==='running'?'open':'')+'><summary>Ход выполнения · '+events.length+' действий</summary>'+events.map(e=>'<div><span>'+e.event.step+'. '+esc(e.event.tool)+'</span><span>'+esc(e.event.result.status==='error'?'Ошибка':e.event.result.status==='verified_draft'?'Черновик проверен':'Результат получен')+'</span></div>').join('')+'</details>';
  }
  $("thread").innerHTML=html;
  bindSources($("thread"));bindRequestCopies($("thread"));
  $("thread").querySelectorAll('[data-decision]').forEach(b=>b.onclick=()=>decideDraft(b.dataset.draft,b.dataset.decision));
  $("thread").querySelectorAll('[data-download]').forEach(b=>b.onclick=event=>{event.preventDefault();downloadDraft(b.dataset.download);});
}
async function postJSON(path,body){return api(path,{method:'POST',headers:{'Content-Type':'application/json','X-BondScope-Action':'review'},body:JSON.stringify(body)});}
async function runWorkflow(){
  const resume=state.job?.state==='running'&&state.runError?state.job.run_id:null;
  state.runError=null;state.startedAt=Date.now();state.busy=true;if(!resume)state.job=null;$("progress").textContent='Запускаем проверку…';render();
  try{
    if(resume){await pollRun(resume);return;}
    const created=await postJSON('/api/runs/start',{case_id:state.info.id,allow_repairs:state.check==='tables'&&$("allow-repairs").checked,mode:state.check});
    sessionStorage.setItem('otk-run-'+state.info.id+'-'+state.check,created.run_id);
    await pollRun(created.run_id);
  }catch(err){state.runError=err.message;$("progress").textContent=err.message;}
  finally{state.busy=false;render();}
}
async function pollRun(runId){
  do {
    state.job=await api('/api/run?id='+encodeURIComponent(runId));
    $("progress").textContent=stageNames[state.job.stage]||state.job.stage;
    if(state.mode==="checks"||state.mode==="overview")render(); else {list();details();}
    if(state.job.state!=='running')break;
    await new Promise(resolve=>setTimeout(resolve,1200));
  }while(true);
}
async function restoreRun(){
  const caseId=state.info.id,check=state.check;
  const token=Symbol('restore');state.restoring=token;render();
  let id=sessionStorage.getItem('otk-run-'+caseId+'-'+check);
  const current=()=>state.restoring===token&&state.info.id===caseId&&state.check===check;
  try {
    if(!id){const overview=await api('/api/overview?case='+encodeURIComponent(caseId));id=overview.reviews.find(r=>r.mode===check)?.run_id;}
    if(!id||!current())return;
    const job=await api('/api/run?id='+encodeURIComponent(id));
    if(!current())return;
    if(job.case_id!==caseId || job.mode!==check)throw Error('Case mismatch');
    state.job=job;
    if(check==='spread')state.report={...job.result.outcome,status:job.result.outcome.report_status};
    if(job.state==='running'){
      state.busy=true;render();await pollRun(id);
    }
  }catch(err){
    if(current()){
      state.runError=err.message;
      if(!state.job)sessionStorage.removeItem('otk-run-'+caseId+'-'+check);
    }
  }finally {if(current()){state.restoring=null;state.busy=false;render();}}
}

async function decideDraft(id,decision){
  const d=state.job.result.outcome.drafts.find(d=>d.draft_id===id);
  try{
    await postJSON('/api/draft/decision',{run_id:state.job.run_id,draft_id:id,sha256:d.sha256,decision});
    state.job=await api('/api/run?id='+encodeURIComponent(state.job.run_id));render();
  }catch(err){$("progress").textContent=err.message;}
}
async function downloadDraft(id){
  const d=state.job.result.outcome.drafts.find(d=>d.draft_id===id);
  try{
    const url='/api/draft/download?'+new URLSearchParams({run:state.job.run_id,draft:id,sha256:d.sha256});
    const current=await api('/api/run?id='+encodeURIComponent(state.job.run_id));
    if(!current.result?.outcome.export_eligible || current.decisions[id]?.decision!=='approved'
      || current.decisions[id]?.sha256!==d.sha256)throw Error('Эта версия недоступна для скачивания. Обновите результат проверки.');
    const a=document.createElement('a');a.href=url;a.download=d.file.replace(/\.csv$/i,'-reviewed.csv');
    document.body.appendChild(a);a.click();a.remove();
  }catch(err){$("progress").textContent=err.message;}
}

function updateCaseMenu(cases){
  const current=cases.find(c=>c.id===$("case-select").value);
  $("case-selected-label").textContent=current?.name||"Выберите кейс";
  $("case-picker-button").title=current?.name||"Выбрать кейс";
  $("case-menu").querySelectorAll('[role="option"]').forEach(b=>b.setAttribute('aria-selected',String(b.dataset.case===$("case-select").value)));
}
function closeCaseMenu(){ $("case-menu").hidden=true;$("case-picker-button").setAttribute('aria-expanded','false'); }
function setupCaseMenu(cases){
  const button=$("case-picker-button"),menu=$("case-menu");
  menu.innerHTML='<div class="menu-caption">Рабочие кейсы</div>'+cases.map(c=>'<button type="button" role="option" aria-selected="false" data-case="'+esc(c.id)+'"><span>'+esc(c.name)+'</span><span class="selection-tick" aria-hidden="true">✓</span></button>').join('');
  const options=()=>Array.from(menu.querySelectorAll('[role="option"]'));
  const open=()=>{if(state.busy)return;menu.hidden=false;button.setAttribute('aria-expanded','true');(options().find(b=>b.dataset.case===$("case-select").value)||options()[0])?.focus();};
  button.onclick=()=>menu.hidden?open():closeCaseMenu();
  button.onkeydown=e=>{if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();open();}};
  options().forEach(b=>b.onclick=()=>{if(state.busy)return;$("case-select").value=b.dataset.case;closeCaseMenu();button.focus();$("case-select").onchange();});
  menu.onkeydown=e=>{
    const list=options(),i=list.indexOf(document.activeElement);
    if(e.key==='Escape'){closeCaseMenu();button.focus();}
    else if(['ArrowDown','ArrowUp','Home','End'].includes(e.key)){
      e.preventDefault();const index=e.key==='Home'?0:e.key==='End'?list.length-1:(i+(e.key==='ArrowDown'?1:-1)+list.length)%list.length;list[index].focus();
    }else if(e.key==='Tab')closeCaseMenu();
  };
  if(!button.dataset.bound){document.addEventListener('click',e=>{if(!e.target.closest('.case-picker'))closeCaseMenu();});button.dataset.bound='true';}
}
function nextStepHTML(plan){
  if(!plan)return '';
  return '<details class="next-step"><summary>Как решить · '+esc(plan.can_fix?'доступен черновик исправления':plan.owner)+'</summary><div class="next-step-body">'+
    '<p><strong>Следующее действие.</strong> '+esc(plan.next_action)+'</p>'+
    (plan.dependency?'<p class="note">'+esc(plan.dependency)+'</p>':'')+
    (plan.needed.length?'<h4>Что уточнить или получить</h4><ul>'+plan.needed.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>':'')+
    '<p><strong>Что сделает агент.</strong> '+esc(plan.agent_action)+'</p><p><strong>Когда вопрос решён.</strong> '+esc(plan.done_when)+'</p>'+
    (plan.request_text?'<label class="field-label" for="request-'+esc(plan.id)+'">Черновик запроса · не отправлен</label><textarea class="request-draft" id="request-'+esc(plan.id)+'" readonly rows="6">'+esc(plan.request_text)+'</textarea><button class="secondary" data-copy-request="'+esc(plan.id)+'">Скопировать запрос</button><span class="copy-status" role="status"></span>':'')+
    '</div></details>';
}
function bindRequestCopies(root){
  root.querySelectorAll('[data-copy-request]').forEach(button=>button.onclick=async()=>{
    const field=document.getElementById('request-'+button.dataset.copyRequest);
    const status=button.nextElementSibling;
    field.focus();field.select();status.textContent='Текст выделен — нажмите ⌘C или Ctrl+C';
    try{await navigator.clipboard.writeText(field.value);status.textContent='Скопировано';}
    catch{field.focus();field.select();status.textContent='Текст выделен — нажмите ⌘C или Ctrl+C';}
  });
}
function jobPlan(index){return state.job?.next_steps?.items.find(p=>p.index===index);}

function documentThread(){
  const job=state.job,o=job?.result?.outcome;
  let html='<div class="titleline"><i class="checkicon">'+icon('papers')+'</i><h1>Условия и данные</h1></div><div class="meta">'+esc(state.info.name)+' · Согласованность кейса</div>';
  html+=runningNotice();
  if(!job){if(!state.busy&&!state.runError)html+='<p class="finding">Можно ли выполнить то, что требуется от участников?</p><p>Сопоставим бриф, критерии оценки, словарь и доступные данные. Выделим противоречия, недостающие условия и требования, которые уже обеспечены материалами.</p><div class="note">Предложения по формулировкам будут показаны отдельно. Исходные документы останутся без изменений.</div>';}
  else{
    html+=runNotice(job)+(job.state==='running'?'':'<span class="tag">'+esc(workflowStatus())+'</span>');
    if(o?.verification_error)html+='<div class="note" role="status"><strong>Перепроверка выводов не завершена.</strong><p>Часть ответа модели не удалось проверить. Сохранённые выводы доступны ниже; неподтверждённые пункты требуют ручной проверки. Это не означает, что проблемы устранены.</p></div>';
    if(o?.document_checks){
      html+='<div class="metrics"><div><strong>'+o.issue_count+'</strong><span>вопросов к организатору</span></div><div><strong>'+o.supported_count+'</strong><span>поддержанных требований</span></div></div>';
      const names={supported:'Поддержано материалами',contradiction:'Противоречие',missing_input:'Не хватает входных данных',ambiguous:'Нужно уточнить условие',unknown:'Недостаточно оснований'};
      for(const [index,c] of o.document_checks.entries()){
        html+='<article class="issue" id="finding-'+index+'"><span class="tag">'+names[c.status]+'</span>'+(c.assessment==='model_constraint_runtime_check'?' <span class="tag">Проверено по CSV</span>':'')+'<h3 class="document-title">'+esc(c.requirement)+'</h3><p>'+esc(c.analysis)+'</p><div class="document-refs">'+c.evidence.map(r=>sourceLink(r.file,r.line)).join(' ')+'</div>';
        if(c.semantic_status)html+='<p class="muted">'+esc(c.semantic_status==='model_reviewed'?'Цитаты сверены с файлом; вывод прошёл модельную перепроверку.':'Вывод требует ручной проверки.')+'</p>';
        if(c.semantic_review)html+='<details class="run-log"><summary>Основание перепроверки</summary><p>'+esc(c.semantic_review.reason)+'</p>'+c.semantic_review.evidence.map(r=>sourceLink(r.file,r.line)).join(' ')+'</details>';
        if(c.unverified_candidate)html+='<details class="run-log"><summary>Исходный вывод — не подтверждён</summary><p>'+esc(c.unverified_candidate.analysis)+'</p></details>';
        if(c.action)html+='<p><strong>Следующее действие.</strong> '+esc(c.action)+'</p>';
        if(c.proposal_warning)html+='<p class="muted">'+esc(c.proposal_warning)+'</p>';
        if(c.question)html+='<p><strong>Уточнить у автора.</strong> '+esc(c.question)+'</p>';
        if(c.proposed_wording)html+='<details class="wording"><summary>Предложение для '+esc(c.target_file)+'</summary><blockquote>'+esc(c.proposed_wording)+'</blockquote><small>Нуждается в согласовании. Не применено.</small></details>';
        html+=nextStepHTML(jobPlan(index))+'</article>';
      }
      if(o.review_stages?.length)html+='<details class="run-log"><summary>Этапы проверки</summary>'+o.review_stages.map(s=>'<div>'+esc(s.title)+' · рассмотрено '+(s.candidate_ids?.length ?? s.visible_files?.length ?? 0)+(s.candidate_ids?' выводов':' источников')+'</div>').join('')+'</details>';
      if(o.audit_decisions?.length){
        const decisions={keep:'Оставлено',dismiss:'Отклонено',duplicate:'Объединено'};
        html+='<details class="run-log"><summary>Как проверены замечания</summary>'+o.audit_decisions.map(d=>{
          const candidate=(o.candidate_checks||[]).find(c=>c.candidate_id===d.candidate_id);
          return '<article><strong>'+esc(decisions[d.decision])+' · '+esc(candidate?.requirement||d.candidate_id)+'</strong><p>'+esc(d.reason)+'</p>'+d.evidence.map(r=>sourceLink(r.file,r.line)).join(' ')+'</article>';
        }).join('')+'</details>';
      }
      html+='<details class="run-log"><summary>Что прочитано</summary>'+Object.entries(o.coverage).map(([f,status])=>'<div>'+esc(f)+' · '+esc({read:'прочитано',empty:'пусто',truncated:'прочитано частично',unsupported:'формат не поддержан',unsupported_encoding:'кодировка не поддержана'}[status]||status)+'</div>').join('')+'</details><p class="muted">'+o.limitations.map(esc).join(' ')+'</p>';
    }
    if(job.state==='failed')html+='<div class="note">Не удалось завершить проверку ('+esc(job.error)+'). Исправления не применялись.</div>';
  }
  $("thread").innerHTML=html;bindSources($("thread"));bindRequestCopies($("thread"));
}

function runNotice(job){return (job.mode==='tables'&&(job.reconciliation_version||1)<2?'<p class="note">В этом сохранённом запуске ещё не проверялись непустые значения без подтверждающей записи. Для расширенной проверки запустите сопоставление заново.</p>':'')+(job.sources_current===false?'<div class="note">Материалы или правила изменились после этого запуска. Выводы относятся к прежним файлам; повторите проверку.</div>':'')+(job.archived?'<p class="muted">Сохранённый результат. '+(job.revalidated?'Исправления повторно проверены программой без обращения к модели. Скачивание доступно для принятой версии.':'Скачивание исправлений доступно только после проверки их целостности и актуальности.')+'</p>':'')+(job.state!=='running'&&job.history_saved===false?'<p class="note">Не удалось сохранить историю на диск. Этот результат доступен только до перезапуска сервера.</p>':'');}
