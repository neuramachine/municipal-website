'use strict'
// All run actions use the desk's existing same-origin API and escaped rendering helpers.
const stages={register:'Check registers',file:'Download documents',process:'Extract text & tables',store:'Store verified records'}
const families={protocols:'Council & committees',finance:'Budget & finance',planning:'Planning',audit:'Audit',work_plans:'Work plans',procurement:'Tenders',other:'Untagged'}
const activeRuns=['queued','running','waiting','pausing','stopping']
const agendas={all:'Full cycle',local:'Local files',discover:'Registers only',fetch:'Downloads',store:'Verified imports'}
const stageSets={all:['register','file','process'],local:['process'],discover:['register'],fetch:['file'],store:['store']}
const modes={complete:'Complete collection',quick:'Quick collection',persistent:'Persistent · Until success',scheduled:'Scheduled collection',continuous:'Continuous monitoring',advanced:'Advanced · Steps and passes'}
const helpModes={
 complete:'Run once until no matching work is available now.',
 quick:'Collect up to the selected number of distinct documents per municipality. Index checks do not count.',
 persistent:'Repeat until a matching result reaches the last selected stage. For a coverage target, wait for verified evidence to close all selected years.',
 scheduled:'Check at the selected interval until stopped. The first check runs now.',
 continuous:'Keep checking for new work until stopped. Publisher retry delays still apply.',
 advanced:'Set an operation limit and a fixed number of passes.'
}
const modeLabel=s=>modes[s.workflow||'advanced']+(s.workflow==='quick'?' · '+s.documents+' documents per city':
 ['persistent','continuous','scheduled'].includes(s.workflow)?' · every '+fmt(s.interval)+' min':
 !s.workflow||s.workflow==='advanced'?' · up to '+fmt(s.passes*s.limit)+' steps per city':'')
const apiNames={'gpt-5.4-nano':'GPT-5.4 nano','gpt-5.4-mini':'GPT-5.4 mini','gpt-5.4':'GPT-5.4'}
const currentYear=new Date().getFullYear()
let runsData, modelChoices=[], previewKey='', runTimer, runRequest=0, draft
const postRun=body=>api('runs',{},body)
const runText=s=>s.trim().split(/[,،\n]/).map(x=>x.trim()).filter(Boolean)
const checkbox=(key,dict,selected)=>Object.entries(dict).map(([id,label])=>
 '<label class="choice"><input type="checkbox" name="'+key+'" value="'+id+'" '+(selected.includes(id)?'checked':'')+'><span>'+label+'</span></label>').join('')
