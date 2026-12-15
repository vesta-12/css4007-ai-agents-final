const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const progressContext=vm.createContext({});
vm.runInContext(fs.readFileSync(require.resolve('../frontend/run-progress.js'),'utf8'),progressContext);
const runProgressData=progressContext.runProgressData;
assert.equal(runProgressData(null,false,0),null);
assert.equal(runProgressData({state:'finished'},true,0),null);
assert.equal(runProgressData({state:'failed'},true,0),null);
const queued=runProgressData(null,true,1000,2500);
assert.equal(queued.title,'Подготовка');assert.equal(queued.elapsed,'0:01');assert.equal(queued.events.length,0);
const live=runProgressData({state:'running',stage:'verifying',created_at:1,events:[{stage:'reading'},{stage:'requirements'},{stage:'verifying'},{stage:'verifying'}]},true,0,67000);
assert.equal(live.elapsed,'1:06');assert.equal(live.title,'Сверка выводов с источниками');assert.equal(live.events.length,3);
assert.ok(!JSON.stringify(live).includes('%'));
assert.equal(runProgressData({state:'running',stage:'unknown',created_at:100},false,0,0).elapsed,'0:00');
const elements={};const ctx=vm.createContext({$:id=>elements[id]||(elements[id]={innerHTML:''}),esc:x=>String(x),document:{}});
vm.runInContext(fs.readFileSync(require.resolve('../frontend/mapping.js'),'utf8'),ctx);
vm.runInContext("mappingSelect('source',['a.csv','b.csv'],'','Выберите источник')",ctx);
assert.match(elements.source.innerHTML,/<option value="" disabled hidden selected>/);
vm.runInContext("mappingSelect('id',['receipt'],'','Номера строк CSV',true)",ctx);
assert.doesNotMatch(elements.id.innerHTML,/disabled|hidden/);
elements['mapping-allowed']={value:'returned и not_returned'};
vm.runInContext('renderAllowedValues()',ctx);assert.match(elements['mapping-values'].innerHTML,/Значений: 1/);
elements['mapping-allowed'].value='returned\nnot_returned';vm.runInContext('renderAllowedValues()',ctx);assert.match(elements['mapping-values'].innerHTML,/Значений: 2/);
console.log('Frontend state and mapping checks passed');

const workspace=vm.createContext({});
vm.runInContext(fs.readFileSync(require.resolve('../frontend/workspace.js'),'utf8'),workspace);
assert.equal(workspace.overviewMetric(null,'problems').value,'—');
assert.equal(workspace.overviewMetric({metrics:{problems:{value:null,state:'incomplete'}}},'problems').value,'—');
assert.equal(workspace.overviewMetric({metrics:{problems:{value:0,state:'complete'}}},'problems').value,0);
assert.equal(workspace.overviewMetric({metrics:{questions:{value:3,state:'incomplete'}}},'questions').value,3);
assert.equal(workspace.overviewMetric({metrics:{draft_cells:{value:null,state:'not_applicable'}}},'draft_cells').hint,'Не применяется');
for(const status of ['partial','running'])assert.match(workspace.overviewEmptyTitle({status,counts_complete:false},'problems'),/ещё не установлен/);
assert.match(workspace.overviewEmptyTitle({status:'reviewed',counts_complete:true},'problems'),/замечаний не найдено/);
console.log('Overview distinguishes pending findings, incomplete totals and verified zero');

{
  // A redraw recreates the checked-by-default input, including after a run.
  const code=fs.readFileSync(require.resolve('../frontend/desk.js'),'utf8');
  const noop=()=>'', dom={load:{},result:{}};
  Object.defineProperty(dom.result,'innerHTML',{set(value){
    dom.html=value;
    if(value.includes('id="repairs"'))dom.repairs={checked:true};else delete dom.repairs;
  }});
  const screen=vm.createContext({$:(id)=>dom[id],info:{name:'Demo',revision:null},flow:{repairs:false,state:'finished'},
    overview:{history:[],counts_complete:true,status:'reviewed',findings:[],reviews:[{state:'finished',status:'checked'}]},
    icon:noop,tag:noop,esc:noop,advanced:false,groups:{},canMap:()=>false,workspaceLink:noop,versionLinks:noop,
    versionSummary:noop,numberOfFiles:noop,fileCount:noop,choices:new Map(),bundle:{changes:[],drafts:[]},progressView:noop});
  vm.runInContext(code.slice(code.indexOf('function paint(){'),code.indexOf('async function refresh()')),screen);
  screen.paint();
  assert.equal(dom.repairs.checked,false);
  screen.flow.state='running';screen.paint();screen.flow.state='finished';screen.paint();
  assert.equal(dom.repairs.checked,false);
  Object.assign(screen.overview,{balance_exhausted:true,status:'partial',counts_complete:false,
    reviews:[{state:'finished',status:'checked'},{state:'failed'}]});
  screen.paint();
  assert.match(dom.html,/Пополните баланс/);
  assert.match(dom.html,/id="run"[^>]*>Доделать проверку/);
  assert.doesNotMatch(dom.html,/id="zip"/);
  Object.assign(screen.overview,{balance_exhausted:false,status:'reviewed',counts_complete:true,
    reviews:[{state:'finished',status:'checked'}]});
  screen.paint();
  assert.doesNotMatch(dom.html,/Пополните баланс|Доделать проверку/);
}
