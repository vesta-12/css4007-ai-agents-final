"use strict";
const mappingReasons={unconfirmed_existing_value:'Непустое значение без подтверждения',surrounding_whitespace:'Внешние пробелы',authoritative_match:'Единственное подтверждение',blocked_by_key_normalization:'Сначала исправить ключ',missing_or_ambiguous_confirmation:'Нет подтверждения по полному ключу',ambiguous_source_key:'Несколько записей источника',invalid_source_value:'Недопустимое значение источника',incomplete_target_key:'Неполный ключ',duplicate_target_key:'Повтор целевого ключа',conflicting_existing_value:'Значения расходятся',conflicting_existing_price:'Значения расходятся',trim_blocked_by_policy_or_key_ambiguity:'Нормализация неоднозначна',missing_authority:'Нет правила переноса'};
let mappingData=null, mappingPreview=null, mappingVersion=0, mappingBusy=false;
const mappingSelect=(id,values,selected,placeholder='Выберите поле',optional=false)=>{
  $(id).innerHTML='<option value="" '+(optional?'':'disabled hidden ')+(!values.includes(selected)?'selected':'')+'>'+esc(placeholder)+'</option>'+values.map(v=>'<option value="'+esc(v)+'" '+(v===selected?'selected':'')+'>'+esc(v)+'</option>').join('');
};
function mappingColumns(side){return mappingData.tables.find(t=>t.file===$('mapping-'+side).value)?.columns||[];}
function renderAllowedValues(){
  const values=$("mapping-allowed").value.split("\n").filter(v=>v!=="");
  $("mapping-values").innerHTML=values.length?'<span class="muted">Значений: '+values.length+'</span>'+values.map(v=>'<code>'+esc(JSON.stringify(v))+'</code>').join(""):'<span class="muted">Ограничение значений не задано</span>';
}
function invalidateMapping(){renderAllowedValues();mappingVersion++;mappingPreview=null;$('mapping-preview').innerHTML='';$('mapping-save').hidden=true;$('mapping-confirm-wrap').hidden=true;$('mapping-confirm').checked=false;$('mapping-error').textContent='';}
function addMappingKey(target='',source=''){
  const row=document.createElement('div');row.className='mapping-key';
  const options=(side,value)=>'<option value="" disabled hidden '+(!mappingColumns(side).includes(value)?'selected':'')+'>Поле ключа</option>'+mappingColumns(side).map(c=>'<option value="'+esc(c)+'" '+(c===value?'selected':'')+'>'+esc(c)+'</option>').join('');
  row.innerHTML='<select required aria-label="Ключ в целевой таблице" data-key-target>'+options('target',target)+'</select><span aria-hidden="true">→</span><select required aria-label="Ключ в источнике" data-key-source>'+options('source',source)+'</select><button type="button" aria-label="Убрать поле ключа">'+icon('close')+'</button>';
  row.querySelector('button').onclick=()=>{row.remove();invalidateMapping();refreshTrim();};
  row.querySelectorAll('select').forEach(s=>s.onchange=()=>{invalidateMapping();refreshTrim();});
  $('mapping-keys').append(row);refreshTrim();
}
function refreshTrim(){const current=$('mapping-trim').value;const keys=Array.from($('mapping-keys').querySelectorAll('[data-key-target]')).map(s=>s.value).filter(Boolean);mappingSelect('mapping-trim',keys,current,'Не удалять пробелы',true);}
function mappingTableChanged(){
  invalidateMapping();$('mapping-keys').innerHTML='';addMappingKey();
  mappingSelect('mapping-target-value',mappingColumns('target'),'');mappingSelect('mapping-source-value',mappingColumns('source'),'');
  mappingSelect('mapping-source-id',mappingColumns('source'),'','Номера строк CSV',true);
  $('mapping-authority').value='';$('mapping-allowed').value='';renderAllowedValues();
}
async function openMapping(){
  if(state.busy)return;
  try{
    mappingData=await api('/api/reconciliation?case='+encodeURIComponent(state.info.id));
    if(mappingData.locked)throw Error('Для этого демонстрационного кейса правила закреплены в проекте.');
    const c=mappingData.configuration||{};
    mappingSelect('mapping-target',mappingData.tables.map(t=>t.file),c.target,'Выберите таблицу');
    mappingSelect('mapping-source',mappingData.tables.map(t=>t.file),c.source,'Выберите источник');
    $('mapping-case-name').textContent=state.info.name;
    $('mapping-status').textContent=mappingData.status==='stale'?'Материалы или правила изменились. Проверьте настройку заново.':'Правила задаёт организатор. Модель не может сама назначить источник достоверным.';
    $('mapping-keys').innerHTML='';for(const p of c.key_pairs||[{}])addMappingKey(p.target,p.source);
    mappingSelect('mapping-target-value',mappingColumns('target'),c.target_value);
    mappingSelect('mapping-source-value',mappingColumns('source'),c.source_value);
    mappingSelect('mapping-source-id',mappingColumns('source'),c.source_id,'Номера строк CSV',true);
    mappingSelect('mapping-trim',(c.key_pairs||[]).map(p=>p.target),c.trim_column,'Не удалять пробелы',true);
    $('mapping-allowed').value=(c.allowed_values||[]).join('\n');$('mapping-authority').value=c.authority_note||'';
    invalidateMapping();$('mapping-dialog').showModal();$('mapping-target').focus();
  }catch(err){$('thread').insertAdjacentHTML('afterbegin','<p class="note">'+esc(err.message)+'</p>');}
}
function mappingPayload(){
  const target=$('mapping-target').value,source=$('mapping-source').value;
  const values=$('mapping-allowed').value.split('\n').filter(v=>v!=='');
  return {case_id:mappingData.case_id,target,source,
    key_pairs:Array.from($('mapping-keys').children).map(r=>({target:r.querySelector('[data-key-target]').value,source:r.querySelector('[data-key-source]').value})),
    target_value:$('mapping-target-value').value,source_value:$('mapping-source-value').value,
    source_id:$('mapping-source-id').value||null,trim_column:$('mapping-trim').value||null,
    allowed_values:values.length?values:null,authority_note:$('mapping-authority').value,
    source_hashes:{[target]:mappingData.source_hashes[target],[source]:mappingData.source_hashes[source]},base_revision:mappingData.base_revision};
}
function setupMappingUI(){
  const dialog=$('mapping-dialog');
  $('mapping-close').onclick=$('mapping-cancel').onclick=()=>{if(!mappingBusy)dialog.close();};
  dialog.addEventListener('cancel',e=>{if(mappingBusy)e.preventDefault();});
  $('mapping-target').onchange=$('mapping-source').onchange=mappingTableChanged;
  $('mapping-add-key').onclick=()=>{if($('mapping-keys').children.length>=5)return;invalidateMapping();addMappingKey();};
  $('mapping-fields').addEventListener('input',invalidateMapping);
  $('mapping-confirm').onchange=()=>{$('mapping-save').disabled=!$('mapping-confirm').checked;};
  $('mapping-form').onsubmit=async e=>{
    e.preventDefault();if(mappingBusy)return;
    mappingBusy=true;$('mapping-check').disabled=true;$('mapping-error').textContent='';
    const version=mappingVersion;
    try{
      const result=await postJSON('/api/reconciliation/preview',mappingPayload());
      if(version!==mappingVersion)return;
      mappingPreview=result;
      $('mapping-preview').innerHTML=(result.warnings||[]).map(w=>'<p class="mapping-warning" role="alert">'+esc(w)+'</p>').join('')+'<h3>Предварительный результат</h3><div class="metrics"><div><strong>'+result.repairable_now+'</strong><span>правок доступны сейчас</span></div><div><strong>'+result.needs_decision+'</strong><span>требуют уточнения</span></div></div>'+
        (result.sample.length?'<div class="csv-scroll"><table class="csv-table"><thead><tr><th>Строка</th><th>Поле</th><th>Было</th><th>Значение для проверки</th><th>Действие</th></tr></thead><tbody>'+result.sample.map(f=>'<tr><td>'+f.line+'</td><td>'+esc(f.column||'Ключ')+'</td><td>'+shownValue(f.before)+'</td><td>'+shownValue(f.after)+'</td><td>'+(f.repairable?'Можно исправить':'Нужно уточнить')+'<br><small>'+esc(mappingReasons[f.reason]||'Проверить запись')+'</small></td></tr>').join('')+'</tbody></table></div>':'<p>По выбранным правилам расхождений не найдено. Проверьте, что выбраны нужные поля и полный ключ.</p>')+
        '<p class="muted">'+(result.findings_count>20?'Показаны первые 20 замечаний. ':'')+result.notes.map(esc).join(' ')+'</p>';
      $('mapping-save').hidden=false;$('mapping-save').disabled=true;$('mapping-confirm-wrap').hidden=false;$('mapping-confirm').checked=false;
    }catch(err){$('mapping-error').textContent=err.message;}
    finally{mappingBusy=false;$('mapping-check').disabled=false;}
  };
  $('mapping-save').onclick=async()=>{
    if(mappingBusy||!mappingPreview||!$('mapping-confirm').checked)return;
    mappingBusy=true;$('mapping-save').disabled=true;$('mapping-fields').disabled=true;$('mapping-check').disabled=true;
    try{
      await postJSON('/api/reconciliation/save',{configuration:mappingPreview.configuration,preview_id:mappingPreview.preview_id,confirmed_authority:true});
      dialog.close();await loadWorkspaceCase(mappingData.case_id);
    }catch(err){$('mapping-error').textContent=err.message;}
    finally{mappingBusy=false;$('mapping-save').disabled=!$('mapping-confirm').checked;$('mapping-fields').disabled=false;$('mapping-check').disabled=false;}
  };
}