const numberField=(title,key,val,min,max)=>'<label>'+title+'<input name="'+key+'" type="number" value="'+val+'" min="'+min+'" max="'+max+'" required></label>'
let overBudget=false
let selectedCities=new Set(), catalog={}, readyCities=[]
const configKey='municipal-desk-settings-v1'
const savedConfigs=()=>JSON.parse(localStorage.getItem(configKey)||'[]')
function citySelector(){
 return `<section class="runBlock" id="citySelector">
 <div class="row"><h2>Municipalities</h2><span class="pill" id="selectedCount"></span></div>
 <div class="pickTools"><input type="search" id="runCity" aria-label="Find municipalities" placeholder="Search by name or code" dir="auto">
 <select id="cityFilter" aria-label="Municipality group">${options({'':'All municipalities',selected:'Selected only',missing:'No ready register',...Object.fromEntries(Object.entries(kinds).map(([k,v])=>[k,'Gap · '+v]))},'')}</select></div>
 <div class="row pickActions"><button type="button" class="link" id="addCities"></button><button type="button" class="link" id="clearCities">Clear selection</button></div>
 <div id="cityList" role="group" aria-label="Municipalities"></div>
 <div class="configBar"><select id="savedConfigs" aria-label="Saved configurations"></select>
 <button type="button" id="saveConfig" class="link">Save configuration</button><button type="button" id="removeConfig" class="link">Delete</button></div>
 <small>One configuration applies to every selected municipality. This tab restores your settings on reload. Named configurations stay in this browser.</small>
 </section>`
}
function matchedCities(){
 const q=$('#runCity').value.trim().toLowerCase(),key=$('#cityFilter').value
 return data.cities.filter(c=>{
  const row=catalog[c.city]
  return [c.city,c.he,c.code].some(t=>String(t).toLowerCase().includes(q))&&
   (!key||(key==='selected'?selectedCities.has(c.city):key==='missing'?!row?.registers:!!row?.gaps[key]))
 })
}
function paintCities(){
 const matches=matchedCities(), n=selectedCities.size
 $('#selectedCount').textContent=n+' of '+data.cities.length+' selected'
 $('#addCities').textContent='Select all '+matches.length+(matches.length===data.cities.length?'':' matches')
 $('#addCities').disabled=!matches.length
 $('#clearCities').disabled=!n
 const list=$('#cityList')
 list.innerHTML=matches.map(c=>`<label class="choice"><input type="checkbox" data-city-choice="${esc(c.city)}" ${selectedCities.has(c.city)?'checked':''}>
 <span>${esc(c.city)}<small dir="auto">${esc(c.he)} · ${esc(c.code)}</small></span></label>`).join('')||'<p>No matches in this filter.</p>'
 const f=$('#runForm')
 f.elements.seed.disabled=n!==1||$('#eachHome').checked
 if(n!==1)f.elements.seed.value=''
 if(n!==1&&!$('#eachHome').checked)f.elements.onlySeed.checked=false
 f.elements.onlySeed.disabled=n!==1&&!$('#eachHome').checked
 $('#customIndex').hidden=n!==1||$('#eachHome').checked
 $('#previewRun').textContent='Preview scope'+(n?' ('+n+')':'')
}
function configOptions(current=''){
 const entries=savedConfigs()
 $('#savedConfigs').innerHTML='<option value="">Load configuration</option>'+entries.map(item=>`<option value="${esc(item.name)}">${esc(item.name)} (${item.cities.length})</option>`).join('')
 $('#savedConfigs').value=current
 $('#removeConfig').disabled=!current
}
function setupCities(){
 const list=$('#cityList')
 const change=()=>{paintCities();formState();$('#savedConfigs').value='';$('#removeConfig').disabled=true}
 $('#runCity').oninput=$('#cityFilter').onchange=()=>{list.scrollTop=0;paintCities()}
 $('#runCity').onkeydown=e=>{if(e.key==='Enter')e.preventDefault()}
 list.onchange=e=>{
  const city=e.target.dataset.cityChoice
  if(!city)return
  if(e.target.checked)selectedCities.add(city)
  else selectedCities.delete(city)
  change()
  Array.from(list.querySelectorAll('input')).find(i=>i.dataset.cityChoice===city)?.focus({preventScroll:true})
 }
 $('#addCities').onclick=()=>{for(const r of matchedCities())selectedCities.add(r.city);change()}
 $('#clearCities').onclick=()=>{selectedCities.clear();$('#cityFilter').value='';change()}
 $('#eachHome').onchange=()=>{if($('#eachHome').checked)$('#runForm').elements.seed.value='';paintCities()}
 configOptions()
 $('#saveConfig').onclick=()=>{
  try{
   const s=runSpec(), name=prompt('Name this municipality selection and its collection settings')?.trim()
   if(!name)return
   const saved=savedConfigs()
   if(saved.some(x=>x.name===name)&&!confirm('Replace the saved configuration “'+name+'”?'))return
   localStorage.setItem(configKey,JSON.stringify([...saved.filter(x=>x.name!==name),{name,...s}]))
   configOptions(name)
  }catch(e){report(e)}
 }
 $('#removeConfig').onclick=()=>{
  const name=$('#savedConfigs').value
  if(name&&confirm('Delete the saved configuration “'+name+'” from this browser?')){
   localStorage.setItem(configKey,JSON.stringify(savedConfigs().filter(x=>x.name!==name)));configOptions()
  }
 }
 $('#savedConfigs').onchange=e=>{
  const c=savedConfigs().find(x=>x.name===e.target.value)
  if(!c){$('#removeConfig').disabled=true;return}
  if(!c.cities.every(x=>catalog[x]))return report(Error('The saved selection contains a municipality outside the current scope.'))
  selectedCities=new Set(c.cities)
  useSettings(c.spec,c.homepages)
  configOptions(c.name)
 }
 paintCities()
}
const draftKey='desk-tab-scope',refKey='desk-tab-key',balanceKey='desk-tab-balance'
function rememberScope(preview=false){
 const f=$('#runForm')
 if(!f||!f.isConnected)return
 // Save only explicitly enumerated collection settings. Passwords are outside runSpec.
 if(!selectedCities.size||f.querySelector(':invalid')){sessionStorage.removeItem(draftKey);return}
 try{
  sessionStorage.setItem(draftKey,JSON.stringify({...runSpec(),preview,preset:$('#preset').value}))
 }catch{sessionStorage.removeItem(draftKey)}
}
const macRef='desk-mac-key-v1'
function keyRef(){
 return localStorage.getItem(macRef)||sessionStorage.getItem(refKey)
}
function clearRef(ref){
 if(localStorage.getItem(macRef)===ref){
  localStorage.removeItem(macRef)
  localStorage.removeItem(balanceKey)
 }
 sessionStorage.removeItem(refKey)
 sessionStorage.removeItem(balanceKey)
}
function creditStore(){
 return localStorage.getItem(macRef)?localStorage:sessionStorage
}
function creditDetails(){
 return JSON.parse(creditStore().getItem(balanceKey)||'{}')
}
function sameBalance(input,saved){
 // Browsers can format the same amount as 145 or 145.00.
 return input.value!==''&&input.validity.valid&&input.valueAsNumber===Number(saved)
}
function deductCredit(cents,initial,ref){
 const saved=creditDetails()
 if(saved.ref!==ref)return
 const rest=Math.max(0,Math.min(Math.round(Number(saved.balance)*100),initial)-cents)
 creditStore().setItem(balanceKey,JSON.stringify({...saved,balance:(rest/100).toFixed(2),estimated:true}))
}
function attachCredit(scopeKey,reserve){
 const cutoff=JSON.parse(scopeKey).spec.grantUntil
 const input=$('#grantKey'),button=$('#rememberKey'),info=$('#keyStatus')
 const balance=$('#grantBalance'),verified=$('#grantVerified')
 const today=new Date().toDateString()
 const saved=creditDetails()
 const mac=$('#saveMacKey')
 const same=saved.until===cutoff&&saved.day===today
 if(saved.until===cutoff)balance.value=saved.balance||''
 balance.dataset.reserve=reserve
 const update=()=>creditStore().setItem(balanceKey,JSON.stringify({day:new Date().toDateString(),balance:balance.value,
  until:cutoff,confirmed:verified.checked,ref:input.dataset.ref||''}))
 balance.oninput=()=>{verified.checked=false;update()}
 verified.onchange=()=>{
  update()
  if(verified.checked){
   $('#creditHint').textContent=''
   $('#runError').textContent=''
   $('#error').hidden=true
  }
 }
 function display(ref){
  input.disabled=!!ref
  input.dataset.ref=ref||''
  input.value=''
  input.placeholder=ref?'Saved project key':'sk-…'
  mac.hidden=!!ref
  button.textContent=ref?'Forget key':'Keep for this tab only'
  info.textContent=ref?.startsWith('mac-')?'Mac Keychain connected. Forget key deletes the saved copy.':
   ref?'Key ready for this tab. Expires after 12 hours or a desk restart.':'Save on this Mac to reuse across tabs and desk restarts. Only a random reference stays in this browser.'
 }
 async function change(persist){
  const tabRef=input.dataset.ref
  button.disabled=mac.disabled=true
  try{
   if(tabRef){
    await postRun({action:'forgetKey',tabRef})
    clearRef(tabRef)
    verified.checked=false;display(null)
   }else{
    const result=await postRun({action:persist?'saveMacKey':'rememberKey',apiKey:input.value.trim()})
    if(persist)localStorage.setItem(macRef,result.tabRef)
    else sessionStorage.setItem(refKey,result.tabRef)
    display(result.tabRef);update()
   }
  }catch(e){info.textContent=e.message}finally{button.disabled=mac.disabled=false}
 }
 button.onclick=()=>change(false)
 mac.onclick=()=>change(true)
 const tabRef=keyRef()
 if(tabRef){
  button.disabled=mac.disabled=input.disabled=verified.disabled=balance.disabled=true
  info.textContent='Checking saved key…'
  postRun({action:'hasKey',tabRef}).then(({present})=>{
   if(!input.isConnected)return
   if(!present)clearRef(tabRef)
   display(present?tabRef:null)
   verified.checked=!!(present&&same&&saved.ref===tabRef&&saved.confirmed&&sameBalance(balance,saved.balance)&&Math.round(balance.valueAsNumber*100)>=reserve)
  }).catch(e=>{display(null);info.textContent=e.message}).finally(()=>button.disabled=mac.disabled=verified.disabled=balance.disabled=false)
 }else display(null)
}
function previewResult(r,s){
 readyCities=r.rows.filter(t=>!t.skip).map(t=>t.city)
 const api=s.spec.provider==='responses', count=readyCities.length
 overBudget=api&&r.reserve>s.spec.budgetCents
 const list=r.rows.map(t=>`<div class="estimate row"><b>${esc(t.city)}${s.spec.gap&&t.years.length?' · '+t.years.join(', '):''}</b>
 <small>${esc(t.skip||Object.entries(t.counts).map(([k,v])=>fmt(v)+' '+({file:'files',register:'indexes',process:'to process',store:'to import'})[k]).join(' · '))}</small></div>`).join('')
 $('#runPreview').innerHTML=`<div class="row"><h2>${count} of ${r.rows.length} ready</h2>${pill('Local preview')}</div>
 <p>${s.spec.start}–${s.spec.end} · <b>${esc(modeLabel(s.spec))}</b></p>
 ${Object.entries(r.counts).map(([k,v])=>'<div class="row estimate"><span>'+stages[k]+'</span><b>'+fmt(v)+'</b></div>').join('')}
 <details ${count!==r.rows.length||r.rows.length<=4?'open':''}><summary>Breakdown by municipality</summary><div class="previewRows">${list}</div></details>
 <small>Skipped municipalities will stay out of this batch. Register updates and topic translations can change the counts.</small>
 ${r.sample.length?'<details><summary>Example matches</summary>'+r.sample.map(t=>'<p><b>'+esc(t.city)+'</b> · <bdi>'+esc(t.title||t.url)+'</bdi></p>').join('')+'</details>':''}
 ${api&&count?`<section class="creditCheck"><h3>Responses API · ${r.turns} calls at most</h3>
 <p>Set aside <b>$${(r.reserve/100).toFixed(2)}</b> for this batch. Your limit is $${(s.spec.budgetCents/100).toFixed(2)}. ${r.reserve>s.spec.budgetCents?'<strong>Over budget. Reduce the selection or raise the limit.</strong>':''} The desk reserves an estimated upper bound before starting. OpenAI can use purchased credits if the grant runs out.</p>
 <p><a target="_blank" rel="noopener noreferrer" href="https://platform.openai.com/settings/organization/billing/credit-grants">Check remaining grant</a> · <a target="_blank" rel="noopener noreferrer" href="https://platform.openai.com/api-keys">Project API keys</a></p>
 <label>Available promotional credit (USD)<input type="number" id="grantBalance" min="${(r.reserve/100).toFixed(2)}" step="0.01" placeholder="Enter your current balance"></label>
 <small>After each start, the desk subtracts the full reservation. This local estimate cannot see spending elsewhere. Correct it using the grant page when needed.</small>
 <label>Linked organization’s project key<input type="password" id="grantKey" autocomplete="off" placeholder="sk-…" spellcheck="false"></label>
 <button type="button" class="secondary" id="saveMacKey">Save in Mac Keychain</button>
 <button type="button" class="secondary" id="rememberKey">Keep for this tab only</button>
 <small id="keyStatus" role="status">Optional. Keep this key in server memory for 12 hours or until the desk restarts.</small>
 <label class="choice"><input type="checkbox" id="grantVerified">I checked the linked organization, balance and expiry.</label><small id="creditHint" role="alert"></small></section>`:
 '<p>'+(r.turns?'Up to '+r.turns+' Codex turns · Uses Codex allowance':'Local collection only')+'</p>'}
 <button class="primary" id="startRun" data-control="start" disabled>Start collection (${count})</button>
 <small id="startHint"></small>`
 if($('#grantKey'))attachCredit(previewKey,r.reserve)
 rememberScope(true)
 updateRunStatus(runsData)
 $('#runPreview').scrollIntoView({block:'nearest'})
}
function runForm(){
 const gaps=kinds
 return `<form id="runForm" class="panel">
  ${citySelector()}
  <div class="runBlock">
   <div class="row"><h2>Collection scope</h2><button type="reset" class="link">Reset</button></div>
   <label>Coverage target<select name="gap">${options({'':'All eligible years',...gaps},'')}</select></label>
   <fieldset id="families"><legend>Document categories <small>Leave categories and custom types empty for all documents.</small></legend>
    <div class="choices">${checkbox('families',families,[])}</div></fieldset>
   <label>Custom document types<input name="types" dir="auto" maxlength="800" placeholder="e.g. public hearing notice, הודעה לציבור"></label>
   <small>Separate names with commas. A title or URL matching any name qualifies alongside your selected categories. Topics narrow both. Use the publisher’s language.</small>
   <label>Topics <input dir="auto" name="topics" placeholder="e.g. bicycle lanes, cycle paths" maxlength="800"></label>
   <small>Any phrase in the title or URL. Use commas to separate phrases in any language.</small>
   <div class="runGrid">${numberField('From year','start',2023,2020,currentYear+1)}${numberField('Through','end',currentYear,2020,currentYear+1)}</div>
   <label class="choice"><input type="checkbox" name="undated"> Include documents without year clues</label>
   <details id="advancedScope"><summary>Source filters and exclusions</summary>
    <label>Exclude phrases<input name="exclude" dir="auto" placeholder="Comma-separated phrases" maxlength="800"></label>
    <label>Source checks<select name="mode"><option value="due">Due and untried</option><option value="untried">Untried only</option><option value="refresh">Recheck even if recently checked</option></select></label>
    <label class="choice"><input type="checkbox" name="broad"> Check general indexes for topic-specific documents</label>
    <small>General indexes may skip the topic and custom type match. Document filters still apply.</small>
    <label class="choice"><input type="checkbox" name="fresh"> Only download and process links discovered in this run</label>
    <label class="choice"><input type="checkbox" name="articles"> Include approved text articles</label>
    <label class="choice"><input id="eachHome" type="checkbox"> Start at each municipal homepage</label>
    <label id="customIndex">Starting index on an approved host<input name="seed" type="url" placeholder="Optional official register URL" maxlength="2200"></label>
    <label class="choice"><input type="checkbox" name="onlySeed"> Check only this index for links</label>
    <small>An explicit index is checked first, even without matching clues. Its attachments still use your filters. Images and new hosts are excluded.</small>
   </details>
  </div>
  <div class="runBlock">
   <div class="row"><h2>Work to perform</h2><select id="preset" aria-label="Stage preset">${options({...agendas,custom:'Custom stages'},'all')}</select></div>
   <label>Collection mode<select name="workflow">${options(modes,'complete')}</select></label>
   <p id="modeHelp"></p>
   <div id="quickFields" hidden>${numberField('Documents per municipality','documents',10,1,10000)}</div>
   <div id="intervalFields" hidden>${numberField('Minutes between checks','interval',60,5,43200)}</div>
   <label id="scheduleFields" hidden>Repeat<select id="schedule"><option value="1440">Daily</option><option value="10080">Weekly</option><option value="43200">Every 30 days</option></select></label>
   <small id="repeatNote" hidden>Keep the desk server running. Closing the browser is fine. A restart restores schedules at safe checkpoints. Interrupted operations and missing keys require attention.</small>
   <div class="choices stages">${checkbox('lanes',stages,stageSets.all)}</div>

   <details id="workHelp"><summary>What does each stage do?</summary>
    <p><b>Check registers</b> visits official lists and saves new document links.</p>
    <p><b>Download documents</b> saves matching files from known or newly found links.</p>
    <p><b>Extract text &amp; tables</b> processes local files and queues them for review.</p>
    <p><b>Store verified records</b> adds independently checked records to the archive. Full cycle includes the first three stages. Storage requires an explicit choice.</p>
    <p>A pass is one round per municipality. With 10 steps and 2 passes, each municipality gets up to 20 operations across all stages. One file may take several operations.</p>
   </details>
   <div id="advancedWork" hidden><div class="runGrid">${numberField('Steps per city per pass','limit',10,1,500)}${numberField('Passes','passes',1,1,90)}</div>
   <div id="repeat" hidden>${numberField('Minutes between passes','minutes',1440,5,43200)}<small>Repeats while this desk server is running. Restarting pauses advanced runs.</small></div></div>
  </div>
  <div class="runBlock">
   <h2>Search assistance</h2>
   <label>Planning service<select id="planner"><option value="">Local only · No model usage</option>
    <option value="responses">OpenAI Responses API · API credits</option><option value="codex">Codex · Codex allowance</option></select></label>
   <small>Optional planning can translate topic phrases and prioritize official indexes. One initial plan per city, reused on later checks. Optional investigation adds at most one more call.</small>
   <div id="creditFields" hidden>
    <div class="runGrid"><label>Discovery model<select id="apiModel">${options(apiNames,'gpt-5.4-mini')}</select></label>
    <label>Batch limit (USD)<input id="apiBudget" type="number" min="0.01" step="0.01" max="100000" value="10"></label></div>
    <label>Investigate missing sources<select id="investigator">${options({'':'Off',...apiNames},'')}</select></label>
    <small>When work runs out with missing results or open gaps, examine saved official pages for other eligible links. No generated addresses.</small>
    <div id="excerptChoice" hidden><label class="choice"><input type="checkbox" id="shareExcerpt"> Analyze a public document excerpt</label>
    <small>Requests a follow-up even after a match. Sends up to 1,800 extracted characters from one processed document per city. Search leads only. The local terminal records this text.</small></div>
    <details><summary>Check models available to my project</summary>
    <label>Project key for model lookup (blank uses saved key)<input id="lookupKey" type="password" autocomplete="off"></label>
    <button class="link" id="lookupModels" type="button">Check API access</button>
    <small id="lookupStatus">Lists compatible models without starting a model turn. The key is cleared after lookup.</small></details>
    <p>Use a key from your linked API project. The grant does not cover Codex. The desk cannot see your balance or guarantee grant-only billing.</p>
    <div class="runGrid"><label>Stop before this date<input type="date" id="grantUntil" value="2026-12-23"></label>
    <label>Reasoning<select id="apiEffort"><option value="none">None</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="xhigh">Extra high</option></select></label></div>
    <small>None still calls the model. Higher reasoning can use more output tokens and take longer. The output limit includes reasoning tokens.</small>
    <small>New API requests stop at midnight in Israel when this date begins. Check your actual grant before confirming.</small>
   </div>
   <p id="plannerData" hidden>The planner receives the municipality, filters and public register titles and paths. It cannot verify or store records.</p>
   <div id="codexFields" hidden>
    <div class="runGrid"><label>Model<select id="runModel"></select></label><label>Effort<select id="runEffort"></select></label></div>
    <small id="codexStatus" role="status"></small><button type="button" class="link" id="checkCodex">Check Codex access</button>
   </div>
  </div>
  <div class="runActions"><button class="primary" type="submit" id="previewRun">Preview scope</button></div>
  <p id="runError" role="alert"></p>
 </form>`
}
function runSpec(){
 const f=$('#runForm'),fields=new FormData(f),s={}
 if(!f.reportValidity()||!selectedCities.size)throw Error('Choose a municipality and check the settings.')
 for(const k of ['start','end','limit','passes','minutes'])s[k]=Number(fields.get(k))
 s.workflow=fields.get('workflow')
 s.documents=Number(fields.get('documents'))||10
 s.interval=s.workflow==='scheduled'?Number($('#schedule').value):Number(fields.get('interval'))||60
 if(s.workflow!=='advanced')Object.assign(s,{limit:10,passes:1,minutes:1440})
 for(const k of ['topics','types','exclude'])s[k]=runText(fields.get(k))
 for(const k of ['articles','undated','broad','fresh','onlySeed'])s[k]=fields.has(k)
 for(const k of ['families','lanes'])s[k]=fields.getAll(k)
 for(const k of ['seed','gap','mode'])s[k]=(fields.get(k)||'').trim()
 if($('#planner').value==='codex'){
  s.model=$('#runModel').value;s.effort=$('#runEffort').value
  if(!s.model||!s.effort)throw Error('Check Codex access and choose a model and effort.')
 }
 if($('#planner').value==='responses'){
  if(!$('#apiModel').value||$('#apiModel').selectedOptions[0]?.disabled||$('#investigator').selectedOptions[0]?.disabled)throw Error('Choose an available API model.')
  Object.assign(s,{provider:'responses',model:$('#apiModel').value,
   budgetCents:Math.round($('#apiBudget').valueAsNumber*100),investigator:$('#investigator').value,
   excerpt:!!$('#investigator').value&&$('#shareExcerpt').checked,effort:$('#apiEffort').value,grantUntil:$('#grantUntil').value})
 }
 return {spec:s,cities:[...selectedCities],homepages:$('#eachHome').checked}
}
function renderModels(model='',effort=''){
 const names=Object.fromEntries(modelChoices.map(m=>[m.name,m.name]))
 $('#runModel').innerHTML=options({'':'Choose model',...names},model)
 const selected=modelChoices.find(m=>m.name===$('#runModel').value)
 $('#runEffort').innerHTML=options(Object.fromEntries((selected?.efforts||[]).filter(x=>['low','medium','high','xhigh','max'].includes(x)).map(x=>[x,human(x)])),effort)
}
async function loadModels(model,effort){
 const status=$('#codexStatus')
 status.textContent='Checking local Codex access…'
 try{
  modelChoices=(await postRun({action:'models'})).models
  if(status.isConnected){
   renderModels(model,effort)
   if(model&&$('#planner').value==='codex')rememberScope()
   status.textContent=modelChoices.length+' models available. No turn started.'
  }
 }catch(e){status.textContent=e.message}
}
function formState(save=true){
 const f=$('#runForm')
 $('#families').disabled=!!f.elements.gap.value
 const mode=f.elements.workflow.value
 $('#modeHelp').textContent=helpModes[mode]
 for(const [id,shown] of Object.entries({advancedWork:mode==='advanced',quickFields:mode==='quick',
  intervalFields:['persistent','continuous'].includes(mode),scheduleFields:mode==='scheduled'})){
  $('#'+id).hidden=!shown
  for(const el of $('#'+id).querySelectorAll('input,select'))el.disabled=!shown
 }
 $('#repeatNote').hidden=!['persistent','scheduled','continuous'].includes(mode)
 $('#apiBudget').disabled=$('#planner').value!=='responses'
 $('#excerptChoice').hidden=!$('#investigator').value
 $('#repeat').hidden=Number(f.elements.passes.value)<2
 $('#codexFields').hidden=$('#planner').value!=='codex'
 $('#creditFields').hidden=$('#planner').value!=='responses'
 $('#plannerData').hidden=!$('#planner').value
 if(save)rememberScope()
 readyCities=[]
 $('#runError').textContent=''
 previewKey=''
 $('#runPreview').innerHTML='<h2>Scope preview</h2><p>Preview to count matching work in the local ledger. This makes no publisher requests or model calls.</p>'
}
function useSettings(spec,homepages=false){
 const f=$('#runForm')
 f.reset()
 for(const el of f.elements){
  if(!el.name||!(el.name in spec))continue
  const val=spec[el.name]
  if(el.type==='checkbox')el.checked=Array.isArray(val)?val.includes(el.value):val
  else el.value=Array.isArray(val)?val.join(', '):String(val)
 }
 if(spec.gap&&!f.elements.gap.value){
  $('#runError').textContent='This gap is no longer open. Select a new scope.'
  return
 }
 f.elements.workflow.value=spec.workflow||'advanced'
 if(spec.workflow==='scheduled')$('#schedule').value=String(spec.interval)
 $('#preset').value=spec.lanes?'custom':'all'
 $('#planner').value=spec.provider||(spec.model?'codex':'')
 $('#eachHome').checked=homepages
 if(spec.provider==='responses'){
  $('#apiModel').value=spec.model
  $('#apiBudget').value=(spec.budgetCents||1000)/100
  $('#investigator').value=spec.investigator||''
  $('#shareExcerpt').checked=!!spec.excerpt
  $('#grantUntil').value=spec.grantUntil
  $('#apiEffort').value=spec.effort
 }
 paintCities()
 $('#advancedScope').open=!!(homepages||spec.seed||spec.fresh||spec.broad||spec.exclude?.length||spec.mode!=='due'||spec.articles)
 formState()
 if($('#planner').value==='codex')loadModels(spec.model,spec.effort)
}
function tokenText(input,output){
 return fmt(input+output)+' tokens · '+fmt(input)+' input · '+fmt(output)+' output'
}
function workerControls(d){
 const select=$('#workerLimit')
 select.innerHTML=Array.from({length:d.maxWorkers},(_,i)=>'<option value="'+(i+1)+'">'+(i+1)+'</option>').join('')
 select.value=d.workers
 select.onchange=async()=>{
  const workers=Number(select.value)
  select.disabled=true
  try{
   await postRun({action:'workers',workers})
   await refreshRuns()
  }catch(e){select.value=runsData.workers;report(e)}
  finally{select.disabled=false}
 }
}
function batchRows(batch){
 return runsData.runs.filter(j=>j.batch===batch)
}
const clockTime=at=>new Date(at*1000).toLocaleTimeString('en-GB',{hour12:false})
const stepNames={register:'Checking indexes',file:'Downloading',process:'Reading text',store:'Importing',codex:'Planning',investigate:'Checking gaps'}
function batchProgress(g,spec){
 const p=g.progress
 if(!p)return ''
 const since=p.resumed?'Since resume at '+clockTime(p.resumed):'Since start'
 const latest=p.latest?'Last step started '+clockTime(p.latest):g.active?'Waiting for the first step':'No steps yet'
 const steps=[fmt(p.completed)+' steps completed',p.errors&&fmt(p.errors)+' errors',p.interrupted&&fmt(p.interrupted)+' interrupted'].filter(Boolean)
 const work=[fmt(p.registers)+' indexes checked',fmt(p.links)+' new links',fmt(p.files)+' files downloaded',
  p.matched&&fmt(p.matched)+' already in archive',p.duplicates&&fmt(p.duplicates)+' duplicates',fmt(p.processed)+' processed',
  spec?.lanes.includes('store')?fmt(p.stored)+' stored':'Archive writes off'].filter(Boolean)
 const active=Object.keys(stepNames).map(k=>{
  const matching=p.live.filter(x=>x.lane===k)
  if(!matching.length)return ''
  return '<small><b>'+stepNames[k]+'</b> · '+matching.map(x=>esc(x.city)+(x.ref?' #'+x.ref:'')).join(', ')+'</small>'
 }).join('')
 const pending=g.settling?'Finishing current operations':g.running?'Workers checking the queue or waiting between requests':
   g.queued?'Queued for the next available worker':g.waiting?'Waiting for the next scheduled check':g.paused?'Batch paused':''
 return '<div class="batchProgress"><b>'+since+'</b> · '+steps.join(' · ')+
  '<small>'+work.join(' · ')+'</small><small>'+latest+'</small>'+
  (active||pending&&'<small>'+pending+'</small>'||'')+'</div>'
}
function batchCard(g,paused){
 const jobs=batchRows(g.batch)
 const blocked=jobs.filter(j=>j.resumeBlocked).length, ready=g.paused-blocked
 const recoverable=jobs.filter(j=>j.recoverable).length
 const button=(k,v)=>'<button class="link" data-control="'+k+'" data-batch="'+g.batch+'">'+v+'</button>'
 const counts=['running','queued','waiting','paused','settling','finished','failed','stopped']
  .filter(k=>g[k]).map(k=>fmt(g[k])+' '+(k==='settling'?'pausing or stopping':k)).join(' · ')
 const spec=jobs[0]?.spec
 const restore=g.restoreIds.length
 const totals=jobs.reduce((t,j)=>{
  t.links+=j.results.links;t.files+=j.results.deliveries;t.processed+=j.counts.process||0;t.stored+=j.results.imports
  return t
 },{links:0,files:0,processed:0,stored:0})
 const work=g.progress?.resumed&&jobs.length===g.total?'Batch total · '+fmt(totals.links)+' links · '+fmt(totals.files)+' downloads · '+fmt(totals.processed)+' processed'+(spec?.lanes.includes('store')?' · '+fmt(totals.stored)+' stored':''):''

 const label=spec?[modeLabel(spec),spec.start+'–'+spec.end,...(spec.topics||[]),...(spec.families||[]).map(f=>families[f])].join(' · '):''
 return '<article class="runCard groupCard"><div class="batchInfo"><h3>Batch #'+g.batch+' · '+g.total+' municipalities</h3>'+
  '<small>'+esc(label)+'</small><strong>'+counts+'</strong>'+
  batchProgress(g,spec)+(work?'<small>'+work+'</small>':'')+budgetLine(g.batch,true)+
  (restore?'<small>'+restore+' failed runs can return to paused. Completed work and call history stay saved.</small>':'')+
  (recoverable?'<small>'+recoverable+' saved API response'+(recoverable===1?'':'s')+' will be reused on resume.</small>':'')+
  (blocked?'<small>'+blocked+' will remain paused. '+button('attention','Review blocked cities')+'</small>':'')+
  '</div><div class="flex">'+button('cities','View cities')+button('console','Batch terminal')+
  (restore?button('restore','Restore '+restore+' to paused'):'')+
  (g.running+g.queued+g.waiting?button('pause','Pause batch'):'')+
  (ready>0&&!paused&&!g.settling?button('resume','Resume batch ('+ready+')'):'')+
  (g.active+g.paused?button('stop','Stop batch'):'')+'</div></article>'
}
function updateRunStatus(d){
 const u=d.usage
 $('#usageTotals').textContent=tokenText(u.inputs,u.outputs)+' · '+fmt(u.calls)+' reported calls'
 runsData=d
 const paused=d.paused
 const counts={}
 for(const j of d.runs)counts[j.status]=(counts[j.status]||0)+1
 const running=counts.running||0
 const heading=paused?'Collection paused':running?running+' running':counts.queued?'Queued':counts.waiting?'Scheduled':
  d.active?'Finishing steps':counts.paused?'No active workers':'Ready to collect'
 $('#status').textContent=heading
 $('#status').className='badge '+(paused?'warn':'')
 $('#switches').className='panel runStrip '+(paused?'suspended':'')
 const limit=$('#workerLimit')
 if(!limit.disabled&&limit!==document.activeElement)limit.value=d.workers
 $('#deskStatus').innerHTML='<h3>'+heading+'</h3><p>'+
  (paused?'Enable collection first, then resume the batch or cities you want.':
   !d.active&&counts.paused?'Resume a paused batch or municipality to start work.':fmt(d.free)+' GiB free · '+d.reserve+' GiB reserved')+
  '</p><small>Checked '+clockTime(Date.now()/1000)+'</small>'
 $('#queueCounts').textContent=['running','queued','waiting','paused','pausing','stopping'].filter(k=>counts[k]||['running','queued'].includes(k)).map(k=>(counts[k]||0)+' '+k).join(' · ')
 const toggle=$('#toggleCollection')
 toggle.dataset.control=paused?'enable':'pauseAll'
 toggle.textContent=paused?'Enable collection':'Pause all'
 if($('#startRun')){
  const busy=d.runs.some(j=>readyCities.includes(j.city)&&activeRuns.includes(j.status))
  $('#startRun').disabled=paused||!previewKey||!readyCities.length||busy||overBudget
  $('#startHint').textContent=overBudget?'Preview a smaller batch or change the API budget.':!readyCities.length?'No work in scope. Adjust the filters.':busy?'A municipality is now busy. Preview again.':paused?'Enable collection above to start.':''
 }
 $('#batchList').innerHTML=d.groups.map(g=>batchCard(g,paused)).join('')
 const batches=$('#historyBatch')
 const ids=[...new Set(d.runs.map(r=>r.batch).filter(Boolean))].sort((a,b)=>b-a)
 if(batches.dataset.ids!==ids.join(',')){
  const previous=batches.value
  batches.innerHTML='<option value="">All batches</option>'+ids.map(id=>'<option value="'+id+'">Batch #'+id+'</option>').join('')
  batches.dataset.ids=ids.join(',')
  if(ids.includes(Number(previous)))batches.value=previous
 }
 renderHistory()
 stamp()
}
const money=n=>'$'+(n/1e9).toFixed(4).replace(/(\.\d{2})0+$/,'$1')
function budgetLine(batch,inGroup=false){
 const b=runsData.budgets[batch]
 if(!b)return ''
 return '<div class="liveBudget" data-budget="'+batch+'">'+(inGroup?'':'Batch #'+batch+' · ')+
  '<strong>'+money(b.left)+' remaining</strong> of $'+(b.limit/100).toFixed(2)+' batch limit'+
  '<small>Estimated spend '+money(b.spent)+(b.held?' · Pending or unreported '+money(b.held):'')+'</small>'+
  (b.editable?'<button class="link" data-control="budget" data-batch="'+batch+'">Edit batch budget</button>':'')+'</div>'
}
function editBudget(batch){
 const b=runsData.budgets[batch]
 openDialog('Batch #'+batch,'<h2>Change collection budget</h2><p>Applies to every municipality in this batch. The separate OpenAI key limit stays unchanged.</p>'+
  '<p>Estimated spend '+money(b.spent)+' · Reserved '+money(b.held)+'</p>'+
  '<label>New batch limit (USD) <input id="newBudget" type="number" required step="0.01" min="0.01" max="100000" value="'+(b.limit/100).toFixed(2)+'"></label>'+
  '<p>Calls already sent can still incur charges. If the next call cannot fit, that run pauses. Raising the limit leaves paused runs on hold.</p>'+
  '<p id="budgetError" role="alert"></p><button class="primary" id="applyBudget">Save batch limit</button>')
 $('#applyBudget').onclick=async()=>{
  const field=$('#newBudget'),error=$('#budgetError')
  if(!field.reportValidity())return
  try{
   await postRun({action:'budget',batch,previous:b.limit,cents:Math.round(field.valueAsNumber*100)})
   drawer.close()
   await refreshRuns()
  }catch(e){error.textContent=e.message}
 }
}
async function runFiles(j,kind='files',offset=0){
 const d=await api('run-files',{run:j.id,offset})
 const total=kind==='files'?d.localTotal:d.linkTotal
 const rows=d[kind].map(x=>{
  const local=x.path?'<a class="filePath" target="_blank" rel="noopener noreferrer" href="/api/original?run='+j.id+'&amp;item='+x.id+'">'+esc(x.path)+'</a>':''
  return '<section class="docRow"><bdi>'+esc(x.title||'Document #'+x.id)+'</bdi><small>'+
   esc(x.stages?x.stages.map(t=>({file:'Downloaded',duplicate:'Duplicate',process:'Processed',store:'Stored'})[t]).join(' · '):'Publisher link · '+x.status)+
   '</small>'+(local||(x.stages?'<small>Local file unavailable or on hold</small>':''))+
   (x.url?'<div>'+safeUrl(x.url)+'</div>':'')+'</section>'
 }).join('')
 openDialog('Run #'+j.id+' · '+j.city,'<h2>Run documents</h2><div class="flex">'+
  '<button id="localDocs" class="'+(kind==='files'?'primary':'secondary')+'">Local files ('+d.localTotal+')</button>'+
  '<button id="sourceDocs" class="'+(kind==='links'?'primary':'secondary')+'">Discovered links ('+d.linkTotal+')</button></div>'+
  '<p>'+(kind==='files'?'Open the full local path for the original or use the publisher URL below it.':'These links were discovered during this run. Some may fall outside the collection filters.')+'</p>'+
  (rows||'<p>No documents in this section yet.</p>')+
  '<div class="flex"><button class="secondary" id="docPrev" '+(offset?'':'disabled')+'>Previous</button>'+
  '<span>'+Math.min(total,offset+1)+'–'+Math.min(total,offset+20)+' of '+total+'</span>'+
  '<button class="secondary" id="docNext" '+(offset+20>=total?'disabled':'')+'>Next</button></div>')
 const show=(tab,start=0)=>runFiles(j,tab,start).catch(report)
 $('#localDocs').onclick=()=>show('files')
 $('#sourceDocs').onclick=()=>show('links')
 $('#docPrev').onclick=()=>show(kind,offset-20)
 $('#docNext').onclick=()=>show(kind,offset+20)
}
let historyLimit=20
function filterHistory(){
 historyLimit=20
 renderHistory()
}
function historyMatches(){
 const text=$('#historyFilter').value.trim().toLowerCase()
 const batch=Number($('#historyBatch').value),status=$('#historyStatus').value
 return runsData.runs.filter(j=>(!batch||j.batch===batch)&&
  (!status||(status==='attention'?j.resumeBlocked||j.status==='failed'||j.failures:status==='blocked'?j.resumeBlocked:j.status===status))&&
  [j.city,catalog[j.city]?.he||'',j.status,'#'+j.id,'batch #'+j.batch].some(v=>v.toLowerCase().includes(text)))
}
function renderHistory(){
 const paused=runsData.paused
 const jobs=historyMatches(),visible=jobs.slice(0,historyLimit)
 const filtered=$('#historyFilter').value||$('#historyBatch').value||$('#historyStatus').value
 $('#historyCount').textContent=visible.length+' of '+jobs.length+' runs'
 $('#moreRuns').hidden=visible.length===jobs.length
 $('#copyMatches').hidden=!$('#historyBatch').value||!jobs.length
 $('#copyMatches').textContent='Use settings for '+jobs.length+(jobs.length===1?' city':' cities')
 // Open batches already show their shared limits above the form.
 const open=new Set(runsData.groups.map(g=>g.batch))
 const other=[...new Set(visible.map(j=>j.batch))].filter(b=>!open.has(b)&&runsData.budgets[b])
 $('#historyBudgets').innerHTML=other.map(b=>budgetLine(b)).join('')
 $('#runList').innerHTML=visible.map(j=>{
  const ctl=(key,title)=>'<button class="link" data-control="'+key+'" data-job="'+j.id+'">'+title+'</button>'
  const ignored=(j.plan?.ignored_routes?.length||0)+(j.plan?.followup?.ignored_routes?.length||0)
  const action=['queued','running','waiting'].includes(j.status)?ctl('pause','Pause')+ctl('stop','Stop'):
    j.status==='paused'?(paused||j.resumeBlocked?'':ctl('resume','Resume'))+ctl('stop','Stop'):j.status==='pausing'?ctl('stop','Stop'):''
  return `<article class="runCard"><div class="row"><button data-job="${j.id}" data-control="detail">${esc(j.city)} · #${j.id}${j.batch?' · Batch #'+j.batch:''}</button>
  ${pill(human(j.status),j.status==='failed'?'fail':j.status==='paused'||j.failures?'warn':activeRuns.includes(j.status)?'blue':'neutral')}</div>
  <small>${esc(modeLabel(j.spec))}${j.failures?' · '+j.failures+' failed step'+(j.failures===1?'':'s'):''}</small>
  ${(!j.spec.workflow||j.spec.workflow==='advanced')?`<small>Pass ${j.pass} of ${j.spec.passes} · ${j.used} of ${j.spec.limit} steps</small>
  <progress value="${j.used}" max="${j.spec.limit}" aria-label="Pass progress"></progress>`:''}
  <div class="runTotals">${fmt(j.results.links)} new links · ${fmt(j.results.deliveries)} deliveries · ${fmt(j.counts.process)} processed · ${j.spec.lanes.includes('store')?fmt(j.results.imports)+' stored':'Archive writes off'}</div>
  ${j.input_tokens!=null?'<div class="runTotals">API · '+tokenText(j.input_tokens,j.output_tokens)+(j.estimate?' · ~$'+j.estimate.toFixed(5):'')+'</div>':''}
  ${ignored?'<small>'+ignored+' suggestions ignored because they did not match the supplied source list.</small>':''}
  <p dir="auto">${esc(j.resumeBlocked||(j.restorable?(j.message==='Unknown Codex register'?'The planner suggested links outside the source list.':'Another API request halted this run.')+' Restore from batch #'+j.batch+' to keep your progress.':j.recoverable?'Completed API response saved. Resume will reuse it.':j.message))}</p><small>${j.status==='waiting'?'Next pass '+date(j.due):date(j.updated)} · ${esc(j.spec.model||'Local')}</small>
  <div class="flex">${action}${ctl('files','Documents')+ctl('console','Terminal')+ctl('detail','Activity')}${ctl('copy','Use settings')}</div></article>`
 }).join('')||'<p class="empty">'+(filtered?'No matching runs.':'No runs yet. Your first run will appear here.')+'</p>'
}
let lastRefresh=0,pollPending=false
async function refreshRuns(){
 const n=++runRequest,form=$('#runForm')
 const d=await api('runs')
 if(n>lastRefresh&&state.view==='runs'&&form?.isConnected){
  lastRefresh=n
  updateRunStatus(d)
 }
}
async function pollRuns(){
 if(document.hidden||state.view!=='runs'||!$('#runForm')||pollPending)return
 pollPending=true
 try{await refreshRuns()}
 catch(e){
  if(state.view==='runs'&&$('#deskStatus')){
   $('#status').textContent='Status unavailable'
   $('#deskStatus').innerHTML='<h3>Updates interrupted</h3><p>Showing the last known counts. Retrying…</p>'
  }
 }finally{pollPending=false}
}
document.addEventListener('visibilitychange',pollRuns)
async function resumeRuns(body){
 await postRun(body)
 if(drawer.open)drawer.close()
 if(!$('#runForm'))return
 // A Paused filter would hide every city just resumed.
 if(body.batch){
  $('#historyBatch').value=String(body.batch)
  $('#historyStatus').value=$('#historyFilter').value=''
  historyLimit=20
 }
 await refreshRuns()
 const target=body.batch&&$('#batchList [data-batch="'+body.batch+'"]')?.closest('article')
 if(body.batch)(target||$('#history'))?.scrollIntoView({block:'nearest'})
}
async function renderRuns(n){
 clearInterval(runTimer)
 const d=await api('runs',{catalog:1})
 if(n!==seq)return
 catalog=d.catalog
 selectedCities=new Set(state.city?[state.city]:[])
 screenEl.innerHTML=`<section id="switches" class="panel runStrip">
 <div><div id="deskStatus"></div><strong id="queueCounts"></strong></div>
 <label class="workerSetting">Parallel municipalities<select id="workerLimit"></select><small>Shared by all batches</small></label>
 <button id="toggleCollection" class="secondary"></button>
 </section>
 <section id="batchList" aria-label="Open batches"></section>
 <p class="stopHelp"><b>Pause</b> to continue later. <b>Stop</b> ends the run permanently. Saved files, database records and history stay available.</p>
 <div class="runLayout">${runForm()}
 <aside><section class="panel runBlock" id="runPreview"></section>
 <section class="panel runBlock"><h2>API usage</h2><p id="usageTotals" class="runTotals"></p>
 <small>Batch limits are separate. Batches using the same project share its API credits. Usage includes reported Responses API calls only. <a href="https://platform.openai.com/usage" target="_blank" rel="noopener noreferrer">OpenAI usage</a></small></section>
 <section class="panel" id="history"><div class="panelHead"><h2>Run history</h2><button class="secondary" data-control="console">Open terminal</button></div>
 <div class="historySearch">
 <div class="runGrid"><select id="historyBatch" aria-label="Filter by batch"></select>
 <select id="historyStatus" aria-label="Filter by status">${options({'':'All statuses',running:'Running',queued:'Queued',waiting:'Waiting',paused:'Paused',attention:'Needs attention',blocked:'Blocked on resume',failed:'Failed',finished:'Finished',stopped:'Stopped',pausing:'Pausing',stopping:'Stopping'},'')}</select></div>
 <input id="historyFilter" type="search" placeholder="Find a city, status or batch #" aria-label="Search run history">
 <div class="row"><small id="historyCount"></small><button class="link" id="copyMatches" hidden></button></div></div>
 <div id="historyBudgets"></div><div id="runList"></div><button class="secondary" id="moreRuns" hidden>Show 20 more</button></section></aside></div>`
 const f=$('#runForm')
 setupCities()
 workerControls(d)
 historyLimit=20
 $('#historyFilter').oninput=$('#historyStatus').onchange=$('#historyBatch').onchange=filterHistory
 $('#moreRuns').onclick=()=>{historyLimit+=20;renderHistory()}
 $('#copyMatches').onclick=()=>{
  const jobs=historyMatches()
  if(!jobs.length||!$('#historyBatch').value)return
  if(!confirm('Replace the form with settings for '+jobs.length+' matching municipalities from batch #'+jobs[0].batch+'? You can preview before starting a new run. Existing runs stay unchanged.'))return
  selectedCities=new Set(jobs.map(j=>j.city))
  $('#runCity').value=''
  $('#cityFilter').value='selected'
  const homepages=jobs.length>1&&jobs.every(j=>j.spec.seed&&j.spec.seed===catalog[j.city]?.home)
  useSettings(jobs[0].spec,homepages)
  f.scrollIntoView({block:'start'})
 }
 $('#lookupModels').onclick=async()=>{
  const field=$('#lookupKey'),status=$('#lookupStatus')
  const apiKey=field.value.trim()
  field.value=''
  status.textContent='Checking API project…'
  try{
   const {models}=await postRun({action:'projectModels',apiKey,tabRef:apiKey?'':keyRef()})
   if(!field.isConnected)return
   for(const select of [$('#apiModel'),$('#investigator')]){
    for(const opt of select.options)opt.disabled=!!opt.value&&!models.includes(opt.value)
    if(select.selectedOptions[0]?.disabled)select.value=''
   }
   status.textContent=models.length?'Available here · '+models.map(m=>apiNames[m]).join(', '):'No compatible models listed.'
   formState()
  }catch(e){status.textContent=e.message}
 }
 formState(false)
 updateRunStatus(d)
 f.onreset=()=>queueMicrotask(()=>{if(f.isConnected){
  $('#removeConfig').disabled=!$('#savedConfigs').value
  paintCities();formState()
 }})
 f.oninput=e=>{if(!e.target.closest('#citySelector'))formState()}
 f.onchange=e=>{
  if(e.target.closest('#citySelector'))return
  const k=e.target.id
  if(k==='preset'&&stageSets[e.target.value]){
   for(const el of f.querySelectorAll('[name=lanes]'))el.checked=stageSets[e.target.value].includes(el.value)
  }
  if(e.target.name==='lanes')$('#preset').value='custom'
  if(k==='planner'&&e.target.value==='codex')loadModels()
  if(k==='runModel')renderModels(e.target.value)
  formState()
 }
 $('#checkCodex').onclick=()=>{formState();loadModels()}
 f.onsubmit=async e=>{
  e.preventDefault()
  $('#error').hidden=true
  try{
   formState()
   const spec=runSpec(), key=JSON.stringify(spec)
   const r=await postRun({action:'preview',...spec})
   if(!f.isConnected||key!==JSON.stringify(runSpec()))return
   previewKey=key
   previewResult(r,spec)
  }catch(e){$('#runError').textContent=e.message}
 }
 if(draft&&draft.city===state.city){useSettings(draft);draft=null}
 else if(!state.city){
  const saved=JSON.parse(sessionStorage.getItem(draftKey)||'null')
  if(saved&&saved.cities.every(city=>catalog[city])){
   selectedCities=new Set(saved.cities)
   useSettings(saved.spec,saved.homepages)
   $('#preset').value=saved.preset||'custom'
   queueMicrotask(()=>{
    if(f.isConnected&&saved.preview&&$('#planner').value!=='codex')f.requestSubmit()
   })
  }
 }
 runTimer=setInterval(()=>{
  if(state.view!=='runs')return clearInterval(runTimer)
  pollRuns()
 },2000)
}
async function commandRun(action,id,batch){
 const job=runsData.runs.find(j=>j.id===id)
 const body={action,id,city:job?.city}
 let reservation=0
 try{
  $('#error').hidden=true
  if(action==='cities'||action==='attention'){
   $('#historyBatch').value=String(batch)
   $('#historyFilter').value=''
   $('#historyStatus').value=action==='attention'?'blocked':''
   filterHistory()
   $('#history').scrollIntoView({block:'start'})
   return
  }
  if(action==='budget')return editBudget(batch)
  if(action==='restore'){
   const ids=runsData.groups.find(g=>g.batch===batch)?.restoreIds
   if(!ids?.length||!confirm('Restore '+ids.length+' failed runs in batch #'+batch+' to paused? This keeps completed work and history. No collection or API call starts until you resume.'))return
   await postRun({action,batch,ids})
   await refreshRuns()
   return
  }
  if(action==='files')return await runFiles(job)
  if(action==='console')return showConsole(id||0,batch||0)
  if(action==='resume'&&(job?.keyMissing||batch&&runsData.runs.some(r=>r.batch===batch&&r.status==='paused'&&r.keyMissing))){
   return restoreKey(batch?{action,batch}:body)
  }
  if(batch){
   const effect=action==='stop'?'This permanently ends all active and paused runs in this batch. Files, database records and history stay saved. Choose Pause to continue later.':
    action==='resume'?'Only eligible paused cities will resume. Blocked cities remain paused.':'You can resume the batch later. Requests already sent may still be billed.'
   if(!confirm(human(action)+' batch #'+batch+'? '+effect))return
   if(action==='resume')return await resumeRuns({action,batch})
   await postRun({action,batch})
   await refreshRuns()
   return
  }
  if(action==='resume')return await resumeRuns(body)
  if(action==='detail'){
   const j=(await api('runs',{id})).runs[0]
   openDialog('Run #'+id,'<h2>'+esc(j.city)+'</h2>'+line('Status',human(j.status))+line('Mode',modeLabel(j.spec))+
    (j.input_tokens!=null?line('API usage',tokenText(j.input_tokens,j.output_tokens)):'')+'<p>'+esc(j.message)+'</p>'+sub('Collection settings',j.spec)+(j.plan?sub('Search plan',j.plan):'')+
    '<h3>Completed operations</h3>'+Object.entries(j.counts).map(([k,v])=>line(stages[k]||'Planning',v)).join('')+
    line('Unchanged responses',j.results.unchanged)+line('Duplicate files',j.results.duplicates)+
    '<h3>Recent activity</h3>'+j.steps.map(t=>'<details><summary>'+esc(t.lane==='codex'?'Planning':human(t.lane))+' · '+esc(t.status)+' · '+date(t.at)+'</summary><p dir="auto">'+esc(t.label)+'</p>'+
      (t.ref?'<button class="link" data-detail="'+(['register','file'].includes(t.lane)?'source':'item')+'" data-id="'+t.ref+'">Open #'+t.ref+'</button>':'')+
      '<pre>'+esc(JSON.stringify(JSON.parse(t.detail),null,2))+'</pre></details>').join('')+
      '<div class="flex"><button class="secondary" data-view="issues" data-city="'+esc(j.city)+'">Issues</button><button class="secondary" data-view="documents" data-city="'+esc(j.city)+'">Documents</button></div>')
   return
  }
  if(action==='copy'){draft=job.spec;go('runs','',job.city);return}
  if(action==='enable'){
   if(!confirm('Release the current collection pause ('+runsData.markers.join(', ')+')? This also enables manual archive commands. No job will start until you choose Start or Resume.'))return
   body.key=runsData.key
  }
  if(action==='pauseAll'&&!confirm('Pause all collection runs and the command-line municipal collector?'))return
  if(action==='stop'&&!confirm('Permanently end run #'+id+' for '+job.city+'? Files, database records and history stay saved. Choose Pause to continue later.'))return
  if(action==='start'){
   const selection=runSpec(),s=selection.spec,count=readyCities.length
   if(!count||previewKey!==JSON.stringify(selection))throw Error('Preview the current settings first.')
   const store=s.lanes.includes('store'),api=s.provider==='responses'
   Object.assign(body,{...selection,cities:readyCities,allowStore:store,allowCodex:!!s.model&&!api})
   if(api){
    const balance=$('#grantBalance')
    reservation=Number(balance.dataset.reserve)
    const key=$('#grantKey'),ref=key.dataset.ref,verified=$('#grantVerified')
    if(verified.disabled)throw Error('Checking the saved key. Try Start again in a moment.')
    if(!ref&&!key.value.trim()){
     key.focus()
     throw Error('Enter the project key or connect a saved key.')
    }
    if(!balance.value||!balance.reportValidity()){
     balance.focus()
     throw Error('Enter an available balance that covers this batch.')
    }
    const saved=creditDetails()
    if(ref&&ref!==keyRef())throw Error('The saved key changed. Preview again to reconnect.')
    if(ref&&saved.ref===ref&&(!sameBalance(balance,saved.balance)||saved.until!==s.grantUntil))
     throw Error('The saved balance or expiry changed in another preview. Preview again to load it.')
    if(!verified.checked||ref&&(saved.ref!==ref||saved.day!==new Date().toDateString()||!saved.confirmed)){
     verified.checked=false
     verified.focus()
     const message='Confirm the balance and expiry using the checkbox above Start collection.'
     $('#creditHint').textContent=message
     throw Error(message)
    }
    Object.assign(body,{allowAPI:true,allowExcerpt:s.excerpt,tabRef:$('#grantKey').dataset.ref||'',apiKey:$('#grantKey').value.trim(),availableCents:Math.round(balance.valueAsNumber*100)})
   }
   if(!confirm('Start '+count+' of '+selection.cities.length+' municipalities? '+modeLabel(s)+
      (api?'\nUp to '+count*(s.investigator?2:1)+' Responses API calls. Batch limit $'+(s.budgetCents/100).toFixed(2)+'. '+(s.excerpt?'Send one public excerpt per city. ':'')+' Purchased credits may be used if the grant runs out.':
      s.model?'\nUp to '+count+' Codex turns using '+s.model+' ('+s.effort+'). This uses Codex allowance.':'')+
      (store?'\nThis can write independently verified records to the municipal archive.':'\nNew files remain in the collection ledger for review.')))return
   $('#startRun').disabled=true
   if(api)$('#grantKey').value=''
  }
  await postRun(body)
  if(reservation)deductCredit(reservation,body.availableCents,body.tabRef)
  if(action==='start'&&$('#runForm')){
   formState()
   $('#historyBatch').value=$('#historyStatus').value=$('#historyFilter').value=''
   historyLimit=20
  }
  await refreshRuns()
  if(action==='start')$(body.cities.length>1?'#switches':'#runList')?.scrollIntoView({block:'nearest'})
 }catch(e){
  report(e)
  if($('#runError'))$('#runError').textContent=e.message
  if($('#startHint'))$('#startHint').textContent=e.message
 }
}
document.addEventListener('click',e=>{
 const source=e.target.closest('[data-register]')
 if(source){
  draft={city:source.dataset.city,seed:source.dataset.register,onlySeed:true,fresh:true,mode:'refresh'}
  go('runs','',draft.city)
  return
 }
 const b=e.target.closest('[data-control]')
 if(b)commandRun(b.dataset.control,Number(b.dataset.job),Number(b.dataset.batch))
})

function restoreKey(body){
 const jobs=body.batch?batchRows(body.batch).filter(j=>j.status==='paused'&&!j.resumeBlocked):runsData.runs.filter(j=>j.id===body.id)
 const savedPlans=jobs.filter(j=>j.recoverable).length
 const title=body.batch?'Resume batch #'+body.batch:'Resume '+jobs[0].city
 openDialog('Resume collection','<h2>'+esc(title)+'</h2><p>'+jobs.length+' eligible '+(jobs.length===1?'municipality':'municipalities')+' · Up to '+Math.min(jobs.length,runsData.workers)+' at a time. '+
  (savedPlans?'Reusing '+savedPlans+' completed API response'+(savedPlans===1?'':'s')+'. ':'')+
  'Check the current grant. The original batch limit still applies. Calls already sent are never repeated automatically.</p>'+
  '<label>Project key <input id="resumeKey" type="password" autocomplete="off"></label><p><label>Available credit in USD <input id="resumeCredit" type="number" min="0.01" step="0.01"></label></p>'+
  '<p id="resumeError" role="alert"></p><button class="primary" id="restoreKey">Confirm and resume</button>')
 const tabRef=keyRef(),saved=creditDetails()
 if(tabRef){
  $('#resumeKey').placeholder='Leave blank to use saved key'
  $('#resumeKey').closest('label').firstChild.textContent='Saved key selected · Optional override '
  if(saved.ref===tabRef&&saved.day===new Date().toDateString())$('#resumeCredit').value=saved.balance
 }
 $('#restoreKey').onclick=async()=>{
  const el=$('#resumeKey'),err=$('#resumeError')
  const args={...body,tabRef,apiKey:el.value.trim(),availableCents:Math.round($('#resumeCredit').valueAsNumber*100),allowAPI:true}
  el.value=''
  const confirmBtn=$('#restoreKey')
  confirmBtn.disabled=true
  try{await resumeRuns(args)}catch(e){err.textContent=e.message;confirmBtn.disabled=false}
 }
}
function showConsole(run,batch=0){
 openDialog('Collection terminal'+(batch?' · Batch #'+batch:run?' · #'+run:' · All runs'),
  '<div class="flex"><button class="secondary" id="older">Older</button><button class="secondary" id="newer">Newer</button>'+
  '<button class="secondary" id="follow">Pause display</button><button class="link" id="native">Open Mac Terminal · All runs</button></div>'+
  '<p id="consoleStatus">Live · Read only</p><pre id="stream" tabindex="0"></pre>'+
  '<small>Settings, model messages, operations and results. Files appear as references. Closing this window leaves collection running.</small>')
 const stream=$('#stream'),status=$('#consoleStatus'),follow=$('#follow')
 let lines=[],live=true,busy=false
 function paint(){
  follow.textContent=live?'Pause display':'Follow live'
  status.textContent=(live?'Live':'Display paused')+' · '+lines.length+' events in view'
  stream.textContent=lines.map(row=>row.text).join('\n\n')||'Waiting for collection activity…'
  stream.scrollTop=live?stream.scrollHeight:0
 }
 async function read(which){
  if(busy||!stream.isConnected||!drawer.open)return
  busy=true
  try{
   const params={run,batch}
   if(which==='older')params.before=lines[0]?.id||0
   if(which==='newer'||which==='poll')params.after=lines.at(-1)?.id||0
   const rows=await api('console',params)
   if(!stream.isConnected||!drawer.open||(!live&&which==='poll'))return
   if(!rows.length&&lines.length){if(!live)status.textContent='No more events in this direction';return}
   lines=which==='poll'?[...lines,...rows].slice(-150):rows
   paint()
   if(which==='poll'&&rows.length===50)setTimeout(()=>{if(live)read('poll')},50)
  }catch(e){status.textContent=e.message}finally{busy=false}
 }
 $('#older').onclick=()=>{live=false;paint();read('older')}
 $('#newer').onclick=()=>{live=false;paint();read('newer')}
 follow.onclick=()=>{live=!live;paint();if(live)read('latest')}
 $('#native').onclick=async()=>{try{await postRun({action:'terminal'})}catch(e){status.textContent=e.message}}
 read('latest')
 const timer=setInterval(()=>{if(!drawer.open||!stream.isConnected)clearInterval(timer);else if(live)read('poll')},1500)
 drawer.addEventListener('close',()=>clearInterval(timer),{once:true})
}
