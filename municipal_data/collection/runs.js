'use strict'
// All run actions use the desk's existing same-origin API and escaped rendering helpers.
const stages={register:'Check registers',file:'Download documents',process:'Extract text & tables',classify:'Classify documents',store:'Retry pending imports'}
const families={protocols:'Council & committees',finance:'Budget & finance',planning:'Planning',audit:'Audit',work_plans:'Work plans',procurement:'Tenders',other:'Untagged'}
const activeRuns=['queued','running','waiting','pausing','stopping']
const agendas={all:'Collect and classify documents',discover:'Find links only',fetch:'Download only',local:'Extract saved files',classify:'Classify saved text',store:'Retry pending imports'}
const stageSets={all:['register','file','process','classify'],classify:['classify'],local:['process'],discover:['register'],fetch:['file'],store:['store']}
const modes={complete:'Run once',calendar:'Start on a future date',quick:'Limit documents',persistent:'Until success',scheduled:'On a schedule',continuous:'Monitor continuously',advanced:'Set steps and passes'}
const helpModes={
 calendar:'Each run checks for eligible work at the selected time. Starts may be delayed by sleep or busy workers. If the previous run overlaps the next start, the schedule pauses.',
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
const codexClass=name=>name==='codex'||name?.startsWith('codex:')
const paidClass=s=>!!s.classModel&&!codexClass(s.classModel)
// A running Desk can serve refreshed scripts before its backend is restarted.
const supportedAgent=d=>['source-agent-4.6','source-agent-4.6.1','source-agent-4.6.2','source-agent-4.6.3','source-agent-4.6.4','source-agent-5'].includes(d?.sourceAgentPolicy)
const agentVersion=d=>supportedAgent(d)?d.sourceAgentPolicy.slice('source-agent-'.length):'5'
const separateArchive=()=>runsData?.sourceAgentPolicy==='source-agent-5'
const supervisedHelp='Two reviewers independently check the original. Context-only records stay out of decision extraction. Automatic approval applies only to new eligible results in this run.'
const catalogueAvailable=d=>['gpt-6.2-sol','gpt-6-luna','gpt-6.1-terra','codex:gpt-6.2-sol'].includes(d?.catalogueModel)
const catalogueEligible=select=>select.value==='agent'&&(agentProvider(select).value!=='codex'||runsData?.catalogueReviewFormat>=8)&&
 (select.id==='finishWorkflow'?!$('#finishArchiveOnly')?.checked:$('#preset')?.value!=='historical')
const matchedReaders=d=>d?.catalogueReviewFormat>=9
const defaultReader=d=>d?.catalogueReviewFormat>=10&&d.catalogueModel==='gpt-6.2-sol'?'gpt-6.2-sol':
 matchedReaders(d)&&d.catalogueModel==='gpt-6.1-terra'?'gpt-6.1-terra':'gpt-6-luna'
const classificationName=s=>s.catalogueModel==='gpt-6.2-sol'?'Sol Low for all PDFs, including scans · Up to one Astra Low check per PDF for critical conflicts':
 s.catalogueModel==='gpt-6.1-terra'?'Terra Low first, Luna Medium second, Terra Low verification · Sol Low for other files':
 s.catalogueModel==='gpt-6-luna'?'Luna Medium first and second, Terra Low verification · Sol Low for other files':
 s.agentReview?'Sol Low':
 s.classModel+' · '+s.classEffort
const updateWarning='Update checks can download archived files again, even if the contents have not changed.'
const sourceChecks={new:'New documents · skip saved URLs',due:'Check for updates when due',refresh:'Recheck even if recently checked'}
const fieldChoice=(id,d=runsData)=>'<label '+(d?.fieldRuns||d?.supervisedAgent?'':'hidden')+'>Classification workflow<select id="'+id+'"><option value="legacy">Existing classifier</option>'+
 (d?.fieldRuns?'<option value="fields">Verified fields · GPT-6.2 Sol Low</option>':'')+
 (d?.supervisedAgent?(supportedAgent(d)?'<option value="agent">Source Agent '+agentVersion(d)+' · Supervised'+(catalogueAvailable(d)?'':' · GPT-6.2 Sol Low')+'</option>':'<option disabled>Restart Collection Desk to load Source Agent 5</option>'):'')+'</select></label>'+
 '<label hidden>Archive approval<select id="'+id+'Archive"><option value="manual">Manual · Review every document</option><option value="verified">Automatic · Verified only</option><option value="eligible">Automatic · Verified + context-only</option></select><small>Verified documents can continue to Decision Desk for source review. Context-only documents are for reference and never enter decision extraction. Choose Manual to inspect every proposal first.</small></label>'+
 '<label hidden>Classification provider<select id="'+id+'Provider">'+
 (d?.codexFallback?'<option value="apiFirst">API credit first, then signed-in Codex</option>':'')+
 '<option value="responses">Responses API only · API credits</option>'+
 (d?.agentCodex?'<option value="codex">Signed-in Codex · Account allowance</option>':
  '<option value="codex" disabled>Signed-in Codex · Restart Collection Desk to enable</option>')+'</select></label>'+
 (catalogueAvailable(d)?'<label class="choice" hidden><input type="checkbox" checked id="'+id+'Catalogue"><span>Read PDF text first<small>For new PDFs, send extracted text or local OCR. Readers can request a page image to resolve unclear evidence. '+(matchedReaders(d)?'The same readers continue on either provider.':'Signed-in Codex uses Sol Low.')+' Unresolved conflicts stay in Review. Uncheck for full review with Sol Low.</small></span></label>':'')+
 (d?.catalogueReviewFormat>=8?'<label hidden>'+(d.catalogueReviewFormat>=10?'PDF review':matchedReaders(d)?'First PDF reader':'First API reader')+'<select id="'+id+'FirstReader">'+
  (d.catalogueReviewFormat>=10?'<option value="gpt-6.2-sol">Sol Low · All PDFs, including scans</option>':'')+
  '<option value="gpt-6-luna">Luna Medium · Lower cost</option><option value="gpt-6.1-terra">Terra Low</option></select><small></small></label>':'')+
 (d?.codexFallback?'<label class="choice" hidden><input type="checkbox" id="'+id+'Background"><span>Discounted background review<small>40% lower API token rates. Each request targets 8 hours. OpenAI temporarily stores responses and cache savings can vary. Keep the Desk running.</small></span></label>':'')+
 (d?.localOcr?'<label class="choice" hidden><input type="checkbox" id="'+id+'Ocr"><span>Save local OCR for search'+
  (d.agentOcr?'<small>Keep scan text for private search. Text-first classification can use local OCR even when this is off.':'<small>Hebrew OCR runs after classification. Check matches on the original page.')+'</small></span></label>':'')+
 (d?.paidScan?'<label class="choice" hidden><input type="checkbox" id="'+id+'PaidOcr"><span>Check difficult scans with Terra Low · Paid API<small>'+
  (d.agentOcr?'Source Agent can request a closer reading of a difficult page before finishing.':'Check every retained scan after classification.')+' Uses the shared API budget, even with Codex classification.</small></span></label>':'')+
 (d?.agentOcr?'<label hidden>Paid OCR coverage<select id="'+id+'ScanCoverage"><option value="targeted">Only pages requested by Source Agent</option><option value="full">Requested pages plus all remaining retained scans</option></select></label>':'')
function scanSummary(s){
 if(!s.scanOcr)return ''
 if(s.ocrMode==='local'&&catalogueAvailable(s))return 'Use local OCR for scanned pages and keep it for private search.'
 if(s.ocrMode==='local')return 'The selected classifier receives local OCR hints with scanned pages. Hints can add input tokens and remain available for private search.'
 if(!s.paidOcr)return 'Local OCR runs on retained scans after classification.'
 const pages=s.ocrMode==='targeted'?'only scanned pages requested during classification, even if the document is later excluded':
  s.ocrMode==='full'?'requested pages during classification and remaining scans in retained documents afterwards':'retained scans after classification'
 return 'Terra Low checks '+pages+'. OpenAI receives the page and local readings. Up to three paid requests per page use the shared API limit. Check findings against the original.'
}
const hybridScan=select=>select.value==='agent'&&!!$('#'+select.id+'Ocr')?.checked&&!!$('#'+select.id+'PaidOcr')?.checked
const archivePolicy=s=>s.archiveMode==='eligible'?'Automatically archive verified and context-only documents. Context stays out of decision extraction.':
 s.archiveMode==='verified'?'Automatically archive verified documents. Context-only documents wait in Review.':''
const agentProvider=select=>$('#'+select.id+'Provider')
function defaultAgentProvider(d){
 return d?.codexFallback?'apiFirst':'responses'
}
function signedWorkflow(select){
 $('#'+select.id+'Archive').closest('label').hidden=select.value!=='agent'
 const ocr=$('#'+select.id+'Ocr')
 if(ocr)ocr.closest('label').hidden=select.value!=='agent'
 const paid=$('#'+select.id+'PaidOcr')
 if(paid){
  const show=select.value==='agent'&&ocr?.checked
  paid.closest('label').hidden=!show
  if(!show)paid.checked=false
  const coverage=$('#'+select.id+'ScanCoverage')
  if(coverage)coverage.closest('label').hidden=!show||!paid.checked
 }
 const provider=agentProvider(select)
 provider.closest('label').hidden=select.value!=='agent'
 const catalogue=$('#'+select.id+'Catalogue')
 if(catalogue)catalogue.closest('label').hidden=!catalogueEligible(select)
 const first=$('#'+select.id+'FirstReader')
 const legacy=first?.querySelector('option[value="codex:gpt-6.2-sol"]')
 if(legacy){
  legacy.hidden=legacy.disabled=provider.value!=='codex'
  if(legacy.disabled&&legacy.selected)first.value=defaultReader(runsData)
 }
 if(first){
  const label=first.closest('label')
  label.hidden=!catalogueEligible(select)||!catalogue?.checked||provider.value==='codex'&&!matchedReaders(runsData)
  label.querySelector('small').textContent=first.value==='gpt-6.2-sol'
   ?'Sol Low reads and verifies native text and local OCR. Only conflicting dates, types or reversed headline numbers can trigger one Astra Low check per PDF.'
   :first.value==='codex:gpt-6.2-sol'?'Sol Low handles all readings.':'Luna Medium reads the PDF independently. Terra Low verifies the proposed fields.'
 }
 const background=$('#'+select.id+'Background')
 if(background)background.closest('label').hidden=select.value!=='agent'||provider.value==='codex'
 return select.value==='agent'&&provider.value==='codex'
}
const fieldMode=spec=>spec.agentReview?'agent':spec.fieldReview?'fields':'legacy'
function restoreWorkflow(select,spec){
 select.value=fieldMode(spec)
 const ocr=$('#'+select.id+'Ocr')
 if(ocr)ocr.checked=!!spec.scanOcr
 const paid=$('#'+select.id+'PaidOcr')
 if(paid)paid.checked=false
 $('#'+select.id+'Archive').value=spec.archiveMode||(!spec.workflow&&matchedReaders(runsData)?'eligible':'manual')
 agentProvider(select).value=spec.codexFallback?'apiFirst':spec.agentReview&&codexClass(spec.classModel)?'codex':'responses'
 const catalogue=$('#'+select.id+'Catalogue')
 if(catalogue)catalogue.checked=!spec.workflow||catalogueAvailable(spec)
 const first=$('#'+select.id+'FirstReader')
 if(first){
  if(spec.catalogueModel==='codex:gpt-6.2-sol'&&matchedReaders(runsData)&&!first.querySelector('option[value="codex:gpt-6.2-sol"]'))
   first.add(new Option('Sol Low · Saved signed-in configuration',spec.catalogueModel))
  first.value=catalogueAvailable(spec)?spec.catalogueModel:defaultReader(runsData)
  if(!first.value)first.value=defaultReader(runsData)
 }
 const background=$('#'+select.id+'Background')
 if(background)background.checked=!!spec.backgroundReview
 if(!select.value){
  select.closest('label').hidden=false
  select.add(new Option('Saved workflow disabled · choose another','',true,true))
  select.selectedOptions[0].disabled=true
 }
}
function applyFields(s,select){
 const mode=select.value
 if(mode==='legacy')return
 if(!mode)throw Error('Select an available classification workflow.')
 if(mode==='agent'&&agentProvider(select).selectedOptions[0]?.disabled)throw Error('Restart Collection Desk to use signed-in Codex with Source Agent.')
 if(mode==='agent'){
  s.agentReview=true;s.archiveMode=$('#'+select.id+'Archive').value
  if(agentProvider(select).value==='apiFirst')s.codexFallback=true
  if(catalogueEligible(select)&&$('#'+select.id+'Catalogue')?.checked)
   s.catalogueModel=signedWorkflow(select)&&!matchedReaders(runsData)?'codex:gpt-6.2-sol':$('#'+select.id+'FirstReader')?.value||defaultReader(runsData)
  if(agentProvider(select).value!=='codex'&&$('#'+select.id+'Background')?.checked)s.backgroundReview=true
  s.scanOcr=!!$('#'+select.id+'Ocr')?.checked
  if(hybridScan(select))s.paidOcr=true
  const coverage=$('#'+select.id+'ScanCoverage')
  if(s.scanOcr&&coverage)s.ocrMode=s.paidOcr?coverage.value:'local'
 }
 Object.assign(s,{fieldReview:true,classModel:signedWorkflow(select)?'codex:gpt-6.2-sol':'gpt-6.2-sol',classEffort:'low',economy:false,reviewBeforeMerge:true})
 if(!s.lanes.includes('process'))s.lanes.push('process')
}
function costParts(t,reserved=0){
 const parts=[]
 if(t.creditUnits)parts.push((t.creditUnits/1e8).toFixed(t.creditUnits<500000?5:2)+' Codex credits')
 if(t.equivalent)parts.push('≈ $'+(t.equivalent/1e9).toFixed(4)+' API equivalent')
 if(t.usd)parts.push('$'+(t.usd/1e9).toFixed(4)+' API')
 if(t.webUSD)parts.push('$'+(t.webUSD/1e9).toFixed(4)+' Brave')
 if(t.serper!=null)parts.push(fmt(t.serper)+' Serper credits')
 if(t.rejected_before_inference)parts.push(fmt(t.rejected_before_inference)+' refused before inference ($0)')
 if(t.unknown)parts.push(t.unpriced?fmt(t.unpriced)+' tokens unpriced':'Usage incomplete')
 if(reserved)parts.push('$'+(reserved/1e9).toFixed(4)+' reserved')
 return parts.join(' · ')||'No metered usage recorded'
}
function costEstimate(jobs){
 const total={},all=jobs.map(j=>j.charges).filter(Boolean)
 let reserved=0
 for(const row of all){
  for(const [key,value] of Object.entries(row.total))total[key]=(total[key]||0)+value
  reserved+=row.reserved
 }
 return all.length===jobs.length?costParts(total,reserved):null
}
const liveCosts=new Map()
function costSummary(jobs,button,scope){
 const key=scope&&new URLSearchParams(scope).toString()
 const estimate=costEstimate(jobs)
 const live=key&&!estimate
 const value=estimate||liveCosts.get(key)?.text||(live?'Checking usage…':'On request')
 return '<small class="costSoFar"><b>Estimated cost so far</b> · <span'+(live?' data-live-cost="'+esc(key)+'"':'')+'>'+esc(value)+'</span> '+button('costs','Breakdown')+'</small>'
}
// Quick status refreshes replace the cards. Keep receipt reads outside that path.
async function refreshWorkCosts(panel){
 if(document.hidden)return
 for(const node of panel.querySelectorAll('[data-live-cost]')){
  const key=node.dataset.liveCost
  const previous=liveCosts.get(key)
  if(previous?.pending||previous?.next>Date.now())continue
  const entry={pending:true,text:previous?.text||'Checking usage…'}
  liveCosts.set(key,entry)
  try{
   const rows=await api('run-costs',Object.fromEntries(new URLSearchParams(key)))
   const value=rows.length&&costEstimate(rows)
   if(!value)throw Error('Missing usage')
   entry.text=value+' · '+clockTime(Date.now()/1000)
  }catch{
   entry.text='Estimate unavailable · retrying'
  }finally{
   entry.pending=false
   entry.next=Date.now()+120000
   for(const current of panel.querySelectorAll('[data-live-cost]')){
    if(current.dataset.liveCost===key)current.textContent=entry.text
   }
  }
 }
}
async function showCosts(jobs,scope){
 if(jobs.some(j=>!j.charges)){
  const first=jobs[0]
  const prior=new Map(jobs.map(j=>[j.id,j]))
  openDialog('Collection costs','<p id="loadingCosts">Checking usage receipts…</p>')
  const loading=$('#loadingCosts')
  try{
   const rows=await api('run-costs',scope||{batch:first.batch})
   if(!drawer.open||!loading.isConnected)return
   if(!rows.length||jobs.some(j=>!rows.some(r=>r.id===j.id)))throw Error('Cost details unavailable. Refresh and try again.')
   jobs=rows.map(r=>({...prior.get(r.id),...r}))
  }catch(e){loading.textContent=e.message;return}
 }
 const html=jobs.map(j=>{
  const c=j.charges,t=c.total,ready=(j.fieldCounts?.verified||0)+(j.fieldCounts?.context||0)
  const stored=j.fieldCounts?.stored||0
  const unit=j.spec?._archiveScope==='enrich'?'enriched record':j.spec?._archiveScope==='new'?'newly stored document':'archive write'
  const amount=c.documents.reduce((a,x)=>({creditUnits:a.creditUnits+(x.creditUnits||0),equivalent:a.equivalent+(x.equivalent||0),usd:a.usd+(x.usd||0),unknown:a.unknown||x.unknown}),{creditUnits:0,equivalent:0,usd:0})
  const line=(label,value)=>'<p><b>'+esc(label)+'</b><br>'+esc(value)+'</p>'
  const byStage={initial:'First reading',independent:'Independent reading',adjudicate:'Adjudication',search:'Web search',discovery:'Search assistance',ocr:'Scan OCR · Terra Low'}
  return '<section class="resumePlan"><h3>'+esc(j.city)+' · #'+j.id+' · '+esc(human(j.status))+'</h3>'+
   line('Estimated cost so far',costParts(t,c.reserved))+
   (j.spec?.agentReview&&stored&&!c.reserved&&!t.unknown&&t.usd?line('API cost per '+unit+' ('+fmt(stored)+')','$'+(t.usd/1e9/stored).toFixed(4)+' including discovery, OCR and unsuccessful attempts'):'')+
   (t.unknown?'<p>Partial estimate. Some calls have missing or incomplete usage records.</p>':'')+
   (t.equivalent?line('Sol comparison only','$'+(t.equivalent/1e9).toFixed(4)+' at Standard API rates for the priced Codex tokens. No API charge for these tokens.'):'')+
   (t.inputs?line('Priced Codex usage',fmt(t.inputs)+' input including '+fmt(t.cached)+' cached · '+fmt(t.outputs)+' output'):'')+
   Object.entries(c.stages).map(([k,v])=>line(byStage[k]||human(k),costParts(v)+(v.calls?' · '+fmt(v.calls)+' calls':''))).join('')+
   (ready&&c.documents.length&&!amount.unknown?line((c.stages.ocr?'Classification and OCR':'Classification')+' per eligible result ('+ready+')',costParts({creditUnits:amount.creditUnits/ready,equivalent:amount.equivalent/ready,usd:amount.usd/ready})+' including work on skipped, unfinished and held files'):'')+
   (c.documents.length?'<h3>'+(c.stages.ocr?'Classification and OCR':'Classification')+' by document</h3>'+c.documents.map(x=>line('#'+x.item+' · '+human(x.state==='active'&&j.status==='paused'?'paused':x.state)+' · '+fmt(x.calls||0)+' calls',costParts(x,x.reserved))).join(''):'')+
   '<small>Rate card '+esc(c.tariff)+'</small></section>'
 }).join('')
 openDialog('Collection costs','<h2>Cost so far</h2><p>Estimates from recorded usage. Codex allowance, API dollars and search credits are separate. Reservations are excluded from spending. Unpriced work and separate optional opinions are excluded. The estimate assumes Standard rates. Your provider records actual billing.</p>'+costSummary(jobs,()=>'')+html)
}
function fieldProgress(jobs){
 const rows=jobs.map(j=>j.fieldCounts).filter(Boolean)
 if(!rows.length)return ''
 const labels={discovered:'Discovered',downloaded:'Downloaded',processed:'Processed',waiting:'Awaiting classification',working:'Classifying',recovering:'Recovering',skipped:'Skipped',uncertain:'Unconfirmed submissions',interrupted:'Interrupted',verified:'Verified',context:'Context only',unchanged:'Already archived · unchanged',held:'Held',failed:'Failed',approval:'Awaiting approval',storage:'Awaiting storage',stored:'Stored'}
 const counts=Object.entries(labels).flatMap(([k,label])=>{
  const count=rows.reduce((n,r)=>n+(r[k]||0),0)
  if(k==='uncertain'&&count){
   const ids=rows.flatMap(r=>r.unconfirmedItems||[]).slice(0,8).map(i=>'#'+esc(i))
   const reserved=rows.reduce((n,r)=>n+(r.unconfirmedReserved||0),0)
   return [label+' '+fmt(count)+(ids.length?' ('+ids.join(', ')+(count>ids.length?', …':'')+')':'')+
    (reserved?' · API budget reserved for '+fmt(reserved):'')+' · no automatic retry']
  }
  return count?[label+' '+fmt(count)]:[]
 })
 return (counts.length?'<small class="fieldCounts">'+counts.join(' · ')+'</small>':'')+
  jobs.filter(j=>j.reviewRemaining!=null).map(j=>'<small>#'+j.id+' · '+(j.reviewRemaining?fmt(j.reviewRemaining)+' classifications left before automatic pause':'Classification limit reached')+'</small>').join('')
}
const usesAPI=s=>s.provider==='responses'||paidClass(s)||!!s.paidOcr
const fallbackNote='Each new document tries the API first. Signed-in Codex can take over when funding runs out or a stop time is reached. A missing or rejected key pauses work. Unconfirmed requests are never repeated automatically.'
const paidExtras=s=>s.provider==='responses'||!!s.paidOcr
const classificationSpend='API classification can use purchased credit after your grant runs out. The Desk records usage and follows the configured API stop times.'
const cutoffInput=value=>value?.length===10?value+'T00:00':value||''
const cutoffText=value=>cutoffInput(value).replace('T',' ')+' Israel time'
const backgroundNote='Discounted API review targets eight hours per request. OpenAI temporarily stores responses. Keep the Desk running to retrieve them.'
const codexNote='Signed-in Codex uses your account allowance. Public originals and extracted text go to OpenAI. A separate agent checks the classification. No API key fallback.'
const agentAccountNote='Both classification readers and the adjudicator use your signed-in Codex allowance and eligible credits for this research run. Classification never switches to the paid API. API limits do not cap Codex usage.'
function classifierOptions(rates,current){
 const names={codex:'Codex · account default'}
 for(const m of modelChoices)names['codex:'+m.name]='Codex · '+m.name
 if(codexClass(current)&&!names[current])names[current]='Codex · '+current.slice(6)
 for(const k of Object.keys(rates))names[k]='API · '+apiNames[k]+(k.endsWith('-nano')?' (deprecated)':'')
 return options(names,current)
}
let loadingModels
function agentPicker(button,picker,rates){
 async function load(manual){
  button.disabled=true
  button.textContent='Loading Codex models…'
  try{
   loadingModels??=postRun({action:'models'}).finally(()=>{loadingModels=null})
   const {models}=await loadingModels
   if(!models?.length)throw new Error('No Codex models returned.')
   modelChoices=models
   if(!picker.isConnected)return
   const value=picker.value
   picker.innerHTML=classifierOptions(rates,value)
   const effort=$('#'+picker.id.replace('Model','Effort'))
   const previous=effort.value
   classReasoning(picker,effort)
   if(previous!==effort.value)effort.dispatchEvent(new Event('change',{bubbles:true}))
   button.textContent='Refresh Codex models'
   if(manual)picker.focus()
  }catch(e){button.textContent=e.message+' Retry'}
  finally{button.disabled=false}
 }
 button.onclick=()=>load(true)
 if(!modelChoices.length)load(false)
 else button.textContent='Refresh Codex models'
}
function classReasoning(picker,reasoning){
 const chosen=modelChoices.find(m=>'codex:'+m.name===picker.value)
 for(const option of reasoning.options)option.disabled=codexClass(picker.value)&&(chosen?!chosen.efforts.includes(option.value):option.value==='none')
 if(reasoning.selectedOptions[0]?.disabled)reasoning.value=Array.from(reasoning.options).find(x=>!x.disabled)?.value||''
}
const currentYear=new Date().getFullYear()
let classificationRates,runsData, modelChoices=[], previewInput='', previewKey='', runTimer, runRequest=0, draft
const postRun=body=>api('runs',{},['start','resume','verify'].includes(body.action)?
 {...body,autoReview:true,diagnoseSections:!body.diagnoseJob&&body.action!=='verify'}:body)
function diagnosisTerms(spec){
 if(spec.agentReview)return (catalogueAvailable(spec)?'New PDFs use text or local OCR first. Readers can request a page image for unclear evidence. ':'')+supervisedHelp
 if(spec.fieldReview)return 'Each original gets an independent reading. Disagreements and text checks share the batch limit. Only verified passages enter search after approval.'
 const effort=spec.classEffort==='xhigh'?'xhigh':'high'
 return 'If an archived PDF section cannot be resolved, GPT-5.4 ('+effort+') checks the original first. Only a clear reading or extraction error allows one stronger retry. Up to 5 extra requests per disputed section, $0.60 reserved per request within your batch limit.'
}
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
 <div class="row"><h2><span class="stepNum">1</span>Municipalities</h2><span class="pill" id="selectedCount"></span></div>
 <div class="pickTools"><input type="search" id="runCity" aria-label="Find municipalities" placeholder="Name or code" dir="auto">
 <select id="cityFilter" aria-label="Municipality group">${options({'':'All municipalities',selected:'Selected only',missing:'No ready register',...Object.fromEntries(Object.entries(kinds).map(([k,v])=>[k,'Gap · '+v]))},'')}</select></div>
 <div class="row pickActions"><button type="button" class="link" id="addCities"></button><button type="button" class="link" id="clearCities">Clear selection</button></div>
 <div id="cityList" role="group" aria-label="Municipalities"></div>
 <details id="savedTools"><summary>Save or reuse settings</summary><div class="configBar"><select id="savedConfigs" aria-label="Saved configurations"></select>
 <button type="button" id="saveConfig" class="link">Save settings</button><button type="button" id="removeConfig" class="link">Delete</button></div></details>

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
 $('#customIndex').hidden=['historical','outside'].includes($('#preset').value)||n!==1||$('#eachHome').checked
 $('#previewRun').textContent=($('#preset').value==='outside'?'Preview web search':'Preview collection')+(n?' ('+n+')':'')
 $('#previewRun').disabled=!n
 $('#previewHelp').textContent=n?'Free preview. Nothing starts until you confirm.':'Choose at least one municipality.'
}
function configOptions(current=''){
 const entries=savedConfigs()
 $('#savedConfigs').innerHTML='<option value="">Saved settings</option>'+entries.map(item=>`<option value="${esc(item.name)}">${esc(item.name)} (${item.cities.length})</option>`).join('')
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
  if(c.spec.history){
   configOptions(c.name)
   return restoreFollowup(c)
  }
  selectedCities=new Set(c.cities)
  useSettings(c.spec,c.homepages)
  configOptions(c.name)
 }
 paintCities()
}
const draftKey='desk-tab-scope',refKey='desk-tab-key',balanceKey='desk-tab-balance'
function rememberScope(preview=false){
 if(followup)return
 const f=$('#runForm')
 if(!f||!f.isConnected)return
 // Save only explicitly enumerated collection settings. Passwords are outside runSpec.
 if(!selectedCities.size||f.querySelector(':invalid')){sessionStorage.removeItem(draftKey);return}
 try{
  sessionStorage.setItem(draftKey,JSON.stringify({...runSpec(),classifierVersion:2,preview,preset:$('#preset').value}))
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
 const saved=JSON.parse(creditStore().getItem(balanceKey)||'{}')
 const credit=runsData?.credit
 if(credit?.revision)return {...saved,balance:creditValue(credit),estimated:true}
 // Old browser balances deducted whole batch limits and cannot seed a fresh estimate.
 if(credit&&saved.estimated)return {}
 return saved
}
function sameBalance(input,saved){
 // Browsers can format the same amount as 145 or 145.00.
 return input.value!==''&&input.validity.valid&&input.valueAsNumber===Number(saved)
}
function deductCredit(cents,initial,ref){
 if(runsData?.credit?.revision)return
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
 const credit=runsData?.credit
 if(credit)balance.dataset.revision=credit.revision
 if(credit?.revision){
  balance.value=creditValue(credit)
  balance.readOnly=true
  $('#editPreviewCredit').onclick=editCredit
 }else if(saved.until===cutoff)balance.value=saved.balance||''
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
  const restore=$('#restoreStart')
  if(restore){
   restore.closest('label').hidden=!ref?.startsWith('mac-')
   restore.checked=!!ref?.startsWith('mac-')
  }
  $('#keyTools summary').textContent=ref?'Manage saved key':'Save key for future collections'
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
let followup=null
function startCaption(){
 return followup?'Start processing':$('#preset').value==='outside'?'Start web search ('+readyCities.length+')':($('#runForm').elements.workflow.value==='calendar'?'Schedule collection (':'Start collection (')+readyCities.length+')'
}
function economyText(model){
 return 'Reserve one section at a time. '+(model==='gpt-5.4'?
  'For missing topics only, Mini reads saved text and checks the original pages independently. GPT-5.4 resolves disagreements.':
  'For missing topics only, use saved text and an independent original-page check with '+model+'.')
}
function planText(p){
 return '#'+p.item+' · Topics only · '+fmt(p.pages)+' pages · $'+(p.reserve/100).toFixed(2)+' next section reservation'
}
// The route for the next request may change. The operator's preference never does.
async function previewFunding(selection){
 const result=await postRun({action:'preview',...selection})
 const s=selection.spec
 if(s.codexFallback&&result.fundingReason){
  result.fundingNote=result.fundingReason+'. Starting with signed-in Codex. API first stays selected with a $'+
   (s.budgetCents/100).toFixed(2)+' batch limit.'+(s.provider==='responses'?' Search will use Codex Sol Low.':'')+
   (s.paidOcr?' Scans will use local OCR while the API is unavailable.':'')
 }
 return result
}
function launchPanel(r,s){
 const api=usesAPI(s.spec)&&!r.fundingReason,count=readyCities.length
 const write=s.spec.classModel||s.spec.lanes.includes('store'),auto=archivePolicy(s.spec)
 const canRecheck=count&&runsData.nonBidderReview&&r.archiveScope==='new'&&s.spec.agentReview&&s.spec.catalogueModel==='gpt-6.2-sol'
 return ` <div class="panel runBlock launchCard">
 <h2>${!count?'No municipalities ready':api?'Confirm API use':'Ready to start?'}</h2>
 ${r.fundingNote?'<p class="destination" id="fundingNotice">'+esc(r.fundingNote)+'</p>':''}
 <p class="destination"><b>${s.spec.explore?'Save links in the Desk.':auto?'Automatic archive approval':!write?'No database writes.':s.spec.reviewBeforeMerge?'Review before merge is on.':'Automatic import is on.'}</b> ${auto||(s.spec.explore?'The document archive stays unchanged.':!write?'Files stay in the collection desk.':s.spec.reviewBeforeMerge?'Passing files wait for approval in Review.':'Passing files go straight to the main database.')}</p>
 ${auto?'<p>Eligible records enter the archive without individual approval. The readers can agree on an incorrect type, title, issuer or date. Check exceptions in Review.</p><label class="choice"><input type="checkbox" id="archiveConsent"> I authorize these automatic imports for this run, including after a pause. Existing proposals stay unchanged.</label>':''}
 ${canRecheck?'<label class="choice"><input type="checkbox" id="nonBidderConsent" autocomplete="off" aria-describedby="nonBidderNote"> Our organization is not bidding on any tender in this collection. Allow storage of new PDFs if the restriction applies only to bidders.</label><small id="nonBidderNote">Leave unchecked if unsure. Extra review can use more API credit or signed-in Codex allowance. Both readers must verify that only bidders are restricted. All other checks apply. This grants no publication rights.</small>':''}
 ${s.spec.scanOcr&&!r.fundingReason?'<p>'+scanSummary(s.spec)+'</p>':''}
 ${codexClass(s.spec.classModel)?'<p><b>'+esc(s.spec.agentReview?'Source Agent '+agentVersion(runsData)+' · Codex · '+classificationName(s.spec):(s.spec.classModel==='codex'?'Codex · account default':s.spec.classModel)+' · '+s.spec.classEffort)+'</b><br>'+(s.spec.agentReview?agentAccountNote+' Public originals and extracted text go to OpenAI.':codexNote)+'</p>':''}
 ${r.fundingReason?'<p>Classification · '+esc(classificationName(s.spec))+'</p><p>Use <b>Funding</b> on the Work card to connect API access later. No OpenAI API requests until you connect.</p>':api&&count?`<section class="creditCheck">
 <h3>${paidClass(s.spec)?'API classification':'API funding'}</h3>
 <small>${r.reserve?'Minimum to start $'+(r.reserve/100).toFixed(2)+' · ':''}${s.spec.grantUntil?'Stop at '+esc(cutoffText(s.spec.grantUntil)):'No batch date cutoff'}</small>
 ${r.reserve>s.spec.budgetCents?'<strong>Over budget. Reduce the selection or raise the limit.</strong>':''}
 ${paidClass(s.spec)?`<p><b>${s.spec.agentReview?'Supervised classification':'Automatic classification'} · ${esc(classificationName(s.spec))}</b></p>
 <small>Public originals and extracted content go to OpenAI. ${s.spec.codexFallback?fallbackNote:s.spec.fieldReview?'Each request is recorded separately. Completed checks are saved.':'An incomplete check gets one automatic review.'}</small>
 <small>${esc(diagnosisTerms(s.spec))}</small>
 ${s.spec.economy?'<small>Economy · '+esc(economyText(s.spec.classModel))+'</small>':''}`:s.spec.paidOcr?'<p>The API limit covers scan checks'+(s.spec.provider==='responses'?' and search assistance':' only')+'.</p>':'<p>Up to '+r.turns+' search calls.</p>'}
 <small>${paidClass(s.spec)?classificationSpend:'Purchased credits may be used if the grant runs out.'}</small>
 ${paidExtras(s.spec)?'<small>Search and paid OCR limit $'+(s.spec.budgetCents/100).toFixed(2)+'</small>':''}
 ${s.spec.backgroundReview?'<small>'+backgroundNote+'</small>':''}
 <details><summary>How the estimate works</summary>
 ${paidClass(s.spec)&&!s.spec.fieldReview?`<p>${s.spec.lanes.includes('file')?'New downloads and incomplete archived PDFs.':'Eligible local documents.'} Up to four regular calls per section, plus one replacement per failed check. Long files can require several sections.</p>`:''}
 <p>The Desk uses the balance to estimate remaining credit. Paid searches and scan checks also use their batch limit.</p></details>
 <p><a target="_blank" rel="noopener noreferrer" href="https://platform.openai.com/settings/organization/billing/credit-grants">Check remaining grant</a> · <a target="_blank" rel="noopener noreferrer" href="https://platform.openai.com/api-keys">Project API keys</a></p>
 <label>${runsData?.credit?.revision?'Estimated API credit before reservations':'Current API credit from OpenAI Billing'} (USD)<input type="number" id="grantBalance" min="${(r.reserve/100).toFixed(2)}" step="0.01" placeholder="Enter your current balance"></label>
 ${runsData?.credit?.revision?'<button class="link" type="button" id="editPreviewCredit">Update balance</button>':runsData?.credit?'<small>Starting saves this balance for the Desk. The date applies to this batch only.</small>':''}
 <label>Linked organization’s project key<input type="password" id="grantKey" autocomplete="off" placeholder="sk-…" spellcheck="false"></label>
 <details id="keyTools"><summary>Save key for future collections</summary>
 <button type="button" class="secondary" id="saveMacKey">Save in Mac Keychain</button>
 <button type="button" class="secondary" id="rememberKey">Keep for this tab only</button>
 <small id="keyStatus" role="status">Optional. Keep this key in server memory for 12 hours or until the desk restarts.</small></details>
 ${s.spec.codexFallback?'<label class="choice" hidden><input id="restoreStart" type="checkbox"> Reconnect this saved Mac Keychain key after Desk restarts. Paused jobs stay paused.</label>':''}
 <label class="choice"><input type="checkbox" id="grantVerified">I checked the linked organization, balance and expiry.</label><small id="creditHint" role="alert"></small></section>`:
 '<p>'+(api&&!count?'Edit your selection and preview again.':r.turns?'Up to '+r.turns+' Codex turns · Uses Codex allowance':s.spec.webProvider?'':codexClass(s.spec.classModel)?'Search and extraction stay local.':'Local collection only')+'</p>'}
 ${s.spec.webProvider?'<p class="destination">'+esc(webNotice(s.spec,count))+'<small id="previewWebBalance"></small></p>':''}

 ${followup?'':'<button type="button" class="secondary" id="backToSettings">← Back to settings</button>'}
 <button class="primary" id="startRun"  data-control="start" disabled>${esc(startCaption())}</button>
 <small id="startHint"></small></div>`
}
function editCollection(){
 if(followup||!$('#editSettings')||$('#editSettings').disabled)return
 formState()
 $('#moreSettings').open=true
 window.scrollTo(0,0)
 $('#runCity').focus({preventScroll:true})
}
window.addEventListener('popstate',e=>{
 if(e.state?.collectionSetup&&$('#setupDesk')&&!$('#setupDesk').hidden)editCollection()
})
function exclusionDetails(row){
 const x=row.exclusions
 if(!x)return ''
 const reasons={...linkReasons,claimed:'Already assigned or previously reviewed',archived:'Identical file already archived',
  archiveScope:'No eligible archive update',scheduled:'Waiting for the next check',known:'Already known'}
 const groups=[['links','File links'],['indexes','Publisher indexes'],['saved','Saved files']]
 const lines=groups.filter(([key])=>x[key]).map(([key,label])=>{
  const counts=Object.entries(x[key]).sort((a,b)=>b[1]-a[1]).map(([k,n])=>fmt(n)+' '+(reasons[k]||k).toLowerCase())
  return '<div><b>'+label+'</b> · '+esc(counts.join(' · '))+'</div>'
 })
 const next=x.nextCheck?'Next eligible check · '+new Date(x.nextCheck*1000).toLocaleString('en-GB',{
  day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',timeZoneName:'short'
 }):'No upcoming source check matches these settings.'
 const hint=x.saved?.year?'Widen the year range to include more saved files.':
  x.nextCheck?'Preview again then to check for updates.':'Check the filters or review saved documents and issues.'
 return '<div class="estimate"><b>'+esc(next)+'</b>'+lines.join('')+'<small>'+hint+'</small></div>'
}
function repeatPolicy(s){
 if(s.workflow==='calendar')return {start:s.startAt,minutes:s.minutes,total:s.passes,end:s.passes===1?'Once only':'Stops after '+s.passes+' passes'}
 const recurring=['scheduled','persistent','continuous'].includes(s.workflow)
 const fixed=(!s.workflow||s.workflow==='advanced')&&s.passes>1
 if(!recurring&&!fixed)return null
 return {minutes:fixed?s.minutes:s.interval,total:fixed?s.passes:null,
  end:fixed?'Stops after '+s.passes+' passes':s.workflow==='persistent'?'Until success or stopped':'Until stopped'}
}
const scheduleDate=seconds=>new Date(seconds*1000).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'long'})
const scheduledTime=(rule,n)=>rule.start+(n-1)*rule.minutes*60
function localInput(epoch){
 const d=new Date(epoch*1000)
 return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)
}
function repeatSummary(s){
 const rule=repeatPolicy(s)
 if(rule?.start)return 'First run · '+scheduleDate(rule.start)+(rule.total>1?' · '+rule.total+' runs every '+fmt(rule.minutes)+' minutes · Last run '+scheduleDate(scheduledTime(rule,rule.total)):' · Once only')
 if(!rule)return 'One run only. No automatic repeat.'
 return 'First pass on start. Each municipality repeats '+fmt(rule.minutes)+' minutes after its previous pass ends. '+rule.end+'.'
}
function passList(rule,pass){
 if(rule.start){
  const times=[]
  for(let n=Math.max(1,pass);n<=rule.total;n++)times.push('<li>Run '+n+' · '+esc(scheduleDate(scheduledTime(rule,n)))+'</li>')
  return times.length?'<details '+(times.length<=4?'open':'')+'><summary>Planned starts per municipality ('+times.length+')</summary><ul>'+times.join('')+'</ul></details>':''
 }
 if(!rule.total||pass>=rule.total)return ''
 const entries=[]
 for(let n=pass+1;n<=rule.total;n++)entries.push('<li>Pass '+n+' · '+fmt(rule.minutes)+' min after pass '+(n-1)+' ends</li>')
 return '<details><summary>All '+entries.length+' follow-up passes per municipality</summary><ul>'+entries.join('')+'</ul></details>'
}
function schedulePanel(d,controls=false){
 const rows=[]
 for(const j of d.runs){
  const rule=repeatPolicy(j.spec)
  if(!rule||!['queued','running','waiting','paused','pausing'].includes(j.status))continue
  const paused=d.paused||['paused','pausing'].includes(j.status)
  const waiting=j.status==='waiting'
  const last=rule.total&&j.pass>=rule.total
  const planned=rule.start&&(waiting||j.status==='queued'&&j.due===scheduledTime(rule,j.pass))
  const next=paused?'Paused · no automatic start':planned?'Next eligible start · '+scheduleDate(j.due):waiting?'Next eligible start · '+new Date(j.due*1000).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'long'}):
   last?'Final pass · no more repeats':'Next check follows completion of the current pass'
  const s=j.spec
  const usage=[d.budgets?.[j.batch]?.unlimitedClassification?'API classification · Search and paid OCR limit $'+(s.budgetCents/100).toFixed(2):s.budgetCents?'Shared API limit $'+(s.budgetCents/100).toFixed(2):'',
   s.codexFallback?'API first, then signed-in Codex':codexClass(s.classModel)||s.model&&s.provider!=='responses'?'Uses signed-in Codex allowance':'',
   s.paidOcr?'Paid OCR':'',s.webProvider?'External search':'',archivePolicy(s)].filter(Boolean)
  rows.push('<div class="estimate"><b>'+esc(j.city)+' · #'+j.id+'</b> · '+esc(j.status)+' · Pass '+j.pass+
   '<div>'+esc(next)+'</div><small>'+esc(rule.end)+(rule.total===1?'':' · '+fmt(rule.minutes)+' min between passes')+
   (s.lanes.includes('file')?' · '+esc(sourceChecks[s.mode]||s.mode):'')+'</small>'+
   (usage.length?'<small>'+esc(usage.join(' · '))+'</small>':'')+
   passList(rule,rule.start?((planned&&!waiting)||(paused&&j.due>=0)?j.pass:j.pass+1):j.pass)+
   (controls?'<div class="flex">'+(!paused?'<button class="secondary" data-control="pause" data-job="'+j.id+'">Pause</button>':'')+
    '<button class="link" data-control="stop" data-job="'+j.id+'">Cancel schedule</button></div>':'')+'</div>')
 }
 return '<b>Automatic collections · All municipalities</b><div>'+(rows.length?rows.join(''):'No automatic collections scheduled.')+'</div>'+
  (rows.length&&!controls?'<button class="link" data-view="runs">Manage schedules</button>':'')+
  '<small>Source check dates only tell you when a page can be checked again. They never start a collection.</small>'
}
function triggerPreview(s){
 const rule=repeatPolicy(s)
 const cutoff=rule?.start&&s.grantUntil?'<small>API cutoff · '+esc(cutoffText(s.grantUntil))+'. '+(s.codexFallback?'Classification switches to signed-in Codex after the cutoff.':'API work may pause at the cutoff.')+'</small>':''
 return '<div class="estimate"><b>Collection trigger</b><div>'+esc(repeatSummary(s))+'</div>'+cutoff+
  (rule?passList(rule,1)+'<small>Keep the Desk running. A restart pauses jobs that need an API key. Scheduled work can spend within your permissions without asking again. Pause or stop the run in Work.</small>':'')+'</div>'
}
let overviewTrigger=null
function overviewControls(){
 return `<section class="panel runBlock" id="overviewTrigger">
 <div id="overviewSchedule">Checking automatic collections…</div>
 <details><summary>Schedule a collection</summary>
 <form><div class="runGrid">
 <label>Source checks<select name="mode">${options(sourceChecks,'new')}</select></label>
 <label>First start · local time<input name="first" type="datetime-local" required></label>
 ${numberField('Total runs','passes',1,1,90)}${numberField('Minutes between starts','minutes',1440,5,43200)}</div>
 <p></p><button type="submit" class="secondary">Continue to collection settings</button>
 <small>Nothing starts until you preview and confirm.</small></form></details></section>`
}
async function refreshOverviewSchedule(){
 const box=$('#overviewSchedule')
 if(!box)return
 try{
  const d=await api('runs')
  box.innerHTML=schedulePanel(d)
 }catch{box.textContent='Cannot verify automatic collections. Refresh to check the Desk connection.'}
}
function setupOverviewTrigger(){
 const f=$('#overviewTrigger form')
 const settings=()=>({mode:f.elements.mode.value,workflow:'calendar',startAt:new Date(f.elements.first.value).getTime()/1000,
  passes:f.elements.passes.valueAsNumber,minutes:f.elements.minutes.valueAsNumber})
 f.oninput=()=>{
  f.elements.first.min=localInput(Date.now()/1000+60)
  f.elements.minutes.disabled=f.elements.passes.valueAsNumber===1
  f.querySelector('p').textContent=f.checkValidity()?repeatSummary(settings()):'Choose a future start time.'
 }
 f.oninput()
 f.onsubmit=e=>{
  e.preventDefault()
  overviewTrigger=settings()
  go('runs','trigger')
 }
 refreshOverviewSchedule()
}

function previewResult(r,s){
 readyCities=r.rows.filter(t=>!t.skip).map(t=>t.city)
 const api=usesAPI(s.spec), count=readyCities.length
 overBudget=api&&r.reserve>s.spec.budgetCents
 const list=r.rows.map(t=>`<div class="estimate row"><b>${esc(t.city)}${s.spec.gap&&t.years.length?' · '+t.years.join(', '):''}</b>
 <small>${esc(t.skip||(s.spec.outsideWeb?(t.search?.previous?'Skip recent query':'One outside search'):s.spec.explore?(t.counts.register?'Check starting page':'Use saved navigation'):Object.entries(t.counts).map(([k,v])=>fmt(v)+' '+({file:'files',register:'indexes',process:'to process',classify:'saved to classify',store:'to import'})[k]).join(' · ')))}</small></div>${exclusionDetails(t)}`).join('')
 const types=s.spec.gap?[kinds[s.spec.gap]]:[...s.spec.families.map(k=>families[k]),...s.spec.types]
 $('#runPreview').innerHTML=`<div class="panel runBlock">
 <div class="row"><h2>Check your collection</h2><button type="button" class="secondary" id="editSettings">← Back to settings</button></div>
 ${triggerPreview(s.spec)}
 <div class="previewHeading"><h2>${count} of ${r.rows.length} ready${s.spec.workflow==='calendar'?' to schedule':''}</h2>${pill('Free preview')}</div>
 ${s.spec.workflow==='calendar'?'<p>Counts reflect current records. Eligibility is checked again at each start. A schedule reserves the selected municipalities until it finishes or you pause or cancel it.</p>':''}
 <p class="citySummary">${esc(readyCities.slice(0,5).join(', '))}${count>5?' + '+fmt(count-5)+' more':''}</p>
 <p>${s.spec.start}–${s.spec.end} · <b>${esc(modeLabel(s.spec))}</b></p>
 <p dir="auto">${esc(types.join(' · ')||'All document types')} · ${esc(s.spec.topics.join(', ')||'All topics')}</p>
 <p>${esc(workKind(s.spec).steps)}</p>
 ${s.spec.agentReview&&['eligible','verified'].includes(s.spec.archiveMode)?'<label class="choice"><input id="checkFuturePending" type="checkbox" '+(codexClass(s.spec.classModel)||s.spec.codexFallback?'checked':'')+'><span>Automatically check disputed PDFs<small>Use high reasoning on disputed PDFs and audit about 5% of automatically archived PDFs. Up to one extra signed-in Codex turn per selected PDF. Unconfirmed proposals stay in Review. Audit flags appear in Issues without changing the archive.</small></span></label>':''}
 ${s.spec.outsideWeb?'<p class="destination">Up to 10 results per municipality. Remove known URLs, repeats and municipal websites locally. Signed-in Codex screens the remaining titles, paths and snippets together in one turn per municipality. Only shortlisted HTTPS PDFs are downloaded and sent for full classification. External hosting does not establish municipal relevance. Non-government publishers require verification before archiving.</p>':''}
 ${r.discoveryRounds?'<p class="destination">Up to '+fmt(r.turns)+' signed-in Codex turns across '+cityCount(count)+', including up to '+r.discoveryRounds+' discovery rounds each. Follows official pages and downloads eligible files. New links can increase review usage. Coverage gaps appear in Results.</p>':''}
 ${s.spec.explore?'<p class="destination">Up to '+fmt(r.turns)+' planning calls across '+fmt(count)+' municipalities. Checks the starting page and up to 12 selected indexes per call. Saves links only. A separate collection is needed to download and classify documents.</p>':''}
 ${r.archiveScope==='enrich'?'<p class="destination"><b>'+fmt(r.archiveUpdates)+' archive records to check</b><br>This budget covers missing fields on existing records only. Existing values and permissions stay unchanged.</p>':r.archiveScope==='new'&&!s.spec.outsideWeb?'<p class="destination"><b>New originals only</b> · '+fmt((r.counts.process||0)+(r.counts.classify||0))+' saved files to process · '+fmt(r.counts.file||0)+' download candidates<br>Archive updates have a separate budget under Complete historical records.</p>':s.spec.finishSaved||s.spec.history&&r.archiveUpdates?'<p class="destination"><b>'+fmt((r.counts.process||0)+(r.counts.classify||0)-(r.archiveUpdates||0))+' saved files to process · '+fmt(r.archiveUpdates||0)+' archive records to check</b>'+(s.spec.finishSaved?' · '+fmt(r.counts.file)+' download candidates':'')+'<br>The selected classifier checks missing fields and text. Existing values stay unchanged. These checks count toward your limits.</p>':''}
 ${s.spec.lanes.includes('file')&&s.spec.mode!=='new'?'<p class="flagged">'+updateWarning+'</p>':''}
 ${s.spec.classModel&&s.spec.lanes.includes('file')?'<small>'+(s.spec.undated?'Undated links included.':'Links without a year are excluded.')+(s.spec.requireYear?' Only documents with a verified year in range can enter the archive.':s.spec.agentReview&&s.spec.undated?' Documents without a verified year may enter the archive as context.':' Confirmed dates outside this range stay out of the database.')+'</small>':''}
 ${s.spec.finishSaved?'<button type="button" class="link" id="toggleUndated">'+(s.spec.undated?'Exclude undated links':'Include undated links')+' and preview again</button>':''}
 <p>Search assistance · ${esc(s.spec.model||'Local')}${s.spec.investigator?' · Investigation · '+esc(s.spec.investigator):''}</p>
 ${s.spec.publisherNetwork?'<p><b>Other publishing bodies</b> · '+publisherTerms+'</p>':''}
 ${s.spec.webProvider?'<details '+(count<=3?'open':'')+'><summary>Planned web searches</summary>'+
  r.rows.filter(t=>!t.skip&&t.search).map(t=>'<p><b>'+esc(t.city)+'</b> · '+(t.search.previous?'Skip repeat from run #'+t.search.previous.run:'One paid search')+
  '<small dir="auto">'+esc(t.search.query)+'</small></p>').join('')+'</details>':''}
 <details ${s.spec.outsideWeb?'hidden':''}><summary>Current counts by step</summary><div class="estimateList">
 ${Object.keys(stages).filter(k=>Object.hasOwn(r.counts,k)).map(k=>'<div class="row estimate"><span>'+stages[k]+'</span><b>'+fmt(r.counts[k])+'</b></div>').join('')}
 </div></details>
 ${r.rows.some(t=>t.unreadable)?'<p>Some originals need inspection before their reservation can be calculated.</p>':''}
 <details ${count!==r.rows.length?'open':''}><summary>Breakdown by municipality</summary><div class="previewRows">${list}</div></details>
 <small>Counts can change as sources update. Only ready municipalities will start.</small>
 ${r.sample.length?'<details><summary>Example matches</summary>'+r.sample.map(t=>'<p><b>'+esc(t.city)+'</b> · <bdi>'+esc(t.title||t.url)+'</bdi></p>').join('')+'</details>':''}
 </div>
 ${launchPanel(r,s)}`
 $('#runForm').hidden=true
 $('#runPreview').hidden=false
 showPreviewBalance()
 $('#editSettings').onclick=$('#backToSettings').onclick=editCollection
 if(!history.state?.collectionPreview){
  history.replaceState({collectionSetup:true},'')
  history.pushState({collectionPreview:true},'')
 }
 if($('#toggleUndated'))$('#toggleUndated').onclick=()=>{
  const form=$('#runForm')
  form.elements.undated.checked=!s.spec.undated
  formState()
  form.requestSubmit()
 }
 if($('#grantKey'))attachCredit(previewKey,r.reserve)
 rememberScope(true)
 updateRunStatus(runsData)
 if(!$('#setupDesk').hidden)window.scrollTo(0,0)
}
const goals={build:'Build the database',municipal:'Discover and collect',outside:'Search outside municipal sites',maintain:'Maintain the database',historical:'Complete historical records'}
function databaseDefaults(f,goal='build',d=runsData){
 const picker=$('#preset')
 if(!picker.querySelector('option[value="build"]'))return
 picker.value=goal
 const explore=goal==='explore',outside=goal==='outside'
 const lanes=outside?['file','process','classify']:explore?stageSets.discover:goal==='historical'?['process','classify']:stageSets.all
 for(const el of f.querySelectorAll('[name=lanes]'))el.checked=lanes.includes(el.value)
 $('#stagePicker').open=false
 $('#eachHome').checked=explore
 f.elements.seed.value=''
 paintCities()
 if(outside||explore||goal==='municipal'||f.elements.workflow.value!=='calendar')f.elements.workflow.value='complete'
 f.elements.mode.value=goal==='maintain'?'due':'new'
 f.elements.finishSaved.checked=goal!=='maintain'
 for(const name of ['requireYear','undated'])f.elements[name].checked=true
 for(const name of ['fresh','onlySeed'])f.elements[name].checked=false
 $('#planner').value=$('#investigator').value=''
 $('#shareExcerpt').checked=$('#useWeb').checked=false
 if(!$('#exploreHelp').hidden&&!explore)f.elements.broad.checked=false
 if(outside){
  $('#moreSettings').open=true
  $('#webProvider').value=$('#webProvider').value||'brave'
  $('#useWeb').checked=true
  f.elements.articles.checked=f.elements.broad.checked=f.elements.finishSaved.checked=false
  $('#planner').value='codex'
  webCredits('select')
  loadModels('gpt-6.2-sol','low')
 }
 if(goal==='municipal'){
  $('#planner').value='codex'
  f.elements.broad.checked=true
  f.elements.finishSaved.checked=false
  loadModels('gpt-6.2-sol','low')
 }
 if(explore){
  $('#moreSettings').open=true
  $('#webProvider').value=''
  $('#webPanel').hidden=true
  f.elements.broad.checked=true
  const signed=d.credit?.expired||d.credit?.revision&&d.credit.available===0
  $('#planner').value=signed?'codex':'responses'
  if(signed)loadModels('gpt-6.2-sol','low')
 }
 $('#classificationWorkflow').value='agent'
 $('#classificationWorkflowProvider').value=defaultAgentProvider(d)
 if($('#classificationWorkflowCatalogue'))$('#classificationWorkflowCatalogue').checked=true
 if($('#classificationWorkflowFirstReader'))$('#classificationWorkflowFirstReader').value=defaultReader(d)
 if($('#classificationWorkflowBackground'))$('#classificationWorkflowBackground').checked=false
 $('#classificationWorkflowArchive').value=goal!=='historical'&&matchedReaders(d)?'eligible':'manual'
 if($('#classificationWorkflowScanCoverage')){
  $('#classificationWorkflowOcr').checked=true
  $('#classificationWorkflowPaidOcr').checked=false
  $('#classificationWorkflowScanCoverage').value='targeted'
 }
}
function runForm(d){
 const classModel=localStorage.getItem('desk.review.providerModel')||'codex'
 const classEffort=localStorage.getItem('desk.review.effort')||'high'
 const presets=d.supervisedAgent&&supportedAgent(d)&&data.collectionFilters&&data.finalResults?
  {...goals,...(d.explorationRounds?{explore:'Explore official sources · links only'}:{})}:{}
 if(!d.outsideWeb)delete presets.outside
 const gaps=kinds
 return `<form id="runForm" class="runLayout">
 <div class="panel scopeCard">
  ${citySelector()}
 </div>
 <div class="panel taskCard">
  <div class="runBlock" id="scopeFilters">
   <h2><span class="stepNum">2</span>Documents</h2>
   <div class="scopeInputs"><div class="runGrid">${numberField('From year','start',2023,2020,currentYear+1)}${numberField('Through','end',currentYear,2020,currentYear+1)}</div>
   <label>Topics <span class="optional">Optional</span><input dir="auto" name="topics" placeholder="Comma-separated phrases" maxlength="800"></label></div>
   <label class="choice" id="yearRule" hidden><input type="checkbox" name="requireYear" checked><span>Require a verified year in this range<small>A verified document dateline can establish the year for context only. Decisions still require a governing date.</small></span></label>
   <label class="choice" id="finishSavedOption"><input type="checkbox" name="finishSaved" checked> <span id="finishSavedLabel">Finish matching saved files and incomplete archive records<small>Fill archive gaps without replacing existing data.</small></span></label>
   <label class="choice" id="publisherOption" hidden><input type="checkbox" name="publisherNetwork"> <span>Include other publishing bodies<small>Check public registers for planning, licensing, regional bodies and other services. Web search is optional.</small></span></label>
   <details id="categoryFilters"><summary id="categorySummary">All document types</summary>
    <label>Coverage target<select name="gap">${options({'':'All eligible years',...gaps},'')}</select></label>
    <fieldset id="families"><legend>Categories</legend>
     <div class="choices">${checkbox('families',families,[])}</div></fieldset>
    <label>Other document types<input name="types" dir="auto" maxlength="800" placeholder="e.g. public hearing notice, הודעה לציבור"></label>
    <small>Types and topics match titles or URLs. Use the publisher’s language and separate phrases with commas. Leave categories and types blank for all documents.</small>
   </details>
    <label>Source checks<select name="mode">${data.finalResults?'<option value="new">New documents · skip saved URLs</option>':''}<option value="due">Check for updates when due</option><option value="untried">Untried only</option><option value="refresh">Recheck even if recently checked</option></select>
    <small>${data.finalResults?'The default skips URLs already captured locally or archived. Choose an update check to catch a replacement at the same URL.':'Restart Collection Desk to load new URL filters.'}</small></label>
   <details id="advancedScope"><summary>Sources, dates and exclusions<span id="filterCount"></span></summary>
    <label class="choice"><input type="checkbox" name="undated" checked> Include undated links and check dates during classification</label>
    <label>Exclude phrases<input name="exclude" dir="auto" placeholder="Comma-separated phrases" maxlength="800"></label>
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
  <div class="runBlock taskOptions">
   <h2><span class="stepNum">3</span>Workflow &amp; approval</h2>
   ${presets.build?'<div class="deskViews databaseGoals" role="group" aria-label="Database defaults">'+Object.entries(presets).filter(([k])=>k!=='explore').map(([key,label])=>'<button type="button" class="link" data-goal="'+key+'">'+label+'</button>').join('')+'</div>':''}
   <label>Collection task<select id="preset">${options({...presets,...agendas,custom:'Custom stages'},'all')}</select></label>
   <small id="buildHelp" hidden></small>
   <small id="exploreHelp" hidden>Starts at each municipal homepage or your chosen index. The planner can follow links on verified official pages for up to ${d.explorationRounds} rounds per municipality. It saves new sources and candidate links only. Download and classification stay off.</small>
    <div>
     <label>Collection trigger<select name="workflow">${options(modes,'complete')}</select></label>
    </div>
    <small id="modeHelp"></small>
   <div id="calendarFields" hidden>
    <label>First start · local time<input id="firstStart" type="datetime-local" required></label>
    <div class="runGrid">${numberField('Total runs','runCount',1,1,90)}${numberField('Minutes between starts','spacing',1440,5,43200)}</div>
    <div id="calendarPreview"></div>
   </div>
   <div id="quickFields" hidden>${numberField('Documents per municipality','documents',10,1,10000)}</div>
   <div id="intervalFields" hidden>${numberField('Minutes between checks','interval',60,5,43200)}</div>
   <label id="scheduleFields" hidden>Repeat<select id="schedule"><option value="1440">Daily</option><option value="10080">Weekly</option><option value="43200">Every 30 days</option></select></label>
   <small id="repeatNote" hidden>Keep the desk server running. Closing the browser is fine. A restart restores schedules at safe checkpoints. Interrupted operations and missing keys require attention.</small>
   <div id="advancedWork" hidden><div class="runGrid">${numberField('Steps per city per pass','limit',10,1,500)}${numberField('Passes','passes',1,1,90)}</div>
   <div id="repeat" hidden>${numberField('Minutes between passes','minutes',1440,5,43200)}<small>Repeats while this desk server is running. Restarting pauses advanced runs.</small></div></div>
   <details id="moreSettings"><summary>Schedule, models &amp; budget</summary>
   <div id="stageSettings">
    <details id="stagePicker"><summary>Steps · <span id="stageSummary"></span></summary>
     <div class="choices stages">${checkbox('lanes',stages,stageSets.all)}</div>
   <details id="workHelp"><summary>What does each stage do?</summary>
    <p><b>Check registers</b> visits official lists and saves new document links.</p>
    <p><b>Download documents</b> saves matching files from known or newly found links.</p>
    <p><b>Extract text &amp; tables</b> processes local files and queues them for review.</p>
    <p><b>Classify documents</b> checks the original, classification and extracted text. The full collection follows each download and fills missing types, dates, titles and topics on matching archived PDFs. Classify saved text includes incomplete archived PDFs and recovers scanned text. Existing types and dates stay unchanged. A rejected or unfinished review stays out of the archive.</p>
    <p><b>Retry pending imports</b> handles previously verified records waiting for storage.</p>
    <p>The full collection finishes the last download’s extraction and classification even if it reaches the advanced step limit. A pass is one round per municipality. With 10 steps and 2 passes, each municipality gets up to 20 operations across all stages. One file may take several operations.</p>
   </details>
    </details>
   </div>
   <div id="discoveryOptions">
   <label>Search assistance<select id="planner"><option value="">Local search only</option>
    <option value="responses">OpenAI Responses API · API credits</option><option value="codex">Codex · Codex allowance</option></select></label>

   <label>Web search credits<select id="webProvider"><option value="">Choose a provider to check</option>
    <option value="serper">Serper · Google</option><option value="brave">Brave Search</option></select></label>
   <div id="webPanel" hidden>
    <div class="row"><strong id="webBalance" role="status"></strong>
     <button type="button" class="link" id="refreshWeb">Refresh</button></div>
    <small id="webInfo"></small>
    <a id="webDashboard" target="_blank" rel="noopener noreferrer">Open provider dashboard ↗</a>
    <div id="webKeyFields" hidden>
     <label>Search API key<input type="password" id="webKey" autocomplete="off" spellcheck="false"></label>
     <button type="button" class="secondary" id="saveWebKey">Save key on this Mac</button>
    </div>
    <div id="braveFields" hidden>
     <label>Remaining Brave balance (USD)<input id="braveAmount" inputmode="decimal" placeholder="From the Credits balance tab"></label>
     <button type="button" class="secondary" id="saveBrave">Update estimate</button>
    </div>
    <label class="choice"><input id="useWeb" type="checkbox"> Use web search for candidate links</label>
    <small id="webTerms"></small>
    <div id="webQueryField" hidden>
     <label>Search terms (optional)<input id="webQuery" dir="auto" maxlength="200" placeholder="${data.finalResults?'Automatic · recent coverage gaps':'Your filters or PDF files'}"></label>
     <small>${data.finalResults?'Automatic search uses your filters and prioritizes recent gaps. Enter terms to replace the automatic query.':'Restart Collection Desk before using gap targeting and repeat protection.'}</small>
     <label>Days before repeating a paid query<input type="number" id="webCacheDays" min="0" max="365" value="7" required></label>
     ${data.finalResults?'<small>Identical queries to this provider are skipped. Saved links remain available. Enter 0 to allow repeats.</small>':''}
    </div>
   </div>
   <div id="creditFields" hidden>
    <div class="runGrid"><label>Discovery model<select id="apiModel">${options(apiNames,'gpt-5.4-mini')}</select></label>
    <label>Reasoning<select id="apiEffort"><option value="none">None</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="xhigh">Extra high</option></select></label></div>
    <small>All reasoning levels use API credits. Higher levels can take longer and use more tokens.</small>
    <label>Investigate missing sources<select id="investigator">${options({'':'Off',...apiNames},'')}</select></label>
    <small id="investigatorHelp">When work runs out with missing results or open gaps, examine saved official pages for other eligible links. No generated addresses.</small>
    <div id="excerptChoice" hidden><label class="choice"><input type="checkbox" id="shareExcerpt"> Analyze a public document excerpt</label>
    <small>Requests a follow-up even after a match. Sends up to 1,800 extracted characters from one processed document per city. Search leads only. The local terminal records this text.</small></div>
    <details><summary>Check models available to my project</summary>
    <label>Project key for model lookup (blank uses saved key)<input id="lookupKey" type="password" autocomplete="off"></label>
    <button class="link" id="lookupModels" type="button">Check API access</button>
    <small id="lookupStatus">Lists compatible models without starting a model turn. The key is cleared after lookup.</small></details>



   </div>
   <small id="plannerData" hidden>One plan per municipality uses your filters, public titles and paths. Investigation adds up to one call.</small>
   <div id="codexFields" hidden>
    <div class="runGrid"><label>Model<select id="runModel"></select></label><label>Effort<select id="runEffort"></select></label></div>
    <small id="codexStatus" role="status"></small><button type="button" class="link" id="checkCodex">Check Codex access</button>
   </div>
   </div>
   <small id="noClassification" hidden>Classification is off for this task.</small>
   <div id="classSettings">
    ${fieldChoice('classificationWorkflow',d)}
    <small id="fieldHelp" hidden></small>
    <div class="runGrid">
     <label>Classification model<select id="classModel">${classifierOptions(d.classOptions,classModel)}</select></label>
     <label>Reasoning<select id="classEffort">${options(Object.fromEntries(d.classEfforts.map(k=>[k,human(k)])),classEffort)}</select></label>
    </div>
    <button type="button" class="link" id="classAccess">Load Codex models</button>
    <small id="classAgent">${codexNote}</small>
    <label class="choice"><input type="checkbox" id="economy" checked> Economy · Reserve one section at a time</label>
    <details><summary id="classReserve"></summary><small id="classPricing"></small></details>
   </div>
   <div id="paidSettings" hidden>
   <div class="runGrid"><label>Search and paid OCR limit (USD)<input id="apiBudget" type="number" min="0.01" step="0.01" max="100000" value="10"></label>
   <label>Stop API for this batch (optional, Israel time)<input type="datetime-local" id="grantUntil"></label></div>
   <small id="apiScope">Shared by all municipalities, search and classification.</small>
   </div>
   <button type="reset" class="link" id="resetSettings">Reset settings</button>
   </details>
   <div id="mergeMode">
    <label class="choice"><input type="checkbox" id="reviewBeforeMerge" name="reviewBeforeMerge" ${localStorage.getItem('desk.merge.hold')!=='0'?'checked':''}> Review before database import</label>
    <small id="mergeExplanation"></small>
   </div>
  </div>
 </div>
 <div class="runActions panel">
   <div><strong id="configSummary"></strong><small id="previewHelp"></small></div>
   <button class="primary" type="submit" id="previewRun">Preview collection</button>
 </div>
 </form>`
}
function webNotice(spec,count){
 return (spec.webProvider==='brave'?'Brave':'Serper')+' · Up to '+fmt(count)+' web searches, billed separately from OpenAI. '+(spec.outsideWeb||spec.publisherNetwork?'One per municipality outside its official sites.':'One per municipality on its official domain.')
}
function showPreviewBalance(){
 const summary=$('#previewWebBalance')
 if(summary)summary.textContent=[$('#webBalance').textContent,$('#webInfo').textContent].filter(Boolean).join(' · ')
}
async function webCredits(action='check'){
 const panel=$('#webPanel'),provider=$('#webProvider').value
 const brave=provider==='brave',balance=$('#webBalance'),info=$('#webInfo')
 const key=$('#webKey'),amount=$('#braveAmount')
 const request=++webRequest
 if(action==='select'){
  panel.hidden=!provider
  key.value=amount.value=''
  $('#webKeyFields').hidden=true
  $('#braveFields').hidden=!brave
  $('#refreshWeb').textContent=brave?'Refresh estimate':'Refresh balance'
  $('#webDashboard').href=brave?'https://api-dashboard.search.brave.com/app':'https://serper.dev/dashboard'
 }
 if(!provider)return
 const buttons=panel.querySelectorAll('button')
 buttons.forEach(b=>b.disabled=true)
 balance.textContent='Checking balance…'
 info.textContent=''
 try{
  const body={action:'searchBalance',provider}
  if(action==='save'){
   body.action='searchKey'
   body.value=key.value.trim()
   key.value=''
  }else if(action==='amount'){
   if(!/^\d+(\.\d{1,3})?$/.test(amount.value.trim()))throw Error('Enter dollars with up to three decimal places.')
   body.milliUSD=Math.round(Number(amount.value)*1000)
  }
  const result=await postRun(body)
  if(request!==webRequest||!panel.isConnected)return
  $('#webKeyFields').hidden=result.ready
  const checked=result.checked?new Date(result.checked*1000).toLocaleString():''
  if(brave){
   if(action==='amount')amount.value=''
   balance.textContent=checked?'Estimated $'+(result.milliUSD/1000).toFixed(3)+' left':'Balance not entered'
   info.textContent=(checked?'Entered '+checked+' · '+fmt(result.calls)+' successful Desk searches at $0.005 each. ':'')+
    (result.unknown?fmt(result.unknown)+' requests have unknown cost. ':'')+
    'Update from Brave after renewals, top-ups or use outside this Desk.'
  }else{
   balance.textContent=result.ready?fmt(result.credits)+' credits left':'Connect Serper to see credits'
   info.textContent=result.ready?'Account balance checked '+checked:'Checking your balance does not run a search.'
  }
 }catch(e){
  if(request===webRequest){balance.textContent='Balance unavailable';info.textContent=e.message}
 }finally{
  if(request===webRequest&&panel.isConnected){
   buttons.forEach(b=>b.disabled=false)
   showPreviewBalance()
  }
 }
}
let webRequest=0
function runSpec(){
 const f=$('#runForm'),fields=new FormData(f),s={}
 if(!f.reportValidity()||!selectedCities.size)throw Error('Choose a municipality and check the settings.')
 for(const k of ['start','end','limit','passes','minutes'])s[k]=Number(fields.get(k))
 s.workflow=fields.get('workflow')
 s.documents=Number(fields.get('documents'))||10
 s.interval=s.workflow==='scheduled'?Number($('#schedule').value):Number(fields.get('interval'))||60
 if(s.workflow!=='advanced')Object.assign(s,{limit:10,passes:1,minutes:1440})
 if(s.workflow==='calendar'){
  const local=$('#firstStart').value,startAt=new Date(local).getTime()/1000
  if(!Number.isFinite(startAt)||localInput(startAt)!==local||startAt<=Date.now()/1000)throw Error('Choose a valid future date and time.')
  Object.assign(s,{startAt,passes:Number(fields.get('runCount')),minutes:Number(fields.get('spacing'))||1440})
 }
 for(const k of ['topics','types','exclude'])s[k]=runText(fields.get(k))
 for(const k of ['articles','undated','broad','fresh','onlySeed'])s[k]=fields.has(k)
 for(const k of ['families','lanes'])s[k]=fields.getAll(k)
 for(const k of ['seed','gap','mode'])s[k]=(fields.get(k)||'').trim()
 if($('#useWeb').checked&&!$('#useWeb').disabled){
  s.webProvider=$('#webProvider').value
  s.webQuery=$('#webQuery').value.trim()
  if(data.finalResults)s.webCacheDays=$('#webCacheDays').valueAsNumber
 }
 if(s.lanes.includes('classify')||s.lanes.includes('store'))s.reviewBeforeMerge=$('#reviewBeforeMerge').checked
 if(s.lanes.includes('classify')){
  s.finishSaved=(fields.has('finishSaved')||separateArchive()&&$('#preset').value==='historical')&&(s.lanes.includes('file')||$('#preset').value==='historical'&&$('#classificationWorkflow').value==='agent')&&!s.onlySeed&&!s.fresh&&s.mode!=='untried'
  Object.assign(s,{sectional:true,completeArchive:true,economy:$('#economy').checked,classModel:$('#classModel').value,classEffort:$('#classEffort').value,
   budgetCents:Math.round($('#apiBudget').valueAsNumber*100),grantUntil:$('#grantUntil').value})
 }
 if(s.classModel)applyFields(s,$('#classificationWorkflow'))
 if(data.collectionFilters&&s.agentReview&&(s.lanes.includes('file')||$('#preset').value==='historical'))s.requireYear=fields.has('requireYear')
 if(codexClass(s.classModel)&&!s.paidOcr)Object.assign(s,{economy:false,budgetCents:0,grantUntil:''})
 if($('#planner').value==='codex'){
  if($('#preset').value==='explore')s.provider='codex'
  s.model=$('#runModel').value;s.effort=$('#runEffort').value
  if(!s.model||!s.effort)throw Error('Check Codex access and choose a model and effort.')
 }
 if($('#planner').value==='responses'){
  if(!$('#apiModel').value||$('#apiModel').selectedOptions[0]?.disabled||$('#investigator').selectedOptions[0]?.disabled)throw Error('Choose an available API model.')
  Object.assign(s,{provider:'responses',model:$('#apiModel').value,
   budgetCents:Math.round($('#apiBudget').valueAsNumber*100),investigator:$('#investigator').value,
   excerpt:!!$('#investigator').value&&$('#shareExcerpt').checked,effort:$('#apiEffort').value,grantUntil:$('#grantUntil').value})
 }
 if($('#preset').value==='outside'){
  if(!s.webProvider||$('#planner').value!=='codex'||s.effort!=='low')throw Error('Choose a web search provider and signed-in Codex at low effort.')
  if(!s.agentReview||s.catalogueModel!=='gpt-6.2-sol')throw Error('Choose Source Agent with Sol Low for all PDFs for outside search.')
  Object.assign(s,{outsideWeb:true,provider:'codex',finishSaved:false})
 }
 if($('#preset').value==='municipal'&&($('#planner').value!=='codex'||s.workflow!=='complete'||s.onlySeed||!s.lanes.includes('register')||!s.lanes.includes('file')))
  throw Error('Discover and collect needs signed-in Codex, a complete run, index checks, downloads and permission to follow links.')
 if(!$('#publisherOption').hidden&&fields.has('publisherNetwork')){
  if(s.lanes.includes('classify')&&(!s.agentReview||s.catalogueModel!=='gpt-6.2-sol'))
   throw Error('Choose Source Agent with Sol Low for all PDFs to review other publishers.')
  s.publisherNetwork=true
 }
 if($('#preset').value==='explore'){
  if(!s.model)throw Error('Choose API or signed-in Codex in Search assistance to explore official sources.')
  if(!s.seed&&!$('#eachHome').checked)throw Error('Select municipal homepages or enter a starting index in Sources, dates and exclusions.')
  s.explore=true
 }
 if(!paidExtras(s))s.budgetCents=0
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
 if(followup)return
 const f=$('#runForm')
 $('#families').disabled=!!f.elements.gap.value
 const fields=new FormData(f),lanes=fields.getAll('lanes')
 const shortSteps={register:'Find links',file:'Download',process:'Extract',classify:'Classify',store:'Retry imports'}
 $('#stageSummary').textContent=lanes.length?lanes.map(k=>shortSteps[k]).join(' → '):'Choose stages'
 const categories=f.elements.gap.value?[kinds[f.elements.gap.value]]:fields.getAll('families').map(k=>families[k])
 $('#categorySummary').textContent=[...categories,...runText(f.elements.types.value)].join(' · ')||'All document types'
 const goal=$('#preset').value,historical=goal==='historical'
 const explore=goal==='explore',outside=goal==='outside'
 const publishers=goal==='municipal'&&runsData?.publisherNetwork&&fields.has('publisherNetwork')
 const internalOnly=goal==='municipal'&&!publishers
 $('#exploreHelp').hidden=!explore
 $('#webPanel').hidden=explore||internalOnly||!$('#webProvider').value
 $('#stageSettings').hidden=explore||outside
 $('#modeHelp').hidden=outside
 $('#useWeb').closest('label').hidden=outside
 $('#runEffort').disabled=outside
 for(const el of [f.elements.articles,f.elements.undated])el.closest('label').hidden=outside
 for(const el of f.querySelectorAll('#advancedScope > small'))el.hidden=outside
 $('#advancedScope > summary').firstChild.textContent=outside?'Exclusions':'Sources, dates and exclusions'
 $('#moreSettings > summary').textContent=outside?'Search provider and terms':'Schedule, models & budget'
 $('#planner').options[0].disabled=explore
 $('#investigator').closest('label').hidden=$('#investigatorHelp').hidden=explore
 $('#webProvider').closest('label').hidden=explore||internalOnly
 $('#plannerData').textContent=outside?'One signed-in Codex turn per municipality at most. Screens only public search titles, snippets and paths.':explore?'Each round uses public link titles, source coverage and prior page results. Stops early when no further links are found.':$('#planner').value==='codex'&&f.elements.workflow.value==='complete'&&lanes.includes('register')&&lanes.includes('file')&&!fields.has('onlySeed')?'One plan and up to four additional rounds per municipality use public navigation, archive counts and coverage gaps.':'One plan per municipality uses your filters, public titles and paths. Investigation adds up to one call.'
 $('#customIndex').hidden=historical||outside||selectedCities.size!==1||$('#eachHome').checked
 for(const button of f.querySelectorAll('[data-goal]'))button.setAttribute('aria-pressed',String(button.dataset.goal===goal))
 for(const el of [f.elements.mode,f.elements.fresh,f.elements.onlySeed,f.elements.broad,$('#eachHome'),$('#planner')])el.closest('label').hidden=historical||outside
 if(explore)for(const el of [f.elements.mode,f.elements.fresh,f.elements.onlySeed])el.closest('label').hidden=true
 f.elements.workflow.closest('label').hidden=explore||outside
 $('#finishSavedOption').hidden=outside||!lanes.includes('classify')||(!lanes.includes('file')&&!historical)||fields.has('fresh')||fields.has('onlySeed')||fields.get('mode')==='untried'
 const filters=outside?Number(!!f.elements.exclude.value):Array.from($('#advancedScope').querySelectorAll('input')).filter(el=>el.type==='checkbox'?el.checked!==el.defaultChecked:el.value).length+Number(f.elements.mode.value!=='new')
 $('#filterCount').textContent=filters?' ('+filters+')':''
 const mode=f.elements.workflow.value
 $('#modeHelp').textContent=helpModes[mode]
 for(const [id,shown] of Object.entries({calendarFields:mode==='calendar',advancedWork:mode==='advanced',quickFields:mode==='quick',
  intervalFields:['persistent','continuous'].includes(mode),scheduleFields:mode==='scheduled'})){
  $('#'+id).hidden=!shown
  for(const el of $('#'+id).querySelectorAll('input,select'))el.disabled=!shown
 }
 if(mode==='calendar'){
  const start=$('#firstStart')
  start.min=localInput(Date.now()/1000+60)
  const passes=f.elements.runCount.valueAsNumber
  f.elements.spacing.disabled=passes===1
  const startAt=new Date(start.value).getTime()/1000
  $('#calendarPreview').innerHTML=start.validity.valid&&f.elements.runCount.validity.valid&&f.elements.spacing.validity.valid?
   triggerPreview({workflow:mode,startAt,passes,minutes:f.elements.spacing.valueAsNumber||1440}):''
 }
 $('#repeatNote').hidden=!['persistent','scheduled','continuous'].includes(mode)
 const classify=f.querySelector('[name=lanes][value=classify]').checked
 const verified=classify&&$('#classificationWorkflow').value!=='legacy'
 const supervised=classify&&$('#classificationWorkflow').value==='agent'
 if(separateArchive()){
  if(historical&&supervised)$('#finishSavedOption').hidden=true
  $('#finishSavedLabel').innerHTML=supervised?'Finish matching saved files outside the archive<small>Use Complete historical records for archive updates with a separate budget.</small>':'Finish matching saved files and incomplete archive records<small>Fill archive gaps without replacing existing data.</small>'
 }
 $('#yearRule').hidden=!data.collectionFilters||!supervised||(!historical&&!lanes.includes('file'))
 for(const option of f.elements.workflow.options){
  option.disabled=supervised&&['scheduled','persistent','continuous'].includes(option.value)
 }
 f.elements.workflow.setCustomValidity(supervised&&['scheduled','persistent','continuous'].includes(mode)?
  'Select a finite run for supervised classification.':'')
 $('#fieldHelp').textContent=supervised?supervisedHelp+' Choose a finite run.':
  'New and saved originals only. Independent verification and text checks share the batch limit. Approval is required.'
 $('#fieldHelp').hidden=!verified
 $('#classModel').closest('.runGrid').hidden=$('#classAccess').hidden=verified
 $('#reviewBeforeMerge').disabled=verified
 if(verified)$('#reviewBeforeMerge').checked=true
 $('#mergeMode').hidden=classify&&$('#classificationWorkflow').value==='agent'||!classify&&!f.querySelector('[name=lanes][value=store]').checked
 $('#mergeExplanation').textContent=$('#reviewBeforeMerge').checked?'Review each proposal before approval adds or updates an archive record.':'Passing results can create or update archive records automatically.'
 const help=$('#buildHelp')
 $('#publisherOption').hidden=goal!=='municipal'||!runsData?.publisherNetwork
 help.hidden=!Object.hasOwn(goals,goal)
 help.textContent=[outside?'Screen web results first. Download and fully classify only shortlisted HTTPS PDFs. Other links stay out of the collection.':goal==='municipal'?'Follow new routes from municipal homepages and saved indexes. Download eligible documents as links appear, then check coverage.':historical&&supervised&&separateArchive()?'Update incomplete archive records only. No new files or downloads.':historical?'Saved files only. No discovery or downloads.':goal==='maintain'?'Find new documents and check for updates when due.':supervised&&separateArchive()?'Collect new originals. Archive updates have their own budget.':'Find new documents and finish matching saved files.',supervised?(catalogueEligible($('#classificationWorkflow'))&&$('#classificationWorkflowCatalogue')?.checked?'Source Agent · '+classificationName({agentReview:true,catalogueModel:$('#classificationWorkflowFirstReader')?.value||'gpt-6-luna'})+'.':'Source Agent · Sol Low.'):'',supervised?archivePolicy({archiveMode:$('#classificationWorkflowArchive').value})||'Review before merge.':'',hybridScan($('#classificationWorkflow'))&&$('#classificationWorkflowScanCoverage')?.value==='targeted'?'Paid OCR only on request.':''].filter(Boolean).join(' ')
 const signed=signedWorkflow($('#classificationWorkflow'))||!verified&&codexClass($('#classModel').value)
 classReasoning($('#classModel'),$('#classEffort'))
 $('#classAgent').textContent=supervised?agentAccountNote:codexNote
 $('#classAgent').hidden=!signed
 $('#economy').closest('label').hidden=$('#classReserve').closest('details').hidden=verified||!!signed
 const scan=classify&&hybridScan($('#classificationWorkflow'))
 const paid=scan||classify&&!signed||$('#planner').value==='responses'
 $('#paidSettings').hidden=$('#apiBudget').disabled=$('#grantUntil').disabled=!paid
 const extras=scan||$('#planner').value==='responses'
 $('#apiBudget').closest('label').hidden=!extras
 $('#apiScope').textContent=extras?'Shared limit for paid search and OCR.':paid?'API classification can use purchased credit.':''

 const destination=explore?'Save links only':classify&&$('#classificationWorkflow').value==='agent'?($('#classificationWorkflowArchive').value==='manual'?'Review first':'Automatic approval'):$('#mergeMode').hidden?'No database writes':$('#reviewBeforeMerge').checked?'Review first':'Automatic import'
 $('#configSummary').textContent=[modes[mode],destination,classify&&signed?'Codex':'',extras?'$'+($('#apiBudget').value||'0')+' search and OCR limit':paid?'API classification':''].filter(Boolean).join(' · ')
 $('#classSettings').hidden=!classify
 $('#noClassification').hidden=classify
 if(classify&&!signed&&!verified){
  const rate=classificationRates[$('#classModel').value]
  const scope=f.querySelector('[name=lanes][value=file]').checked?'Downloads including archive matches':'Matching saved documents including archived PDFs'
  const economy=$('#economy').checked
  $('#classReserve').textContent=(economy?'Reserve up to $':'Reserve $')+(rate.cents/100).toFixed(2)+' per section · Pay for tokens used'
  $('#classPricing').textContent=scope+' · '+(economy?economyText($('#classModel').value):'Reserve every section before starting the file.')+' Archived PDFs use 12 pages per section. Scans use 2 pages per section for transcription and proof. Long new PDFs use up to 12.'
 }
 $('#excerptChoice').hidden=!$('#investigator').value
 $('#repeat').hidden=Number(f.elements.passes.value)<2
 $('#codexFields').hidden=$('#planner').value!=='codex'
 $('#creditFields').hidden=$('#planner').value!=='responses'
 $('#plannerData').hidden=!$('#planner').value
 const web=$('#useWeb')
 web.disabled=!$('#webProvider').value||!outside&&(!lanes.includes('file')||fields.has('onlySeed')||internalOnly)
 if(outside)web.checked=!web.disabled
 if(web.disabled)web.checked=false
 $('#webTerms').textContent=publishers?'One separately billed search per municipality for other official publishers. Checking credits alone runs no search.':
  outside?'One separately billed search per municipality. Duplicates, known URLs and municipal sites are filtered locally.':web.disabled?'Enable downloads and clear the single-index restriction to search.':
  'One query on each municipal domain, billed separately. Checking credits alone runs no search.'
 $('#webQueryField').hidden=!web.checked
 $('#webCacheDays').disabled=!web.checked||!data.finalResults
 if(save)rememberScope()
 readyCities=[]
 $('#runError').textContent=''
 previewKey=''
 f.hidden=false
 $('#runPreview').hidden=true
 $('#runPreview').replaceChildren()
}
function useSettings(spec,homepages=false,restoreDraft=false){
 const f=$('#runForm')
 f.reset()
 if(spec.lanes&&!Object.hasOwn(spec,'finishSaved'))f.elements.finishSaved.checked=false
 for(const el of f.elements){
  if(!el.name||!(el.name in spec))continue
  const val=spec[el.name]
  if(el.type==='checkbox')el.checked=Array.isArray(val)?val.includes(el.value):val
  else el.value=Array.isArray(val)?val.join(', '):String(val)
 }
 if(!restoreDraft&&data.collectionFilters&&spec.lanes?.includes('file')){
  f.elements.mode.value='new'
  f.elements.requireYear.checked=true
 }
 if(spec.gap&&!f.elements.gap.value){
  $('#runError').textContent='This gap is no longer open. Select a new scope.'
  return
 }
 f.elements.workflow.value=spec.workflow||'advanced'
 if(spec.workflow==='calendar'){
  $('#firstStart').value=localInput(spec.startAt)
  f.elements.runCount.value=spec.passes
  f.elements.spacing.value=spec.minutes
 }
 if(spec.workflow==='scheduled')$('#schedule').value=String(spec.interval)
 $('#preset').value=spec.agentReview&&spec.finishSaved&&!spec.lanes?.includes('file')&&$('#preset option[value="historical"]')?'historical':spec.lanes?Object.keys(stageSets).find(k=>stageSets[k].length===spec.lanes.length&&stageSets[k].every(l=>spec.lanes.includes(l)))||'custom':'all'
 if(spec.outsideWeb&&!spec.agentReview){
  databaseDefaults(f,'outside')
  f.elements.mode.value='new'
  $('#webProvider').value=spec.webProvider
  $('#webQuery').value=spec.webQuery||''
  webCredits('select')
  formState()
  return
 }
 if(spec.outsideWeb){
  $('#preset').value='outside'
  $('#moreSettings').open=true
 }
 if(spec.publisherNetwork){
  $('#preset').value='municipal'
  f.elements.publisherNetwork.checked=true
 }
 if(spec.explore){
  $('#preset').value='explore'
  $('#moreSettings').open=true
 }
 $('#stagePicker').open=$('#preset').value==='custom'
 $('#categoryFilters').open=!!(spec.gap||spec.families?.length||spec.types?.length)
 $('#planner').value=spec.provider||(spec.model?'codex':'')
 $('#webProvider').value=spec.webProvider||''
 $('#useWeb').checked=!!spec.webProvider
 $('#webQuery').value=spec.webQuery||''
 $('#webCacheDays').value=spec.webCacheDays??7
 webCredits('select')
 $('#eachHome').checked=homepages
 restoreWorkflow($('#classificationWorkflow'),spec)
 if(spec.classModel){
  if(!spec.fieldReview)$('#classModel').innerHTML=classifierOptions(classificationRates,spec.classModel)
  $('#economy').checked=spec.economy!==false
  if(!spec.fieldReview)$('#classEffort').value=spec.classEffort
  if(paidClass(spec)){
   $('#apiBudget').value=spec.budgetCents/100
   $('#grantUntil').value=cutoffInput(spec.grantUntil)
  }
 }
 if(spec.provider==='responses'){
  $('#apiModel').value=spec.model
  $('#apiBudget').value=(spec.budgetCents||1000)/100
  $('#investigator').value=spec.investigator||''
  $('#shareExcerpt').checked=!!spec.excerpt
  $('#grantUntil').value=cutoffInput(spec.grantUntil)
  $('#apiEffort').value=spec.effort
 }
 paintCities()
 $('#advancedScope').open=!!(homepages||spec.seed||spec.fresh||spec.broad||spec.exclude?.length||spec.mode&&spec.mode!=='new'||spec.articles||spec.undated===false||spec.finishSaved===false)
 formState()
 if($('#planner').value==='codex')loadModels(spec.model,spec.effort)
}
function classificationTokens(j){
 const t=j.agentTokens
 const amount=j.charges?.documents.reduce((sum,x)=>sum+(x.equivalent||0),0)
 return tokenText(t.inputs,t.outputs)+(amount?' · ≈ $'+(amount/1e9).toFixed(4)+' API equivalent':' · Dollar estimate unavailable')
}
function apiTokens(j){
 const amount=j.charges?.total.usd
 return tokenText(j.input_tokens,j.output_tokens)+(amount?' · ≈ $'+(amount/1e9).toFixed(4):'')
}
function tokenText(input,output){
 return fmt(input+output)+' tokens · '+fmt(input)+' input · '+fmt(output)+' output'
}
function workerControls(d){
 for(const [id,action] of [['workerLimit','workers'],['classificationLimit','classificationLimit']]){
  const select=$('#'+id)
  select.parentElement.hidden=d[action]==null
  if(d[action]==null)continue
  select.innerHTML=Array.from({length:d.maxWorkers},(_,i)=>'<option value="'+(i+1)+'">'+(i+1)+'</option>').join('')
  select.value=d[action]
  select.onchange=async()=>{
   select.disabled=true
   try{
    await postRun({action,[action]:Number(select.value)})
    await refreshRuns()
   }catch(e){select.value=runsData[action];report(e)}
   finally{select.disabled=false}
  }
 }
}
function batchRows(batch){
 return runsData.runs.filter(j=>j.batch===batch)
}
const clockTime=at=>new Date(at*1000).toLocaleTimeString('en-GB',{hour12:false})
const stepNames={register:'Checking indexes',file:'Downloading',process:'Reading text',classify:'Classifying',store:'Importing',codex:'Planning',investigate:'Checking gaps'}
function batchProgress(g,spec){
 const p=g.progress
 if(!p)return ''
 const since=p.resumed?'Since resume at '+clockTime(p.resumed):'Since start'
 const latest=p.latest?'Last step started '+clockTime(p.latest):g.active?'Waiting for the first step':'No steps yet'
 const steps=[fmt(p.completed)+' steps completed',p.errors&&fmt(p.errors)+' errors',p.interrupted&&fmt(p.interrupted)+' interrupted'].filter(Boolean)
 const work=[fmt(p.registers)+' indexes checked',fmt(p.links)+' new links',fmt(p.files)+' files downloaded',
  p.matched&&fmt(p.matched)+' already in archive',p.duplicates&&fmt(p.duplicates)+' duplicates',p.reused&&fmt(p.reused)+' downloads avoided',fmt(p.processed)+' processed',p.classified&&fmt(p.classified)+' classified',
  !spec?.fieldReview&&((spec?.classModel||spec?.lanes.includes('store'))?fmt(p.stored)+' stored':'Archive writes off')].filter(Boolean)
 const active=Object.keys(stepNames).map(k=>{
  const matching=p.live.filter(x=>x.lane===k)
  if(!matching.length)return ''
  return '<small><b>'+stepNames[k]+'</b> · '+matching.map(x=>esc(x.city)+(x.ref?' #'+x.ref:'')).join(', ')+'</small>'
 }).join('')
 const pending=g.settling?'Finishing current operations':g.running?'Workers checking the queue or waiting between requests':
   g.queued?'Queued for the next available worker':g.waiting?'Waiting for the next scheduled check':g.paused?'Batch paused':''
 return '<div class="batchProgress"><b>'+since+'</b> · '+steps.join(' · ')+
  '<small>'+work.join(' · ')+'</small><small>'+latest+(!active&&pending?' · '+pending:'')+'</small>'+active+'</div>'
}
function sourceName(origin){
 const [kind,id]=origin.split(':')
 return (kind==='run'?'Run':'Batch')+' #'+id
}
function isSourceOf(job,origin){
 return origin==='run:'+job.id||origin==='batch:'+job.batch
}
function restoreFollowup(saved){
 const jobs=runsData.runs.filter(j=>saved.cities.includes(j.city)&&isSourceOf(j,saved.spec.history))
 collectionView('results')
 return reprocess(jobs,saved.spec.history,saved.spec)
}
function currentFollowup(job){
 return runsData.runs.find(other=>other.city===job.city&&other.spec.history&&
  (other.status==='paused'||activeRuns.includes(other.status))&&
  (other.id===job.id||isSourceOf(job,other.spec.history)))
}
const unfinishedFiles=j=>Math.max(0,(j.incomplete||0)-(j.heldReviews||0))
function followupTargets(jobs){
 return jobs.filter(j=>unfinishedFiles(j)&&!currentFollowup(j))
}
function workKind(s){
 if(s.outsideWeb&&s.agentReview)return {collect:true,classify:true,store:true,label:'Outside web collection',steps:'Search the web → Screen links → Download shortlisted PDFs → Extract text → Classify → Check archive eligibility'}
 if(s.outsideWeb)return {collect:true,classify:false,store:false,label:'Outside web search',steps:'Search the web → Remove known and municipal links → Screen snippets → Save shortlist'}
 if(s.explore)return {collect:true,classify:false,store:false,label:'Explore official sources',steps:'Check official pages → Explore linked indexes → Save candidate links'}
 const lanes=s.lanes
 const collect=lanes.includes('register')||lanes.includes('file')
 const classify=lanes.includes('classify')
 const store=classify||lanes.includes('store')
 const label=s.reviewFile?(s.reviewFile.reclassify?'Reclassify':'Classify')+' document #'+s.reviewFile.id:collect?(classify?'Collect and classify documents':lanes.includes('file')?'Collect documents':'Find document links'):
  classify?'Process saved files':lanes.includes('process')?'Extract saved text':'Import verified files'
 const steps=Object.keys(stages).filter(k=>lanes.includes(k)&&k!=='store').map(k=>({
  register:'Find links',file:'Download',process:'Extract text',classify:'Classify'
 })[k])
 if(store)steps.push(archivePolicy(s)?'Archive eligible files':s.reviewBeforeMerge?'Review queue':'Main database')
 return {collect,classify,store,label,steps:steps.join(' → ')}
}
const openJob=j=>j.status==='paused'||activeRuns.includes(j.status)
const cityCount=n=>fmt(n)+(n===1?' municipality':' municipalities')
const continueLabel=s=>workKind(s).collect?'Continue collecting':'Continue processing'
function parentWork(job){
 const origin=job.spec.history
 return origin&&runsData.runs.find(t=>t.city===job.city&&isSourceOf(t,origin))
}
function sourceLabel(job){
 const parent=parentWork(job)
 return parent?.batch?'Collection #'+parent.batch:sourceName(job.spec.history)
}
function rejectedKey(job){
 return job.keyMissing&&job.needsKey&&job.message?.includes('OpenAI HTTP 401')
}
function workCard(jobs,group,expanded){
 const j=jobs[0],spec=j.spec,kind=workKind(spec)
 const batch=group?.batch, id=batch||j.id
 const running=jobs.filter(x=>['queued','running','waiting'].includes(x.status))
 const paused=jobs.filter(x=>x.status==='paused')
 const blocked=paused.filter(x=>x.resumeBlocked)
 const eligible=paused.length-blocked.length
 const settling=jobs.find(x=>['pausing','stopping'].includes(x.status))
 const button=(action,title,style='link')=>`<button class="${style}" data-control="${action}" ${batch?'data-batch':'data-job'}="${id}">${esc(title)}</button>`
 const summary=[...new Set(jobs.filter(openJob).map(x=>x.status))].map(status=>{
  const n=jobs.filter(x=>x.status===status).length
  return batch?fmt(n)+' '+status:human(status)
 }).join(' · ')||'Needs attention'
 const state=settling?'Finishing the current step before '+(settling.status==='pausing'?'pausing.':'stopping.'):
  blocked.length===paused.length&&blocked.length&&!running.length?(batch?'All paused municipalities need attention.':blocked[0].resumeBlocked):''
 const canContinue=eligible&&!runsData.paused&&!settling
 const exhausted=paused.some(x=>!x.resumeBlocked&&x.reviewRemaining===0)
 const main=running.length?button('pause','Pause','secondary'):canContinue?
  button('resume',exhausted?'Increase limit & continue…':continueLabel(spec)+'…','primary'):group?.restoreIds.length?button('restore','Restore to paused','secondary'):
  batch&&blocked.length&&!eligible&&!settling?button('attention','See why','secondary'):''
 const total=group?.total||1
 const scope=total>1?cityCount(total):j.city
 const source=spec.history?' · From '+sourceLabel(j).toLowerCase():''
 const results=batch?button('cities','View results'):button('files','Documents')
 const limit=runsData.budgets[j.batch]
 const metadata=[modeLabel(spec),spec.start+'–'+spec.end,...(spec.topics||[]),...(spec.families||[]).map(f=>families[f]),spec.classModel&&classificationName(spec)].filter(Boolean)
 const saved=jobs.reduce((n,t)=>n+(t.localFiles||0),0)
 // The live counters cover the current interval. Show the full batch separately
 // only when the API includes all its rows, including older, finished jobs.
 let totals=''
 if(group?.progress?.resumed&&jobs.length===group.total){
  const sum=read=>fmt(jobs.reduce((n,x)=>n+(read(x)||0),0))
  totals='Batch total · '+[kind.collect&&sum(x=>x.results.links)+' links',kind.collect&&sum(x=>x.results.deliveries)+' downloads',
   sum(x=>x.fieldCounts?.processed??x.counts.process)+' processed',kind.store&&sum(x=>x.fieldCounts?.stored??x.results.imports)+' stored'].filter(Boolean).join(' · ')
 }
 const current=running.filter(x=>x.status==='running')
 const activity=current.slice(0,3).map(x=>x.city+' · '+stageText(x.message)).join(' / ')
 const completed=group?.progress?.completed??Object.values(j.counts).reduce((sum,n)=>sum+n,0)
 const pending=paused.find(x=>x.classificationRecovery)?.classificationRecovery
 // Explain a hold from a previous desk version without resuming a paused job.
 const legacyHold=!batch&&j.status==='paused'&&j.heldReviews&&!j.failures&&!pending&&
  j.message?.startsWith('Reviewer could not resolve #')&&j.message.endsWith('Continue to move on.')
 const deferred=jobs.reduce((n,x)=>n+(x.budgetDeferred||0),0)
 const progress=current.length?[activity,completed&&!activity.includes('Section ')?fmt(completed)+' steps done':''].filter(Boolean).join(' · '):
  jobs.some(x=>x.restorable&&x.message?.includes('HTTP 401'))?'OpenAI rejected the search assistance key (401). Restore to paused, then choose Continue to enter a replacement.':
  paused.some(rejectedKey)?'OpenAI rejected the API key (401). Choose Continue and enter a valid project key. Completed replies are saved.':
  legacyHold?'The disputed file is in Review → Held. Continue to move on to other documents.':
  pending?.cutoff?'#'+pending.item+' · Response limit reached on pages '+pending.cutoff.span+'. Confirm one retry.':
  pending?.citation?'#'+pending.item+' · Pages '+pending.citation+' need a new check against the original PDF':
  pending?.savedReviewer?'#'+pending.item+' · Reviewer reply saved · Continue to validate '+stageText(pending.savedReviewer):
  pending?.problem?'Automatic review on continue · #'+pending.item+' · '+stageText(pending.problem):
  (spec.fieldReview&&paused.find(x=>!x.message.startsWith('Paused.'))?.message)||
  paused.find(x=>/^(Reviewer could not resolve|Paused after #|Section checked for #|Response limit reached for #)/.test(x.message))?.message||
  (
  !batch&&j.topicPlan?(spec.economy?'':'Economy available · ')+planText(j.topicPlan):
  !batch&&paused.length&&!pending?j.message:
  pending?(pending.unavailable?'Review service unavailable (HTTP 503) · ':'Paused on ')+'#'+pending.item+' · '+(pending.retry?'A paid retry needs confirmation':pending.saved?fmt(pending.saved)+' saved '+(pending.saved===1?'reply':'replies'):'Preparing original'):'')
 const queued=jobs.filter(x=>x.status==='queued')
 const waits=[...new Set(queued.map(x=>x.message||'Waiting for a municipality worker.'))]
 const stop=jobs.some(openJob)?button('stop',batch?'Stop this group':'Stop permanently'):''
 const limits=running.filter(row=>row.reviewRemaining!=null).map(row=>
   '<small>'+(batch?esc(row.city)+' · ':'')+fmt(row.reviewRemaining)+(row.reviewRemaining===1?' classification':' classifications')+' left · '+
   '<button class="link" data-control="increaseLimit" data-job="'+row.id+'">Increase limit…</button></small>').join('')
 return `<article class="runCard workCard" data-work="${id}">
  <div class="workLine">
   <div class="workTitle"><h3>${kind.label}</h3>${pill(summary,settling||running.length?'blue':'warn')}
    <small>${esc(scope)} · #${id}${esc(source)}${!batch&&j.status==='paused'?' · Paused since '+date(j.updated):''}</small>
    ${spec._nonBidder?'<small>Non-bidder confirmed for this collection</small>':''}
   </div>
   <div class="workSteps">${state?'<small>'+esc(state)+'</small>':progress?'<small>'+esc(progress)+'</small>':''}
    ${queued.length?'<small>'+(batch?fmt(queued.length)+' queued · ':'')+esc(waits.slice(0,2).join(' · '))+'</small>':''}
    ${costSummary(group?[...jobs,...(group.extraCosts||[])]:jobs,button,running.length?(batch?{batch}:{id}):null)}
    ${limit?.source?fundingLine(jobs,limit,j.batch):''}
    ${!batch&&j.fieldCounts?'<small>'+[
     j.fieldCounts.approval&&button('mergeQueue','Review pending ('+fmt(j.fieldCounts.approval)+')'),
     j.fieldCounts.skipped&&button('skippedReviews','View skipped ('+fmt(j.fieldCounts.skipped)+')'),
     j.fieldCounts.recovering&&('Recovering '+fmt(j.fieldCounts.recovering)),
     j.fieldCounts.uncertain&&(fmt(j.fieldCounts.uncertain)+' unconfirmed submission'+(j.fieldCounts.uncertain===1?'':'s')+' · no automatic retry'),
     j.fieldCounts.interrupted&&(fmt(j.fieldCounts.interrupted)+' interrupted')
    ].filter(Boolean).join(' · ')+'</small>':''}
    ${limits}${deferred?'<small>'+fmt(deferred)+' deferred for budget</small>':''}</div>
   <div class="workPrimary">${main}${!batch?button('finalResults','Final results'):''}${!batch&&j.heldReviews?button('heldReviews','View held ('+fmt(j.heldReviews)+')'):''}</div>
  </div>
  ${settling?'':button('deleteWork',batch&&total>1?'Delete group…':'Delete…','link workDelete')}
  <details class="workDetails" ${expanded.has(String(id))?'open':''}><summary>Details</summary>
   <small>${esc(kind.steps)}</small>
   <small>${esc(metadata.join(' · '))}</small>
   ${fieldProgress(jobs)}
   ${group?batchProgress(group,spec):'<p dir="auto">'+(j.topicPlan&&!spec.economy?'Previous reservation · ':'')+esc(j.message)+'</p>'}
   ${totals?'<small>'+totals+'</small>':''}
   ${saved?'<small>'+fmt(saved)+(spec.history?' files in this job':' saved files linked to completed or paused runs')+'</small>':''}
   ${blocked.length&&batch&&(eligible||running.length)?'<p>'+fmt(blocked.length)+' will stay paused. '+button('attention','See why')+'</p>':''}
   ${limit?budgetLine(j.batch,true):''}
   <div class="flex">${results}${button('console','Terminal')}
   ${running.length&&canContinue?button('resume',continueLabel(spec)+' for '+cityCount(eligible)+'…'):''}
   ${batch&&followupTargets(jobs).length?button('reprocess','Start processing saved files…'):''}
   ${group?.restoreIds.length&&(canContinue||running.length)?button('restore','Restore failed runs'):''}
   ${stop}</div>
  </details>
 </article>`
}
// The API groups multi-city jobs. Include single-city work here too, linking
// saved-file processing to its source without combining their commands or limits.
function renderWork(d){
 const panel=$('#batchList')
 const expanded=new Set(Array.from(panel.querySelectorAll('details[open]'),el=>el.closest('[data-work]').dataset.work))
 const grouped=new Map(d.groups.map(g=>[g.batch,g]))
 const parents=new Map()
 const cards=new Map()
 for(const job of d.runs){
  const group=grouped.get(job.batch)
  if(!group&&!openJob(job))continue
  const id=group?.batch||job.id
  if(cards.has(id))continue
  const jobs=group?batchRows(group.batch):[job]
  cards.set(id,workCard(jobs,group,expanded))
  if(job.spec.history){
   const parent=parentWork(job)
   if(parent)parents.set(id,parent.batch||parent.id)
  }
 }
 const groups=new Map()
 for(const id of cards.keys()){
  let root=id
  const seen=new Set()
  while(cards.has(parents.get(root))&&!seen.has(root)){seen.add(root);root=parents.get(root)}
  if(!groups.has(root))groups.set(root,[root])
  if(id!==root)groups.get(root).push(id)
 }
 const html=[...groups.values()].map(ids=>'<section class="panel workGroup">'+ids.map(i=>cards.get(i)).join('')+'</section>').join('')||
  '<div class="panel empty workNext"><strong>No collection running</strong>'+
   (d.mergeCount?'<button class="primary" data-control="mergeQueue">Review '+fmt(d.mergeCount)+' pending</button>':'')+
   '<button class="link" id="emptyResults">View previous results</button></div>'
 if(panel.rendered!==html){
  panel.innerHTML=html
  panel.rendered=html
  if($('#emptyResults'))$('#emptyResults').onclick=()=>collectionView('results')
 }
 refreshWorkCosts(panel)
}
function updateRunStatus(d){
 // Repainting a form from cached data is not a successful server check.
 if(d!==runsData){
  connection.hidden=true
  lastContact=Date.now()
 }
 const batch=d.opinionBatch
 const reviewing=batch&&!batch.finishedAt
 $('#mergeQueue').textContent='Review'+(reviewing?' · '+batch.returned+'/'+batch.total:d.mergeCount?' ('+fmt(d.mergeCount)+')':'')+
  (d.storageCount?' · '+fmt(d.storageCount)+' awaiting storage':'')+
  (Object.keys(d.workerErrors||{}).length?' · Worker issues':'')
 renderOpinions(batch)
 const u=d.usage
 $('#usageTotals').textContent=tokenText(u.inputs,u.outputs)+' · '+fmt(u.calls)+' reported calls'+(d.usageCosts?' · '+costParts(d.usageCosts):'')
 runsData=d
 const schedules=$('#allSchedules'),markup=schedulePanel(d,true)
 if(schedules.dataset.rendered!==markup){
  schedules.innerHTML=markup
  schedules.dataset.rendered=markup
 }
 if(d.credit)renderCredit(d.credit)
 const paused=d.paused
 const counts={}
 for(const j of d.runs)counts[j.status]=(counts[j.status]||0)+1
 const running=counts.running||0
 const heading=paused?'Collection paused':running?running+' running':d.runs.some(j=>j.status==='queued'&&j.due<=Date.now()/1000)?'Queued':counts.waiting||counts.queued?'Scheduled':
  d.active?'Finishing steps':counts.paused?'No active workers':'Ready to collect'
 $('#liveCount').textContent=d.active?' ('+fmt(d.active)+')':''
 $('#status').textContent=heading
 $('#status').className='badge '+(paused?'warn':'')
 $('#switches').className='panel runStrip '+(paused?'suspended':'')
 for(const [limit,value] of [[$('#workerLimit'),d.workers],[$('#classificationLimit'),d.classificationLimit]]){
  if(value!=null&&!limit.disabled&&limit!==document.activeElement)limit.value=value
 }
 $('#deskStatus').textContent=paused?'Collection is disabled. Enable it to continue.':''
 $('#deskSpace').textContent=fmt(d.free)+' GiB free · '+d.reserve+' GiB reserved · Checked '+clockTime(Date.now()/1000)
 $('#queueCounts').textContent=['running','queued','waiting','paused','pausing','stopping'].filter(k=>counts[k]).map(k=>counts[k]+' '+k).join(' · ')||'No active jobs'
 const toggle=$('#toggleCollection')
 toggle.dataset.control=paused?'enable':'pauseAll'
 toggle.textContent=paused?'Enable collection':'Pause all'
 toggle.hidden=!paused&&!d.active
 $('#disableCollection').hidden=paused||!!d.active
 if($('#startRun')){
  const busy=d.runs.some(j=>readyCities.includes(j.city)&&activeRuns.includes(j.status))
  const duplicate=followup?.jobs.some(j=>readyCities.includes(j.city)&&currentFollowup(j))
  $('#startRun').disabled=!!$('#startRun').dataset.pending||paused||!previewKey||!readyCities.length||busy||overBudget||!!duplicate
  $('#startHint').textContent=duplicate?'These files already have a job. Open Work to continue it.':overBudget?'Preview a smaller batch or change the API budget.':!readyCities.length?'No work in scope. Adjust the filters.':busy?'A municipality is now busy. Preview again.':paused?'Enable collection above to start.':''
 }
 if(!d.active)$('#workNotice').textContent=''
 renderWork(d)
 const batches=$('#historyBatch')
 const ids=[...new Set([...d.runs,...(d.deletedResults||[])].map(r=>r.batch).filter(Boolean))].sort((a,b)=>b-a)
 if(batches.dataset.ids!==ids.join(',')){
  const previous=batches.value
  batches.innerHTML='<option value="">All batches</option>'+ids.map(id=>'<option value="'+id+'">Batch #'+id+'</option>').join('')
  batches.dataset.ids=ids.join(',')
  if(ids.includes(Number(previous)))batches.value=previous
 }
 renderHistory()
 if(connection.hidden)stamp()
}
const money=n=>'$'+(n/1e9).toFixed(4).replace(/(\.\d{2})0+$/,'$1')
// API amounts are integer nanodollars. Never round the editable balance up.
const creditValue=c=>(Math.floor(c.remaining/1e7)/100).toFixed(2)
const billingLinks='<a href="https://platform.openai.com/settings/organization/billing/" target="_blank" rel="noopener noreferrer">OpenAI Billing ↗</a> · <a href="https://platform.openai.com/settings/organization/billing/credit-grants" target="_blank" rel="noopener noreferrer">Credit grants ↗</a>'
function renderCredit(c){
 const summary=$('#apiCreditSummary')
 if(!summary)return
 summary.textContent=!c.revision?'Balance unknown':c.expired?'Desk stopped API use at '+cutoffText(c.until)+' · Check balance':
  money(c.remaining)+' estimated left · '+money(c.available)+' available after reservations'
 $('#apiCreditUsage').textContent=(c.revision?money(c.used)+' estimated spend since update':money(c.spent)+' recorded by this Desk')+
  ' · '+money(c.held)+' reserved or unreported'+(c.revision?' · Updated '+date(c.checked)+(c.until?' · Desk cutoff '+cutoffText(c.until):' · No Desk cutoff'):'')
 $('#editApiCredit').textContent=c.revision?'Update balance':'Set balance'
}
function editCredit(){
 const c=runsData.credit
 openDialog('OpenAI API','<h2>Update API credit</h2>'+
  '<p>Check the organization linked to your project key in '+billingLinks+'. Enter the balance shown there before subtracting any Desk reservations.</p>'+
  '<p>This Desk assumes one API organization. It deducts new reported usage and sets aside pending amounts across all batches. Refresh after purchases or spending elsewhere.</p>'+
  '<div class="runGrid"><label>Current API credit (USD)<input type="number" id="creditAmount" min="0" max="9000000" step="0.01" required></label>'+
  '<label>Stop API for all batches (optional, Israel time)<input type="datetime-local" id="creditUntil" value="'+esc(cutoffInput(c.until))+'"></label></div>'+
  '<button type="button" class="link" id="clearCreditUntil">Remove Desk cutoff</button>'+
  '<p>The Desk uses your estimate. It cannot see when OpenAI will switch to purchased credits. Updating this balance can restore API use on connected batches. Individual limits and stop times still apply.</p>'+
  '<label class="choice"><input id="confirmCredit" type="checkbox" required>I checked the organization, API credit and cutoff.</label>'+
  '<p id="creditError" role="alert"></p><button class="primary" id="saveApiCredit">Save balance</button>')
 $('#clearCreditUntil').onclick=()=>{$('#creditUntil').value=''}
 $('#saveApiCredit').onclick=async()=>{
  const amount=$('#creditAmount'),until=$('#creditUntil'),button=$('#saveApiCredit'),error=$('#creditError')
  if(!amount.reportValidity()||!until.reportValidity()||!$('#confirmCredit').reportValidity())return
  button.disabled=true
  try{
   const res=await postRun({action:'updateCredit',availableCents:Math.round(amount.valueAsNumber*100),grantUntil:until.value,confirmed:true,creditRevision:c.revision})
   drawer.close()
   runsData.credit=res.credit
   renderCredit(res.credit)
   const balance=$('#grantBalance')
   if(balance){
    balance.value=creditValue(res.credit)
    balance.dataset.revision=res.credit.revision
    balance.readOnly=true
    balance.oninput()
   }
   await refreshRuns()
  }catch(e){error.textContent=e.message;button.disabled=false}
 }
}
const fundingNames={api:'OpenAI API only',apiFirst:'API first, then signed-in Codex',codex:'Signed-in Codex only'}
function pausedReviewLine(jobs){
 const states=jobs.flatMap(j=>j.pausedReviews||[])
 const counts=Object.entries({codex:'on signed-in Codex',api:'on the API',unsent:'awaiting first request',
  saved:'with a saved result',unknown:'with unverified provider'}).flatMap(([key,label])=>{
   const n=states.filter(s=>s===key).length
   return n?[fmt(n)+' '+label]:[]
  })
 return counts.length?'Paused reviews · '+counts.join(' · '):''
}
function fundingLine(jobs,b,batch){
 jobs=jobs.filter(openJob)
 const active=jobs.filter(j=>j.activeFunding)
 const api=active.filter(j=>j.activeFunding==='api').length
 const signed=active.filter(j=>j.activeFunding==='codex')
 const connected=b.source!=='codex'&&jobs.length&&jobs.every(j=>j.apiConnected&&!j.keyMissing)
 const earlier=connected&&signed.filter(j=>j.switchReason==='API key disconnected').length
 const live=[connected&&'API connected',api&&fmt(api)+' API',
  signed.length&&fmt(signed.length)+' Codex'+(earlier?' ('+(earlier===signed.length?'':fmt(earlier)+' ')+'previously started)':'')].filter(Boolean).join(' · ')
 const reason=signed.find(j=>j.switchReason&&!(connected&&j.switchReason==='API key disconnected'))?.switchReason
 const reasons=[...new Set(jobs.map(j=>j.fundingReason).filter(Boolean))]
 const missing=jobs.some(j=>j.keyMissing)
 const next=b.source==='codex'?'Signed-in Codex only'+(!b.limit?' · $0 API limit':''):missing?
  'API key needed. Reconnect in Funding before continuing. '+reasons.join(' / '):reasons.length?
  (b.source==='apiFirst'?'API first → Codex':'API unavailable')+' · '+reasons.join(' / '):
  (b.source==='apiFirst'?'API first for new documents':'API only')+(jobs.some(j=>j.keyRestorable)?' · Keychain reconnect enabled':'')
 const paused=pausedReviewLine(jobs)
 return '<small class="fundingStatus">'+(live?'<b>'+live+'</b> · ':'')+(reason?'Codex switch reason · '+esc(reason)+' · ':'')+esc(next)+
  ' <button class="link" data-control="budget" data-batch="'+batch+'">Funding</button>'+
  (paused?'<br>'+esc(paused):'')+'</small>'
}
function budgetLine(batch,inGroup=false){
 const b=runsData.budgets[batch]
 if(!b)return ''
 return '<div class="liveBudget" data-budget="'+batch+'">'+(inGroup?'':'Batch #'+batch+' · ')+
  (b.source?'<strong>'+fundingNames[b.source]+'</strong> · ':'')+
  (b.unlimitedClassification?'<strong>API classification</strong> · '+(b.until?'Stop at '+esc(cutoffText(b.until)):'No batch cutoff'):b.limit?money(b.left)+' remaining of $'+(b.limit/100).toFixed(2)+' API limit · '+(b.until?'Stop at '+esc(cutoffText(b.until)):'No batch date cutoff'):'')+
  '<small>Recorded usage estimate '+money(b.spent)+' · Reserved or unreported '+money(b.held)+'</small>'+
  (b.documents?'<small>Average API cost '+money(b.spent/b.documents)+' per document · '+fmt(b.documents)+' with reported usage, including work in progress. Includes batch search costs.</small>':'')+
  (inGroup&&b.source?'':b.editable&&b.source===undefined?'<small>Restart the Desk to edit funding and cutoff settings.</small>':b.editable?'<button class="link" data-control="budget" data-batch="'+batch+'">Edit budget &amp; funding</button>':'')+'</div>'
}
function editBudget(batch){
 const b=runsData.budgets[batch],credit=runsData.credit
 const disconnected=batchRows(batch).some(j=>j.apiConnected===false)
 const refresh=!credit?.revision||credit.expired||credit.available<1e7
 const ref=keyRef()
 openDialog('Batch #'+batch,`<h2>Budget and funding</h2>
 <p>Applies to every municipality in this batch. Paused work stays paused.</p>
 ${b.source?`<label>Classification credit source<select id="batchFunding">${Object.entries(fundingNames).map(([k,v])=>'<option value="'+k+'" '+(b.source===k?'selected':'')+'>'+v+'</option>').join('')}</select></label>
 <small>Applies to new documents. Started documents keep their provider and any authorized fallback. Search and paid OCR keep their own settings.</small>`:''}
 <p>API spend ${money(b.spent)} · Reserved ${money(b.held)}</p>
 <div class="runGrid"><label><span id="budgetScope">Standard API limit (USD)</span><input id="newBudget" type="number" step="0.01" max="100000" value="${(b.limit/100).toFixed(2)}" required></label>
 <label>Stop API for this batch (Israel time)<input id="batchUntil" type="datetime-local" value="${esc(cutoffInput(b.until))}"></label></div>
 <button type="button" class="link" id="clearBatchUntil">Remove date cutoff</button>
 <small>Leave blank to follow the Desk stop time. The earlier of the two stops applies.</small>
 <p id="switchBalance">${credit?.expired?'The Desk stopped API use at '+esc(cutoffText(credit.until))+'. Check OpenAI for the actual balance.':(credit?.revision?money(credit.available)+' estimated API credit available across the Desk':'Desk balance unknown')+(credit?.until?' · Desk stop '+esc(cutoffText(credit.until)):'')}<span id="estimateScope" hidden> · This estimate does not limit classification.</span></p>
 <label class="choice" id="reconnectLabel" hidden><input type="checkbox" id="reconnectAPI"> ${disconnected?'Reconnect API for this batch':'Update API access'}</label>
 <div id="switchAPI" hidden>
 ${refresh?`<div id="refreshEstimate"><p>Check ${billingLinks}. To restore API access, update the shared estimate. This applies to all connected batches.</p>
 <div class="runGrid"><label>Current API credit (USD)<input id="fundBalance" type="number" step="0.01" min="0.01" required></label>
 <label>Stop all API use (Israel time)<input id="fundUntil" type="datetime-local" value="${esc(cutoffInput(credit?.until))}"></label></div></div>`:''}
 <label>${ref?'Saved API key selected · Optional override':'Project API key'}<input type="password" id="switchKey" autocomplete="off"></label>
 <label class="choice"><input type="checkbox" id="saveFundingKey" ${ref?.startsWith('mac-')?'checked':''}> Use Mac Keychain and reconnect after Desk restarts. A newly entered key is saved separately.</label>
 ${batchRows(batch).some(j=>j.spec.paidOcr)?'<small>Reconnecting also enables the paid scan checks selected for this batch.</small>':''}
 <small>OpenAI may charge purchased credits after the grant runs out. Only enable API use if that is acceptable.</small></div>
 <label class="choice" id="switchConsent" hidden><input type="checkbox" id="confirmFunding"><span></span></label>
 <p id="budgetError" role="alert"></p><button class="primary" id="applyBudget">Save settings</button>`)
 const source=()=>$('#batchFunding')?.value||'', field=$('#newBudget'),until=$('#batchUntil')
 const needsEstimate=()=>refresh&&(!b.unlimitedClassification||credit?.expired)
 function update(){
  const changed=source()!==b.source,api=!!source()&&source()!=='codex'
  $('#budgetScope').textContent=b.unlimitedClassification?'Search and paid OCR limit (USD)':'Standard API limit (USD)'
  $('#estimateScope').hidden=!b.unlimitedClassification||!!credit?.expired
  $('#reconnectLabel').hidden=!api||changed
  const paid=api&&(changed||$('#reconnectAPI').checked)
  if(refresh)$('#refreshEstimate').hidden=!needsEstimate()
  field.min=b.unlimitedClassification||source()==='codex'&&!b.limit?'0':'0.01'
  $('#switchAPI').hidden=!paid
  $('#switchConsent').hidden=!changed&&!paid
  $('#confirmFunding').checked=false
  $('#switchConsent span').textContent=(paid&&needsEstimate()?'I checked the new Desk balance and stop time. ':'')+'I authorize sending public originals for classification using '+fundingNames[source()]+'.'
 }
 if(b.source)$('#batchFunding').onchange=update
 $('#reconnectAPI').onchange=update
 update()
 $('#clearBatchUntil').onclick=()=>{until.value=''}
 $('#applyBudget').onclick=async()=>{
  const error=$('#budgetError'),button=$('#applyBudget')
  if(!field.reportValidity()||!until.reportValidity())return
  const args={action:'budget',batch,previous:b.limit,cents:Math.round(field.valueAsNumber*100),
    grantUntil:until.value===cutoffInput(b.until)?b.until:until.value,previousUntil:b.until,source:source(),previousSource:b.source}
  try{
   if(!$('#switchConsent').hidden){
    if(!$('#confirmFunding').checked)throw Error('Confirm the classification source and balance.')
    Object.assign(args,{shareOriginals:true,allowCodex:source()!=='api'})
    if(source()!=='codex'){
     if(needsEstimate()&&(!$('#fundBalance').reportValidity()||!$('#fundUntil').reportValidity()))return
     const apiKey=$('#switchKey').value.trim()
     if(!apiKey&&!ref)throw Error('Enter your API project key.')
     if(ref!==keyRef())throw Error('The saved key changed. Open Funding again.')
     button.disabled=true
     const restoreKey=$('#saveFundingKey').checked
     if(restoreKey&&!apiKey&&!ref?.startsWith('mac-'))throw Error('Enter your project key to save it in Mac Keychain.')
     let tabRef=ref||''
     if(restoreKey&&apiKey){
      const saved=await postRun({action:'saveMacKey',apiKey})
      tabRef=saved.tabRef
      localStorage.setItem(macRef,tabRef)
      localStorage.removeItem(balanceKey)
      $('#switchKey').value=''
     }
     Object.assign(args,{connectAPI:true,allowAPI:true,availableCents:needsEstimate()?Math.round($('#fundBalance').valueAsNumber*100):Math.floor((credit.available||0)/1e7),
      creditRevision:credit.revision,tabRef,restoreKey,apiKey:restoreKey?'':apiKey})
     if(needsEstimate())Object.assign(args,{confirmed:true,refreshCredit:true,deskUntil:$('#fundUntil').value})
    }
   }
   button.disabled=true
   await postRun(args)
   drawer.close()
   await refreshRuns()
  }catch(e){error.textContent=e.message;button.disabled=false}
 }
}
// Use the publisher's filename as a display hint only. Keep the recorded title intact.
function documentName(x){
 if(x.title?.trim())return x.title
 try{
  const part=new URL(x.url).pathname.split('/').pop()
  if(part)return decodeURIComponent(part)
 }catch{} // A malformed URL must not prevent the rest of the list from opening.
 return 'Document #'+x.id
}
const linkReasons={
 known:'Known URL · download skipped',
 checked:'Publisher checked',failed:'Download failed or interrupted',unavailable:'Publisher requires a document request',articles:'Articles excluded',undated:'No year clue · excluded',
 year:'Outside selected years',filters:'Outside selected filters',archiveYear:'Archive date outside selected years',
 deferred:'Known URL · postponed despite missing work',scheduled:'Next check scheduled',retry:'Waiting for publisher retry',
 local:'Saved file · still incomplete',review:'Saved file needs separate review',protected:'Protected or different municipality',
 complete:'Already complete',reused:'Handled through a saved file',fetch:'Eligible but not reached',tried:'Previously checked',
 blocked:'Source on hold',discovery:'Discovery only',candidate:'New candidate · ready for collection',repeated:'Same request as another candidate'
}
function linkBreakdown(report){
 if(!report||!Object.keys(report.counts).length)return ''
 return '<section class="destination"><b>Link breakdown</b>'+
  Object.entries(report.counts).sort((a,b)=>b[1]-a[1]).map(([kind,n])=>line(linkReasons[kind]||kind,fmt(n))).join('')+
  (report.reconstructed?'<small>Reconstructed from the saved settings and current source records.</small>':'')+'</section>'
}
const outcomeNames={archived:'Newly archived',duplicates:'Existing duplicates',updated:'Enriched existing records',
 existing:'Existing records',local:'Local only',protected:'Restricted'}
function webResults(web,provider){
 if(!web)return provider?'<small>Web search has no results yet.</small>':''
 let body=''
 if(web.shortlist){
  const c=web.excluded
  body='<p>'+fmt(web.results)+' results · '+fmt(c.municipal)+' municipal · '+fmt(c.known)+' known · '+fmt(c.duplicate)+' duplicates · '+fmt(c.invalid)+' unsupported</p>'+
   '<p>'+(web.screened?fmt(web.shortlist.length)+' shortlisted from '+fmt(web.candidates)+' candidates.':'Screening incomplete.')+' Search results alone do not establish the publisher or municipality.</p>'+
   web.shortlist.map(r=>'<article class="finalDocument"><b dir="auto">'+esc(r.title||r.host)+'</b><small>'+esc(r.host)+'</small><p>'+esc(r.reason)+'</p>'+
    (r.shared?'<small>'+(r.shared==='reused'?'Reused a saved PDF.':'Downloaded PDF matched a saved file.')+' Kept as a lead for this municipality. No additional review or archive entry.</small>':'')+
    (r.snippet?'<small dir="auto">'+esc(r.snippet)+'</small>':'')+'<p dir="ltr">'+safeUrl(r.url)+'</p></article>').join('')
 }else if(web.counts){
  const c=web.counts
  body='<div class="webCounts">'+[['New',c.new],['Previously known',c.known],['Updated',c.updated],
   ['Duplicates',c.duplicate],['Filtered out',c.filtered]].map(([label,n])=>'<span><b>'+fmt(n)+'</b> '+label+'</span>').join('')+'</div>'+
   '<details><summary>Search details</summary><small dir="auto">'+esc(web.query)+'</small><small>New and known count URLs. Updates are changed files. Duplicates include repeated URLs and identical files. Filters exclude off-site and unsupported links.</small></details>'
 }else if(web.status==='ok'){
  body='<p>'+fmt(web.results)+' hits · '+fmt(web.added)+' links added. This earlier search did not record a breakdown.</p>'
 }else{
  body='<p>'+esc(web.reason||web.error||human(web.status))+(web.previous?' Last attempt in run #'+web.previous.run+' · '+esc(date(web.previous.at))+' · '+esc(human(web.previous.status))+'. No new charge.':'')+'</p>'
 }
 return '<section class="destination webResults"><b>Web search · '+esc(human(web.provider))+'</b>'+
  (!web.counts&&web.query?'<small dir="auto">'+esc(web.query)+'</small>':'')+body+'</section>'
}
function compareEnrichment(x){
 if(x.group!=='updated')return ''
 const c=x.comparison
 if(!c)return '<small>Comparison unavailable · No matching signed history loaded.</small>'
 const display=v=>v==null||v===''||Array.isArray(v)&&!v.length?'Missing':Array.isArray(v)?subjectNames(v):String(v)
 const date=c.rows.find(r=>r.label==='Catalogue date')
 const evidence=e=>{
  const pages=e.pages.map(n=>x.pdf&&x.original?
   '<a target="_blank" rel="noopener" href="/api/reading-original?'+new URLSearchParams(x.original)+'#page='+Number(n)+'">Page '+Number(n)+'</a>':
   'Page '+Number(n))
  return '<p><bdi>'+esc(e.value)+'</bdi> · '+(pages.join(', ')||esc(e.refs.join(', ')))+
   (e.reason?'<br><bdi>'+esc(e.reason)+'</bdi>':'')+'</p>'
 }
 return '<details class="enrichment"><summary>Compare changes</summary>'+
  '<small>At import · '+esc([c.policy,c.model,c.effort].filter(Boolean).join(' · '))+'</small>'+
  '<table><thead><tr><th>Field</th><th>Before</th><th>After</th></tr></thead><tbody>'+
  c.rows.map(r=>'<tr class="'+(r.changed?'added':'kept')+'"><th scope="row">'+esc(r.label)+
   '<small>'+(r.changed?(display(r.before)==='Missing'?'Added':'Changed'):'Unchanged')+'</small></th>'+
   '<td dir="auto">'+esc(display(r.before))+'</td><td dir="auto">'+esc(display(r.after))+'</td></tr>'+
   (r.changed?'<tr><td colspan="3">'+(r.evidence.length?'<details><summary>'+esc(r.label)+' evidence</summary>'+
    r.evidence.map(evidence).join('')+'</details>':'No linked evidence available for this field.')+'</td></tr>':'')).join('')+
  '</tbody></table>'+
  (date&&c.reviewedDate&&c.reviewedDate.split(':').pop()!==date.after?
   '<p>Reviewer date differs from catalogue date · '+esc(c.reviewedDate)+'</p>':'')+
  '<b>Decision extraction now · '+esc(x.eligibility)+'</b><p>'+esc(x.reason)+'</p>'+
  (c.priorEligibility?'<small>At approval · '+esc(c.priorEligibility)+' · '+
   ([c.priorEligibility,x.eligibility].includes('Unconfirmed')?'Change unknown':
    c.priorEligibility===x.eligibility?'Unchanged':'Status changed since approval')+'</small>':
   '<small>Previous eligibility was not recorded. A change cannot be confirmed.</small>')+'</details>'
}
function resultDocument(x,run){
 const subjects=subjectNames(x.subjects)
 const dates=Object.entries(x.dates||{}).map(([k,v])=>human(k)+' · '+v).join(', ')
 const original=x.original?'<a class="readingLink" href="/api/reading-original?'+new URLSearchParams(x.original)+'" target="_blank" rel="noopener">Original'+(x.pdf?' PDF':'')+' ↗</a>':''
 const record=archiveLink(x.doc,'Archive record')
 const accessible=x.group!=='protected'
 const status=archiveName(x.classification)||labels[x.classification]||human(x.classification)||'Unclassified'
 const summary=[human(x.role),dates||(x.doc?'No verified date':''),subjects].filter(Boolean).join(' · ')
 return '<section class="docRow finalDocument" data-run="'+run+'" data-file-id="'+x.id+'">'+
  '<div class="resultCaption"><small>#'+x.id+' · '+outcomeNames[x.group]+'</small>'+
  (accessible?pill(status,x.classification==='verified'?'':'neutral'):'')+'</div>'+
  '<bdi>'+esc(x.title||'Untitled document')+'</bdi>'+
  (accessible&&x.step==='merge'?'<div class="recordHeader">'+reviewBadges(x)+proposalLink(x)+'</div>':'')+
  (accessible?'<div class="resultFacts">'+esc(summary)+'</div>'+meetingContext(x.meeting):'')+
  (x.doc?'<div class="documentLinks"><button class="viewStored" data-stored="'+esc(x.doc)+'">View stored fields</button>'+original+'</div>':'')+
  compareEnrichment(x)+
  '<details class="resultEvidence"'+(x.doc?'':' open')+'><summary>Decision extraction · '+esc(x.eligibility)+' <span>· Details &amp; files</span></summary>'+
  '<p class="decisionReason">'+esc(x.reason)+'</p>'+
  (x.subtype?'<small>Subtype · '+esc(x.subtype)+'</small>':'')+
  (x.dateNotes?.length?'<details><summary>Date evidence</summary>'+x.dateNotes.map(note=>'<p dir="auto">'+esc(note)+'</p>').join('')+'</details>':'')+
  (accessible?'<div class="documentLinks">'+(x.doc?'':original)+readingLink(x.id,x.candidate?'candidate':'')+
   readingLink(x.doc,x.archiveText?'archive':'',true)+classLink(x.id)+record+'</div>'+
   (!x.candidate&&!x.archiveText?'<small>No extracted text available.</small>':'')+
   (x.scan&&data?.scanSearch?scanPanel(x.scan,'','OCR results · Search scanned pages'):x.pdf?'<small>OCR results unavailable.</small>':''):'')+'</details></section>'
}
async function finalResults(j,group='all',offset=0){
 const heading='Run #'+j.id+' · '+j.city
 openDialog(heading,'<h2>Final results</h2><p id="loadingResults" role="status">Loading documents…</p>')
 const pending=$('#loadingResults')
 let d
 try{
  d=await api('final-results',{run:j.id,group,offset})
 }catch(error){
  if(!pending.isConnected||!drawer.open)return
  const message=error.message==='Unknown route'?'This Desk is running an older backend. Restart Collection Desk, then try again.':error.message
  openDialog(heading,'<h2>Final results</h2><p role="alert">'+esc(message)+'</p><button class="secondary" id="retryResults">Try again</button>')
  $('#retryResults').onclick=()=>finalResults(j,group,offset).catch(report)
  return
 }
 if(!pending.isConnected||!drawer.open)return
 if(!d.downloads&&(j.spec?.outsideWeb||d.web?.shortlist)){
  openDialog(heading,'<div class="row"><h2>Outside web search</h2><button class="link" id="refreshResults">Refresh</button></div>'+webResults(d.web,d.provider))
  $('#refreshResults').onclick=()=>finalResults(j).catch(report)
  return
 }
 const total=Object.values(d.counts).reduce((a,b)=>a+b,0)
 const tabs=Object.entries({all:total,...d.counts}).filter(([key,n])=>n||['all','archived','duplicates'].includes(key))
 const show=(key,start=0)=>finalResults(j,key,start).catch(report)
 openDialog(heading,'<div class="row"><h2>Final results</h2><button class="link" id="refreshResults">Refresh</button></div>'+
  '<small>'+esc(human(d.status))+' · '+fmt(total)+(total===1?' local file':' local files')+'</small>'+
  '<div class="recordHeader"><small>Local files include downloads that have yet to reach the archive.</small>'+
  (d.pending?'<button class="link" data-control="mergeQueue" data-job="'+j.id+'">Review pending ('+fmt(d.pending)+') →</button>':'')+'</div>'+
  (d.downloads?'<p class="downloadCounts">Known URLs skipped ('+fmt(d.downloads.skipped)+') · Unchanged files downloaded ('+fmt(d.downloads.unchanged)+') · New documents downloaded ('+fmt(d.downloads.new)+')'+
   (d.downloads.reused?' · Shared PDFs reused ('+fmt(d.downloads.reused)+')':'')+
   (d.downloads.updated?' · Updated downloads ('+fmt(d.downloads.updated)+')':'')+
   (d.downloads.unavailable?' · Attachment responses without a document ('+fmt(d.downloads.unavailable)+')':'')+'</p>':'')+
  (d.scanLeads?.count?'<details><summary>Archived scans needing text and date review ('+fmt(d.scanLeads.count)+')</summary>'+
   '<p>'+Object.entries(d.scanLeads.years).map(([year,n])=>esc(year)+' · '+fmt(n)).join(' &nbsp; ')+'</p>'+
   '<small>Current archive for this municipality. A scan can have several year hints. These do not confirm coverage or count as new downloads.</small></details>':'')+
  webResults(d.web,d.provider)+'<div class="flex resultGroups">'+tabs.map(([key,n])=>
  '<button class="resultGroup '+(group===key?'primary':'secondary')+'" aria-pressed="'+(group===key)+'" data-group="'+key+'">'+
   (outcomeNames[key]||'All')+' ('+fmt(n)+')</button>').join('')+'</div>'+
  (d.files.map(x=>resultDocument(x,j.id)).join('')||'<p>No documents in this group.</p>')+
  '<div class="flex">'+(d.total>20?'<button class="secondary" id="resultPrev" '+(d.offset?'':'disabled')+'>Previous</button>'+
   '<span>'+fmt(d.offset+1)+'–'+fmt(d.offset+d.files.length)+' of '+fmt(d.total)+'</span>'+
   '<button class="secondary" id="resultNext" '+(d.offset+20>=d.total?'disabled':'')+'>Next</button>':'')+
  '<button class="link" id="backToFiles">Run documents</button></div>')
 returnToFiles=()=>show(group,d.offset)
 for(const btn of drawer.querySelectorAll('[data-stored]')){
  btn.onclick=()=>{
   const top=drawer.scrollTop,file=btn.closest('.finalDocument').dataset.fileId
   viewStored(btn.dataset.stored,async()=>{
    await show(group,d.offset)
    const link=$('.finalDocument[data-file-id="'+file+'"] [data-stored]')
    if(link){link.focus({preventScroll:true});drawer.scrollTop=top}
   })
  }
 }
 $('#refreshResults').onclick=returnToFiles
 $('#backToFiles').onclick=()=>runFiles(j).catch(report)
 for(const btn of drawer.querySelectorAll('.resultGroup'))btn.onclick=()=>show(btn.dataset.group)
 if(d.total>20){
  $('#resultPrev').onclick=()=>show(group,d.offset-20)
  $('#resultNext').onclick=()=>show(group,d.offset+20)
 }
}
async function runFiles(j,kind='files',offset=0,anchor=null,previous=''){
 const d=await api('run-files',{run:j.id,offset})
 if(anchor&&(!anchor.isConnected||!drawer.open))return
 if(!d.localTotal&&d.linkTotal&&kind==='files')kind='links'
 const total=kind==='files'?d.localTotal:d.linkTotal
 const rows=d[kind].map(x=>{
  const progress=reviewProgress(x.classificationJob)
  const local=x.path?'<a class="filePath" target="_blank" rel="noopener noreferrer" href="/api/original?run='+j.id+'&amp;item='+x.id+'">'+esc(x.path)+'</a>':''
  return '<section class="docRow" data-run="'+j.id+'" data-file-id="'+esc(x.id)+'"><bdi>'+esc(documentName(x))+'</bdi><small>#'+esc(x.id)+' · '+
   esc(x.stages?x.stages.map(t=>({file:'Downloaded',duplicate:'Duplicate',process:'Processed',classify:'Classification',store:'Stored'})[t]).join(' · ')||'Saved file':'Publisher link · '+(linkReasons[x.reason]||x.status))+
   (x.archiveClass?' · '+archiveName(x.archiveClass):'')+(x.doc?' · Already archived':x.stages&&x.path?' · Local only':'')+(progress?' · '+esc(progress):x.reviewFields?.length?' · Missing '+esc(fieldNames(x.reviewFields)):
    x.step==='merge'||x.step==='rejected'?' · '+esc(labels[x.step]):'')+
   (x.classificationJob?.automatic?' · Automatic reviewer used':x.classificationJob?.checks?' · Reviewer history available':'')+'</small>'+(x.stages?documentLinks(x,j.id):'')+
   (local&&!x.reading?'<a class="readingLink" href="/api/original?run='+j.id+'&amp;item='+x.id+'" target="_blank" rel="noopener">Original ↗</a>':'')+
   (x.stages&&!x.reading&&!progress?'<small>'+esc(x.step==='process'?'Waiting for text extraction':labels[x.step]||'No text available')+'</small>':'')+
   (local?'<details><summary>File path and source</summary>'+local:x.stages&&!x.reclassifiable?'<small>Local file unavailable or on hold</small>':'')+
   (x.url?'<div>'+safeUrl(x.url)+'</div>':'')+(local?'</details>':'')+'</section>'
 }).join('')
 const heading='Run #'+j.id+' · '+j.city
 const html='<h2>Run documents</h2><div class="flex">'+
  '<button id="localDocs" '+(!d.localTotal&&d.linkTotal?'disabled ':'')+'class="'+(kind==='files'?'primary':'secondary')+'">Local files ('+d.localTotal+')</button>'+
  '<button id="sourceDocs" class="'+(kind==='links'?'primary':'secondary')+'">Discovered links ('+d.linkTotal+')</button>'+
  '<button id="finalDocs" class="secondary">Final results</button></div>'+
  '<p>'+(kind==='files'?'Local files include archive matches and unfinished work. Open Final results to see what was stored.':'These links were discovered during this run. Some may fall outside the collection filters.')+'</p>'+
  (kind==='links'?linkBreakdown(d.linksReport):'')+
  (rows||'<p>No documents in this section yet.</p>')+
  '<div class="flex"><button class="secondary" id="docPrev" '+(offset?'':'disabled')+'>Previous</button>'+
  '<span>'+Math.min(total,offset+1)+'–'+Math.min(total,offset+20)+' of '+total+'</span>'+
  '<button class="secondary" id="docNext" '+(offset+20>=total?'disabled':'')+'>Next</button></div>'
 if(html===previous)return
 const expanded=anchor?[...$('#detail').querySelectorAll('.docRow:has(details[open])')].map(x=>x.dataset.fileId):[]
 const top=drawer.scrollTop
 openDialog(heading,html)
 if(anchor){
  for(const id of expanded){
   const source=$('.docRow[data-file-id="'+id+'"] details')
   if(source)source.open=true
  }
  drawer.scrollTop=top
 }
 const panel=$('#localDocs')
 if(kind==='files')watchDrawer(panel,()=>runFiles(j,kind,offset,panel,html))
 const show=(tab,start=0)=>runFiles(j,tab,start).catch(report)
 returnToFiles=()=>show(kind,offset)
 $('#localDocs').onclick=()=>show('files')
 $('#sourceDocs').onclick=()=>show('links')
 $('#finalDocs').onclick=()=>finalResults(j).catch(report)
 $('#docPrev').onclick=()=>show(kind,offset-20)
 $('#docNext').onclick=()=>show(kind,offset+20)
}
let historyLimit=20
const pickedResults=new Set()
let resultScope=''
function resultPicker(j){
 if(openJob(j))return ''
 return '<input type="checkbox" data-result-pick="'+j.id+'" aria-label="Select run #'+j.id+' · '+esc(j.city)+'" '+(pickedResults.has(j.id)?'checked':'')+'> '
}
function filterHistory(){
 historyLimit=20
 renderHistory()
}
const finishedBuild=j=>['finished','incomplete'].includes(j.status)&&j.fieldCounts&&j.spec.lanes.includes('file')
const noReviews=j=>finishedBuild(j)&&!j.counts.classify&&!j.fieldCounts.stored
const unassessed=j=>j.status==='finished'&&j.spec.workflow==='complete'&&j.spec.lanes.includes('register')&&j.spec.lanes.includes('file')&&!j.plan?.discovery?.assessment
function outcomeTitle(j){
 if(j.status==='incomplete')return 'Coverage incomplete'
 if(unassessed(j))return 'Coverage unassessed'
 if(j.status!=='finished')return human(j.status)
 if(j.spec.outsideWeb&&!j.spec.agentReview)return j.plan?.added?'New outside links':j.plan?'No new outside links':'Search skipped'
 if(j.spec.explore)return j.linksReport?.counts?.candidate?'New links found':j.failures?'Search incomplete':'No new candidate links'
 if(j.completion==='Finished'&&noReviews(j))return 'No documents reviewed'
 if(j.completion==='Finished'&&finishedBuild(j)&&!j.fieldCounts.stored)return 'No new documents stored'
 return j.completion||'Finished'
}
function historyMatches(){
 const text=$('#historyFilter').value.trim().toLowerCase()
 const batch=Number($('#historyBatch').value),status=$('#historyStatus').value
 if(status==='deleted')return (runsData.deletedResults||[]).filter(j=>(!batch||j.batch===batch)&&
  [j.city,catalog[j.city]?.he||'',j.status,'#'+j.id,'batch #'+j.batch].some(v=>v.toLowerCase().includes(text)))
 return runsData.runs.filter(j=>(!batch||j.batch===batch)&&
  (!status||(status==='coverage'?unassessed(j)||j.status==='incomplete':status==='unreviewed'?noReviews(j):status==='empty'?finishedBuild(j)&&!j.fieldCounts.stored:status==='followup'?!!j.spec.history:status==='unfinished'?unfinishedFiles(j)&&!currentFollowup(j):status==='attention'?j.status==='incomplete'||j.linksReport?.unresolved||j.waitingMerge||j.awaitingStorage||j.heldReviews||j.rejected||j.incomplete||j.resumeBlocked||j.status==='failed'||j.failures:status==='blocked'?j.resumeBlocked:status==='merge'?j.waitingMerge:status==='gaps'?j.completion==='Finished with gaps':status==='classified'?j.completion==='Fully classified':j.status===status))&&
  [j.city,catalog[j.city]?.he||'',j.status,'#'+j.id,'batch #'+j.batch].some(v=>v.toLowerCase().includes(text)))
}
function renderHistory(){
 const paused=runsData.paused
 const deleted=$('#historyStatus').value==='deleted'
 const jobs=historyMatches(),visible=jobs.slice(0,historyLimit)
 const filtered=$('#historyFilter').value||$('#historyBatch').value||$('#historyStatus').value
 $('#coverageFilter').setAttribute('aria-pressed',String($('#historyStatus').value==='coverage'))
 $('#clearRunFilters').hidden=!filtered
 const cities=cityCount(new Set(jobs.map(j=>j.city)).size)
 $('#historyCount').textContent=cities+' · Showing '+fmt(visible.length)+' of '+fmt(jobs.length)+(jobs.length===1?' run':' runs')
 $('#moreRuns').hidden=visible.length===jobs.length
 $('#copyMatches').hidden=deleted||!$('#historyBatch').value||!jobs.length||jobs.some(j=>j.spec.history)
 // Keep selections across paging and polling, never across filters.
 const scope=JSON.stringify(['#historyFilter','#historyBatch','#historyStatus'].map(id=>$(id).value))
 if(resultScope!==scope)pickedResults.clear()
 resultScope=scope
 const selectable=jobs.filter(j=>!openJob(j))
 const ended=new Set(selectable.map(j=>j.id))
 const selectableCities=cityCount(new Set(selectable.map(j=>j.city)).size)
 for(const id of pickedResults)if(!ended.has(id))pickedResults.delete(id)
 $('#pickResults').hidden=!ended.size
 $('#pickResults').disabled=pickedResults.size===ended.size
 $('#pickResults').textContent='Select all ('+selectableCities+' · '+fmt(ended.size)+(ended.size===1?' run)':' runs)')
 $('#clearResults').hidden=!pickedResults.size
 $('#changeMatches').hidden=!pickedResults.size
 $('#discoverMatches').hidden=deleted||!pickedResults.size||!$('#preset option[value="municipal"]')||
  jobs.some(j=>pickedResults.has(j.id)&&!finishedBuild(j))
 $('#outsideMatches').hidden=$('#discoverMatches').hidden||!$('#preset option[value="outside"]')
 $('#changeMatches').textContent=(deleted?'Restore selected':'Delete selected')+' ('+fmt(pickedResults.size)+')'
 $('#resultScope').textContent=jobs.length>ended.size?'To stop and delete active or paused work, open Work.':''
 const eligible=followupTargets(jobs)
 $('#repairMatches').hidden=!$('#historyBatch').value||!eligible.length
 $('#repairMatches').textContent='Process saved files · '+fmt(eligible.length)+(eligible.length===1?' city':' cities')
 $('#copyMatches').textContent='Use settings for '+jobs.length+(jobs.length===1?' city':' cities')
 // Active and paused budgets live in Work. Closed ones stay in history.
 const open=new Set(runsData.runs.filter(openJob).map(j=>j.batch))
 const other=[...new Set(visible.map(j=>j.batch))].filter(b=>!open.has(b)&&runsData.budgets[b])
 const budgetMarkup=other.map(b=>budgetLine(b)+fieldProgress(runsData.runs.filter(j=>j.batch===b))).join('')
 if($('#historyBudgets').rendered!==budgetMarkup){
  $('#historyBudgets').rendered=budgetMarkup
  $('#historyBudgets').innerHTML=budgetMarkup
 }
 $('#pastCosts').hidden=!other.length
 const expanded=new Set(Array.from($('#runList').querySelectorAll('details[open]'),el=>el.dataset.run))
 const html=visible.map(j=>{
  const ctl=(key,title)=>'<button class="link" data-control="'+key+'" data-job="'+j.id+'">'+title+'</button>'
  if(deleted)return '<article class="runCard"><div class="runIdentity">'+resultPicker(j)+'<b>'+esc(j.city)+'</b><small>#'+j.id+
   (j.batch?' · Batch #'+j.batch:'')+'</small></div><div>'+esc(human(j.status))+' · '+date(j.updated)+
   '</div><div class="flex resultActions">'+ctl('finalResults','Final results')+ctl('costs','Cost breakdown')+ctl('restoreResults','Restore')+'</div></article>'
  const ignored=(j.plan?.ignored_routes?.length||0)+(j.plan?.followup?.ignored_routes?.length||0)
  const origin=j.spec.history,linked=currentFollowup(j)
  const source=parentWork(j)
  const action=['queued','running','waiting'].includes(j.status)?ctl('pause','Pause')+ctl('stop','Stop'):
    j.status==='paused'?(paused||j.resumeBlocked?'':ctl('resume',continueLabel(j.spec)+'…'))+ctl('stop','Stop'):j.status==='pausing'?ctl('stop','Stop'):''
  const warn=j.resumeBlocked||j.restorable||j.recoverable||j.failures||j.status==='failed'
  const progress=j.spec.outsideWeb&&!j.spec.agentReview?esc(j.message):j.spec.explore?[fmt(j.counts.register)+' pages checked',fmt(j.plan?.rounds||0)+' planning rounds',
   fmt(j.linksReport?.counts?.candidate||0)+' new candidate links'].join(' · '):[
   j.localFiles!=null?fmt(j.localFiles)+(origin?(j.localFiles===1?' file in this run':' files in this run'):(j.localFiles===1?' local file':' local files')):fmt(j.counts.process)+' processed',
   j.fieldCounts?.stored&&fmt(j.fieldCounts.stored)+' stored',
   j.fieldCounts?.uncertain&&fmt(j.fieldCounts.uncertain)+' unconfirmed submission'+(j.fieldCounts.uncertain===1?'':'s')+' · no automatic retry',
   j.fieldCounts?.interrupted&&fmt(j.fieldCounts.interrupted)+' interrupted',
   !j.fieldCounts&&j.incomplete&&fmt(j.incomplete)+' incomplete',
   j.waitingMerge&&fmt(j.waitingMerge)+' awaiting review'
  ].filter(Boolean).join(' · ')
  return `<article class="runCard">
  <div class="runIdentity">
   ${resultPicker(j)}<button data-job="${j.id}" data-control="detail">${esc(j.city)}</button>
   <small class="sourceTag">${esc(workKind(j.spec).label)}</small>
   <small>#${j.id}${j.batch&&j.batch!==j.id?' · Batch #'+j.batch:''} · ${j.status==='waiting'?'Next '+date(j.due):date(j.updated)}</small>
  </div>
  <div class="runOutcome">
   <div class="flex">${pill(outcomeTitle(j),j.status==='failed'?'fail':j.status==='paused'||j.status==='incomplete'||unassessed(j)||j.incomplete||j.failures||j.linksReport?.unresolved?'warn':activeRuns.includes(j.status)?'blue':'neutral')}
   <span class="runTotals">${progress}</span></div>
   ${j.status==='incomplete'||j.status==='finished'&&j.plan?.discovery?'<small>'+esc(j.message)+'</small>':''}
   ${j.spec.explore&&j.status==='finished'?'<small>'+esc(j.message)+'</small>':''}
   ${finishedBuild(j)?'<small>'+[fmt(j.counts.register||0)+(j.counts.register===1?' index checked':' indexes checked'),!j.fieldCounts.stored&&'0 stored',j.fieldCounts.held&&fmt(j.fieldCounts.held)+' held',j.fieldCounts.failed&&fmt(j.fieldCounts.failed)+' failed'].filter(Boolean).join(' · ')+'</small>':''}
   ${costSummary([j],ctl)}
   ${j.linksReport?.unresolved?'<small>'+fmt(j.linksReport.unresolved)+' discovered links need attention · See Documents</small>':''}
   ${j.outside?'<small>'+fmt(j.outside)+' outside the collection scope · '+ctl('skippedReviews','View skipped')+'</small>':''}
   <details data-run="${j.id}" ${expanded.has(String(j.id))?'open':''}>
    <summary>Details</summary>
   ${fieldProgress([j])}
   <span class="runTotals">${origin?'Saved files only':fmt(j.results.links)+' links · '+fmt(j.results.deliveries)+' deliveries'} · ${fmt(j.fieldCounts?.processed??j.counts.process)} processed · ${(j.spec.classModel||j.spec.lanes.includes('store'))?fmt(j.fieldCounts?.stored??j.results.imports)+' imported'+(j.results.enriched?' · '+fmt(j.results.enriched)+' updated':''):'Archive writes off'}</span>
   ${j.localFiles?'<small>'+[fmt(j.localFiles)+(origin?' touched in this job':' unique files'),j.incomplete&&fmt(j.incomplete)+' incomplete',j.waitingMerge&&fmt(j.waitingMerge)+' awaiting review',j.awaitingStorage&&fmt(j.awaitingStorage)+' awaiting storage',j.fieldImports&&fmt(j.fieldImports)+' verified imports',j.rejected&&fmt(j.rejected)+' rejected',j.results.duplicates&&fmt(j.results.duplicates)+' duplicates'].filter(Boolean).join(' · ')+'</small>':''}
   ${origin?'<small>'+esc(classificationName(j.spec))+' · '+(archivePolicy(j.spec)||(j.spec.reviewBeforeMerge?'Review before merge':'Automatic merge'))+'</small>':''}
   ${source?.incomplete!=null?'<small>'+esc(sourceName(origin))+' · '+fmt(source.incomplete)+' of '+fmt(source.localFiles)+' saved files still incomplete</small>':''}
   ${linked&&linked.id!==j.id?'<button class="link followupLink" data-control="focusFollowup" data-job="'+linked.id+'">View saved-file work #'+linked.id+' · '+esc(human(linked.status))+'</button>':''}
   ${(!j.spec.workflow||j.spec.workflow==='advanced')?`<small>Pass ${j.pass} of ${j.spec.passes} · ${j.used} of ${j.spec.limit} steps</small>
  <progress value="${j.used}" max="${j.spec.limit}" aria-label="Pass progress"></progress>`:''}

   ${warn||activeRuns.includes(j.status)?`<small dir="auto">${j.failures?j.failures+' failed step'+(j.failures===1?'':'s')+' · ':''}${esc(j.resumeBlocked||(j.restorable?(j.message?.includes('HTTP 401')?'OpenAI rejected the search assistance key (401).':j.message==='Unknown Codex register'?'The planner suggested links outside the source list.':'Another API request halted this run.')+' Restore from batch #'+j.batch+' to keep your progress.':j.recoverable?'The saved API response will be reused when you continue.':j.message))}</small>`:''}
    <small>${esc(modeLabel(j.spec))} · ${esc(j.spec.model||'Local search')}${j.spec.classModel?' · Classification '+esc(classificationName(j.spec)):''}${archivePolicy(j.spec)?' · '+archivePolicy(j.spec):j.spec.reviewBeforeMerge?' · Review before merge':''}</small>
    ${j.agentTokens?.inputs!=null?'<small>Codex · '+classificationTokens(j)+'</small>':''}
    ${j.input_tokens!=null?'<small>API · '+apiTokens(j)+'</small>':''}
    ${ignored?'<small>'+ignored+' suggestions ignored because they did not match the supplied source list.</small>':''}
    ${warn||activeRuns.includes(j.status)?'':'<small dir="auto">'+esc(j.message)+'</small>'}
    <div class="flex">${action+ctl('detail','Activity')+ctl('console','Terminal')+(origin?'':ctl('copy','Use settings'))}
    ${unfinishedFiles(j)&&!linked?ctl('reprocess','Start processing saved files…'):''}</div>
   </details>
  </div>
  <div class="flex resultActions">${ctl('finalResults',j.spec.outsideWeb&&!j.spec.agentReview?'Web shortlist':'Final results')}${j.spec.outsideWeb&&!j.spec.agentReview?'':ctl('files','Documents')}
  ${j.spec.publisherNetwork?ctl('publishers','Publishing bodies'):''}
   ${j.linksReport?.counts?.deferred&&j.spec.completeArchive&&!j.spec.fresh&&!j.spec.onlySeed&&j.spec.mode==='due'?ctl('catchUp','Preview remaining work…'):''}
   ${j.heldReviews?ctl('heldReviews','View held ('+fmt(j.heldReviews)+')'):''}
   ${j.waitingMerge?ctl('mergeQueue','Review results ('+j.waitingMerge+')'):''}
   ${j.awaitingStorage?ctl('storageQueue','Awaiting storage ('+j.awaitingStorage+')'):''}
   ${openJob(j)?'':ctl('deleteResults','Delete')}

  </div></article>`
 }).join('')||'<p class="empty">'+(filtered?'No matching runs.':runsData.deletedResults?.length?'All previous runs are in Deleted results. Saved files and archive records are unchanged. <button id="showDeletedResults" class="link">View deleted results ('+fmt(runsData.deletedResults.length)+')</button>':'No runs yet. Your first run will appear here.')+'</p>'
 // Do not replace controls under a reader's cursor on every unchanged poll.
 const list=$('#runList')
 if(list.rendered!==html){
  list.innerHTML=html;list.rendered=html
  const deletedLink=$('#showDeletedResults')
  if(deletedLink)deletedLink.onclick=()=>{$('#historyStatus').value='deleted';filterHistory()}
 }
}
let lastRefresh=0,lastContact=0,pollPending=false
async function refreshRuns(){
 const n=++runRequest,form=$('#runForm')
 let d
 try{d=await api('runs')}
 catch(e){
  if(n>lastRefresh&&state.view==='runs'&&form?.isConnected){
   lastRefresh=n
   $('#lastContact').textContent=lastContact?'Showing saved status from '+date(lastContact/1000)+'.':'Showing saved status.'
   if(drawer.open&&connection.parentNode!==drawer)drawer.prepend(connection)
   connection.hidden=false
   $('#status').textContent='Status unavailable'
   $('#status').className='badge warn'
   $('#deskStatus').textContent='Retrying live updates…'
   $('#workNotice').textContent=''
  }
  throw e
 }
 if(n>lastRefresh&&state.view==='runs'&&form?.isConnected){
  lastRefresh=n
  updateRunStatus(d)
 }
}
async function pollRuns(){
 if(document.hidden||state.view!=='runs'||!$('#runForm')||pollPending)return
 pollPending=true
 try{await refreshRuns()}
 catch(e){if(connection.hidden&&state.view==='runs')report(e)}
 finally{pollPending=false}
}
document.addEventListener('visibilitychange',pollRuns)
function resumeScope(body,d){
 const selected=d.runs.filter(j=>j.status==='paused'&&(body.batch?j.batch===body.batch:j.id===body.id))
 const jobs=selected.filter(j=>!j.resumeBlocked).sort((a,b)=>a.id-b.id)
 const blocked=selected.filter(j=>j.resumeBlocked)
 const budget=d.budgets[jobs[0]?.batch]
 const needsKey=jobs.some(j=>j.keyMissing&&j.needsKey)
 const signature=JSON.stringify([d.paused,jobs.map(j=>[j.id,j.city,j.updated,j.retryDiscovery,j.editableModels,j.pinnedModel,j.spec,j.keyMissing,j.recoverable,j.classificationRecovery,j.topicPlan]),budget?.limit])
 return {jobs,blocked,budget,needsKey,signature}
}
// Edit only work that hasn't started. Opening this form never submits a turn.
function resumeModelEditor(jobs,fields){
 const root=$('#resumeModels')
 if(!root)return ()=>({})
 const controls={}
 const hint=$('#modelHint')
 const changed=()=>{
  const result={}
  for(const [field,{model,effort}] of Object.entries(controls)){
   if(!model.value||!effort.value)continue
   const name=model.value
   if(jobs.some(({spec:s})=>name!==(s[field]||'').replace(/^codex:/,'')||
         effort.value!==s[field==='classModel'?'classEffort':'effort'])){
    result[field]={name,effort:effort.value}
   }
  }
  return result
 }
 const update=()=>{
  const edits=changed()
  const paid=Object.keys(edits).some(k=>fields[k]==='api')
  const signed=Object.keys(edits).some(k=>fields[k]==='codex')
  hint.textContent=[signed?'Uses your signed-in Codex allowance.':'',paid?'API charges apply within the existing budget.':'',
    edits.classModel?'New classifications use '+edits.classModel.name+' · '+edits.classModel.effort+'.':'',
    edits.model?'Search uses '+edits.model.name+' · '+edits.model.effort+'.':'',
    edits.investigator?'Follow-up search uses '+edits.investigator.name+'.':''].filter(Boolean).join(' ')
  if($('#currentClass'))$('#currentClass').hidden=!!edits.classModel
  if($('#currentSearch'))$('#currentSearch').hidden=!!edits.model
  if($('#resumeBalance'))$('#resumeBalance').hidden=!(paid&&(edits.model||edits.investigator))
  const estimate=$('#economyInfo')
  if(estimate)estimate.hidden=!!edits.classModel||$('#resumeEconomy')?.checked===false
 }
 const render=(field,list)=>{
  const names={classModel:'Classification',model:'Search',investigator:'Follow-up search'}
  const key=field==='classModel'?'classEffort':'effort'
  const s=jobs[0].spec
  const current=(s[field]||'').replace(/^codex:/,'')
  const same=jobs.every(j=>j.spec[field]===s[field]&&j.spec[key]===s[key])
  const row=document.createElement('div')
  row.className='runGrid'
  row.innerHTML='<label>'+names[field]+' model<select id="resume-'+field+'"></select></label>'+
   '<label>Reasoning<select></select></label>'
  const [model,effort]=row.querySelectorAll('select')
  effort.id='resume-'+key
  if(field==='investigator'&&controls.model){
   effort.parentNode.remove()
   row.append('Uses search reasoning')
  }
  const reasoning=field==='investigator'&&controls.model?controls.model.effort:effort
  const choices=Object.fromEntries(list.map(m=>[m.name,fields[field]==='api'?apiNames[m.name]:m.name]))
  const fallback=same&&!current?'Local search':'Keep current settings'
  const supported=list.some(m=>m.name===current&&m.efforts.includes(s[key]))
  model.innerHTML=options({'':fallback,...choices},same&&supported?current:'')
  const refresh=()=>{
   if(reasoning===effort){
    const levels=list.find(m=>m.name===model.value)?.efforts||[]
    effort.innerHTML=options(Object.fromEntries(levels.map(e=>[e,human(e)])),effort.value||s[key])
    effort.disabled=!levels.length
   }
   update()
  }
  controls[field]={model,effort:reasoning}
  $('#modelFields').append(row)
  model.onchange=refresh
  effort.onchange=update
  refresh()
 }
 let loading=false
 root.ontoggle=async()=>{
  if(!root.open||loading)return
  loading=true
  const status=$('#resumeAccess')
  try{
   if(Object.values(fields).includes('codex')){
    status.textContent='Loading signed-in Codex models…'
    modelChoices=(await postRun({action:'models'})).models
    if(!root.isConnected)return
   }
   for(const [field,provider] of Object.entries(fields)){
    const list=provider==='codex'?modelChoices:Object.keys(apiNames).map(name=>({name,efforts:['none','low','medium','high','xhigh']}))
    render(field,list)
   }
   status.textContent=''
  }catch(e){status.textContent=e.message+' Close and reopen to retry.';loading=false}
 }
 if($('#resumeEconomy'))$('#resumeEconomy').onchange=update
 return ()=>{
  const modelChanges=changed()
  const keys=Object.keys(modelChanges)
  if(!keys.length)return {}
  const balance=$('#resumeBalance input')
  if(balance&&!balance.parentNode.hidden&&!balance.reportValidity())throw Error('Confirm available API credit.')
  return {modelChanges,modelSnapshot:Object.fromEntries(jobs.map(j=>[j.id,j.updated])),
    allowCodex:keys.some(k=>fields[k]==='codex'),allowAPI:keys.some(k=>fields[k]==='api'),
    ...(balance&&!balance.parentNode.hidden?{availableCents:Math.round(balance.valueAsNumber*100)}:{})}
 }
}
function increaseLimit(job){
 if(!job||job.reviewRemaining==null)throw Error('Refresh Current work to check this limit.')
 openDialog('Classification limit · #'+job.id,
  '<h2>Increase limit</h2><p>'+esc(job.city)+' · Remaining classifications '+fmt(job.reviewRemaining)+'</p>'+
  '<label>Additional documents<input type="number" id="additionalReviews" required min="1" step="1"></label>'+
  '<p>The run keeps working. This adds to the existing limit. Usage is charged as usual.</p>'+
  '<p id="increaseError" role="alert"></p><div class="flex"><button class="primary" id="addReviews">Increase limit</button>'+
  '<button class="secondary" id="cancelIncrease">Cancel</button></div>')
 const input=$('#additionalReviews'),button=$('#addReviews'),error=$('#increaseError')
 $('#cancelIncrease').onclick=()=>drawer.close()
 button.onclick=async()=>{
  if(!input.reportValidity())return
  button.disabled=true
  try{
   await postRun({action:'increaseLimit',id:job.id,city:job.city,previousLimit:job.spec._agentStop,additional:input.valueAsNumber})
   if(button.isConnected)drawer.close()
   await refreshRuns()
  }catch(e){button.disabled=false;error.textContent=e.message}
 }
}
function confirmContinue(body){
 const {jobs,blocked,budget,needsKey:missingKey,signature}=resumeScope(body,runsData)
 const resumeSigned=missingKey&&jobs.every(j=>j.signedResumeAvailable)&&!body.diagnoseTarget
 const needsKey=missingKey&&!resumeSigned
 const replaceKey=jobs.some(rejectedKey)
 if(!jobs.length||runsData.paused)throw Error('This work is no longer available to continue. Refresh Work for the latest status.')
 const spec=jobs[0].spec,kind=workKind(spec)
 if(jobs.some(j=>j.spec.agentReview)&&!supportedAgent(runsData))throw Error('Restart Collection Desk to load Source Agent 5 before continuing.')
 const single=!body.batch||runsData.groups.find(g=>g.batch===body.batch)?.total===1
 const editors=jobs.filter(j=>j.reviewRemaining!=null||single&&j.spec.agentReview&&!j.spec.reviewFile)
 const limitFields=editors.map((j,index)=>{
  const remaining=j.reviewRemaining,suffix=index||''
  return '<section class="resumePlan reviewLimit" data-limit-run="'+j.id+'">'+
   (single?'':'<b>'+esc(j.city)+' · #'+j.id+'</b> ')+
   (remaining===0?'<b>Classification limit reached</b>':'')+
   '<label>'+(remaining===0?'Additional documents to classify':'Pause after this many classifications')+
   '<input type="number" id="reviewLimit'+suffix+'" min="1" step="1" placeholder="'+(remaining==null?'No limit':'Enter a number')+'" value="'+(remaining||'')+'" '+(remaining==null?'':'required')+'></label>'+
   '<small>Counts from now, including holds and failures. Completed documents stay saved.</small>'+
   (remaining==null?'':'<label class="choice"><input type="checkbox" id="removeReviewLimit'+suffix+'"> Continue without a classification limit</label>')+'</section>'
 }).join('')
 const target=body.diagnoseTarget
 const downloads=data.collectionFilters&&!target?jobs.filter(j=>j.spec.lanes.includes('file')&&!j.spec.history):[]
 const strictJobs=downloads.filter(j=>j.spec.agentReview&&j.spec.undated)
 const checks={...sourceChecks}
 if(downloads.some(j=>j.spec.mode==='untried')&&downloads.every(j=>!j.spec.finishSaved))checks.untried='Untried only'
 const filterFields=downloads.length?'<section class="resumePlan"><label>Source checks<select id="resumeMode">'+
  options(checks,downloads.every(j=>j.spec.mode==='untried')?'untried':'new')+'</select></label><small id="resumeModeHint"></small>'+
  (strictJobs.length?'<label class="choice"><input type="checkbox" id="resumeYear" '+(strictJobs.every(j=>j.spec.requireYear===false)?'':'checked ')+(strictJobs.some(j=>j.spec.requireYear)?'disabled':'')+
   '><span>Require a verified year in the selected range'+(single?' ('+spec.start+'–'+spec.end+')':'')+
   '<small>Inspect undated links. Exclude documents with no verified year from the archive, including context-only records.</small></span></label>':'')+
  '<small>Applies to remaining work. Existing archive records stay unchanged.</small></section>':''
 const name=resumeSigned?'Continue with signed-in Codex':target?'Diagnose pages '+target.span:continueLabel(spec)
 const saved=jobs.filter(j=>j.recoverable).length
 const recoveries=target?[]:jobs.map(j=>j.classificationRecovery).filter(Boolean)
 const replies=recoveries.reduce((n,r)=>n+r.saved,0)
 const retries=recoveries.filter(r=>r.retry)
 const extended=recoveries.some(r=>r.extended)
 const retryCost=retries.reduce((n,r)=>n+r.retryCents,0)
 const scope=jobs.length===1?jobs[0].city:cityCount(jobs.length)
 const tabRef=keyRef(),credit=creditDetails()
 const cityList=jobs.map(j=>esc(j.city)).join(', ')
 const selected=jobs.length===1&&spec._sectionJob&&jobs[0].classificationRecovery?.id===spec._sectionJob
 const limited=selected&&spec._sectionSpan&&!jobs[0].message?.startsWith('Section checked for #')
 const destination=archivePolicy(spec)||(spec.explore?'Save links in the Desk. The document archive stays unchanged.':!kind.store?'No database writes.':spec.reviewBeforeMerge||selected?'Passing files wait for you in Review.':'Passing files go straight to the main database.')
 const lead=limited?'Only pages '+spec._sectionSpan+' of document #'+jobs[0].classificationRecovery.item+' will continue. Other sections stay saved.':
  jobs.length===1&&jobs[0].message?.startsWith('Response limit reached for #')?jobs[0].message+' Continuing resumes the run. This document stays in Review → Held.':
  selected?'Only document #'+jobs[0].classificationRecovery.item+' will continue. The run will pause after this document.':
  spec.reviewFile?'Only document #'+spec.reviewFile.id+' will continue.':
  kind.collect?(kind.classify?(spec.finishSaved?'Matching saved files and new downloads include classification.':'New downloads include classification.'):'Classification is off for this collection.'):
  spec.history&&recoveries.length?'Processing will continue through the remaining eligible files in this job. No new downloads.':
  'Uses saved files only. No new downloads.'
 const unaffected=runsData.runs.filter(j=>openJob(j)&&j.spec.history&&jobs.some(t=>t.city===j.city&&isSourceOf(t,j.spec.history)))
 const id=body.batch||body.id
 const offer=paidClass(spec)&&!spec.fieldReview&&!target&&jobs.some(j=>j.spec.completeArchive&&!j.spec.reviewFile&&!j.spec.economy)
 const plan=jobs.length===1&&jobs[0].topicPlan
 const fields=target||limited?{}:Object.fromEntries(Object.entries(jobs[0].editableModels||{}).filter(
  ([k,v])=>jobs.every(j=>j.editableModels?.[k]===v)))
 const pinned=jobs.filter(j=>j.pinnedModel).map(j=>'#'+j.pinnedModel.item+' · '+j.pinnedModel.model+' / '+j.pinnedModel.effort)
 const interrupted=jobs.filter(j=>j.retryDiscovery)
 const pausedReviews=pausedReviewLine(jobs)
 openDialog('Continue · #'+id,
  '<h2>'+name+'?</h2><p class="resumeLead">'+esc(scope)+'</p>'+filterFields+limitFields+
  (jobs.some(j=>j.codexAfterCutoff)?'<p>API cutoff reached. Classification continues with signed-in Codex. Paid API scan checks remain off.</p>':'')+
  (interrupted.length?'<p>Continuing authorizes one new signed-in Codex search for each interrupted municipality ('+interrupted.length+'). Earlier attempts may have used allowance. Completed searches stay saved.</p>':'')+
  (pausedReviews?'<p><b>'+esc(pausedReviews)+'</b><br>Reviews that already used signed-in Codex stay on it. Saved replies are kept.</p>':'')+
  (jobs.length>1?'<div class="resumeCities">'+cityList+'</div>':'')+
  (target?'<section class="resumePlan" id="diagnosisPlan"><b>Only document #'+target.item+' · Pages '+esc(target.span)+'</b>'+
   '<p>GPT-5.4 ('+esc(target.effort)+') will compare the two readings with the original pages and extracted text. If the source is unclear, the file stays held.</p>'+
   '<p>Only a clear reading or extraction error triggers one fresh reading and independent review. Other sections stay saved. The run pauses before any unread section or other document. A complete proposal waits for approval.</p>'+
   '<small>Up to 5 API requests · $0.60 reserved per request · $3.00 maximum reservation across these checks.</small></section>':
   '<section class="resumePlan"><b>'+esc(kind.steps)+'</b><p>'+lead+' '+destination+'</p></section>')+
  (!target&&!spec.reviewFile&&!recoveries.length&&!pinned.length&&jobs.some(j=>j.heldReviews)?
   '<p>Held documents stay in Review → Held. Collection continues with other eligible files.</p>':'')+
  (unaffected.length?'<p>Separate saved-file work stays unchanged for '+esc(unaffected.map(j=>j.city).join(', '))+'.</p>':'')+
  (spec.history?'<p>'+esc(sourceLabel(jobs[0]))+' keeps its current status.</p>':'')+
  (blocked.length?'<details><summary>'+blocked.length+' will stay paused</summary>'+blocked.map(j=>'<p>'+esc(j.city)+' · '+esc(j.resumeBlocked)+'</p>').join('')+'</details>':'')+
  (resumeSigned?'<p>Uses your signed-in Codex allowance. Reconnect the API later in Funding.</p>':budget?.unlimitedClassification?'<p>'+classificationSpend+'</p>':budget?.limit?'<p><b>'+money(budget.left)+' remaining</b> of the $'+(budget.limit/100).toFixed(2)+' batch limit</p>':'')+
  (spec.scanOcr?'<p>'+scanSummary(spec)+'</p>':'')+
  (pinned.length&&!target?'<p>Already started · '+esc(pinned.join(', '))+'<br>These files finish with their original settings to preserve saved checks.</p>':'')+
  (Object.keys(fields).length?'<details id="resumeModels" class="resumePlan"><summary>Change models &amp; reasoning</summary>'+
   '<small>Changes apply when you continue. Completed work stays saved.</small>'+
   '<div id="modelFields"></div><small id="resumeAccess" role="status"></small>'+
   (!needsKey&&!paidClass(spec)&&(fields.model==='api'||fields.investigator==='api')?'<label id="resumeBalance" hidden>Available API credit (USD)<input type="number" min="0.01" step="0.01" required></label>':'')+
   '</details><small id="modelHint" role="status"></small>':'')+
  (spec.classModel&&!target&&!extended?'<small id="currentClass">Classification · '+(jobs.every(j=>classificationName(j.spec)===classificationName(spec))?esc(classificationName(spec)):'Varies by municipality')+'</small>':'')+
  (extended?
   '<small>Extended section review · GPT-5.4 · '+(spec.classEffort==='xhigh'?'xhigh':'high')+' reasoning · Up to 64,000 output tokens for the remaining checks on these pages. Each request reserves $1.32 from the same batch. Only actual usage is charged.</small>':
   paidClass(spec)&&!target?'<small>'+esc(diagnosisTerms(spec))+'</small>':'')+
  recoveries.filter(r=>r.savedReviewer).map(r=>'<p><b>Reviewer reply saved · #'+r.item+'</b><br>'+esc(stageText(r.savedReviewer))+
   '. The desk will validate this reply without repeating the call. Later steps may use the API.</p>').join('')+
  recoveries.filter(r=>r.problem).map(r=>'<p><b>Automatic review · #'+r.item+'</b><br>'+esc(stageText(r.problem))+
   '. The reviewer will check the entire affected section against the original. Valid replies stay saved.</p>').join('')+
  jobs.filter(j=>!target&&!j.classificationRecovery?.citation&&j.message?.startsWith('Reviewer could not resolve')).map(j=>'<p>'+esc(j.message)+'</p>').join('')+
  recoveries.filter(r=>r.citation).map(r=>'<p><b>Check PDF citations · #'+r.item+' · Pages '+esc(r.citation)+'</b><br>'+
   'The previous readings could not be verified. Continue uses PDF passages and scanned pages for a paid check. Sections citing only repeated headers on scans are also rechecked. Other completed sections stay saved.</p>').join('')+
  (jobs.some(j=>j.spec.agentReview&&j.spec.agentPolicy!==runsData.sourceAgentPolicy)?'<section class="resumePlan"><b>Earlier Source Agent review</b><p>Version '+agentVersion(runsData)+' uses the latest review tools. Continuing keeps this run’s original spending scope. Decision extraction still requires a governing date.</p><label class="choice"><input id="upgradeAgent" type="checkbox"> Use Source Agent '+agentVersion(runsData)+' for unstarted documents in these older runs</label><small>Leave unchecked to keep the previous version. Started files keep their saved work. Held files stay in Review.</small></section>':'')+
  (offer?'<label class="choice"><input id="resumeEconomy" type="checkbox" checked> Use Economy for files that haven’t started</label>':'')+
  (!target&&!limited&&(offer||spec.economy)?'<section id="economyInfo" class="resumePlan"><small>'+esc(economyText(spec.classModel))+'</small>'+
   (plan?'<p><b>'+esc(planText(plan))+'</b></p><small>Whole file estimate · $'+plan.estimate.toFixed(2)+' if readings agree · $'+plan.escalated.toFixed(2)+' if every section needs a decision</small>'+
    '<details><summary>How this is estimated</summary><small>'+fmt(plan.sections)+' sections. Planning assumptions per request include 1,500 output tokens, about 3,000 input tokens per page image and 1 token per 1.5 text characters. The second example uses images throughout. Actual usage can vary. No partial results are imported.</small></details>':'')+'</section>':'')+
  (spec.model&&!target?'<small id="currentSearch">Search · '+esc(spec.model)+(spec.provider==='responses'?' · API credits':' · Codex allowance')+'</small>':'')+
  (saved?'<small>'+saved+' completed API responses will be reused.</small>':'')+
  recoveries.filter(r=>r.cutoff).map(r=>'<p>Pages '+esc(r.cutoff.span)+' reached the '+fmt(r.cutoff.previous)+' token limit. The prior charge remains recorded. One retry can use up to '+fmt(r.cutoff.limit)+' output tokens.</p>').join('')+
  recoveries.filter(r=>r.unavailable).map(r=>'<p>HTTP 503 · Review service unavailable. Retry #'+r.item+
    ' at '+esc(r.failedStep)+'. The original file is saved.</p>').join('')+
  (recoveries.length?'<p>Continue '+recoveries.map(r=>'#'+r.item).join(', ')+'. '+
    (replies?fmt(replies)+' saved '+(replies===1?'reply':'replies')+' will be checked against the original request. Only matching replies are reused. ':'')+
    'Remaining checks use this batch’s budget.</p>':'')+
  (jobs.length===1&&!body.batch&&recoveries.length&&spec.reviewBeforeMerge&&!spec.reviewFile&&!selected?
    '<label class="choice"><input type="checkbox" id="pauseAfterReview"> Pause after document #'+recoveries[0].item+' before starting any other work</label>':'')+
  (retries.length?'<label class="choice"><input type="checkbox" id="confirmRetry"> I authorize '+retries.length+
    ' paid '+(retries.length===1?'retry':'retries')+' for '+retries.map(r=>'#'+r.item).join(', ')+
    ' ($'+(retryCost/100).toFixed(2)+' reserved). The earlier requests have no saved reply and may still be billed.</label>':'')+
  (!resumeSigned&&(budget||paidClass(spec))?'<small>New API calls can incur charges.</small>':'')+
  (needsKey&&budget?.source==='apiFirst'?'<p class="flagged">API first is disconnected. Reconnect below to continue with API credit. Started Codex documents keep their provider.</p>':'')+
  (needsKey?'<p><label>Available credit (USD)<input id="resumeCredit" type="number" min="0.01" step="0.01" required></label></p>'+
   (replaceKey?'<p class="flagged">OpenAI rejected the previous key (401). Enter a valid key for this project. Completed replies are saved. By default, this change applies only to the runs you continue.</p>':'')+
   '<p><label>'+(replaceKey?'Replacement project key':tabRef?'Saved key selected · Optional override':'Project key')+'<input id="resumeKey" type="password" autocomplete="off"></label></p>'+
   (replaceKey?'<label class="check"><input type="checkbox" id="saveReplacement"> '+(tabRef?.startsWith('mac-')?'Replace the saved Mac Keychain key':'Save this key in Mac Keychain')+' for future collections and reconnect after Desk restarts</label>':
    budget?.source==='apiFirst'?'<label class="check"><input type="checkbox" id="resumeRestore" '+(tabRef?.startsWith('mac-')?'checked':'')+'> Use Mac Keychain and reconnect after Desk restarts. A newly entered key is saved separately.</label>':''):'')+
  '<p id="resumeError" role="alert"></p><div class="flex"><button class="primary" id="confirmContinue">'+name+'</button>'+
  '<button id="cancelContinue" class="secondary">Cancel</button></div>')
 if(downloads.length){
  const mode=$('#resumeMode'),hint=$('#resumeModeHint')
  mode.onchange=()=>{
   hint.classList.toggle('flagged',mode.value!=='new')
   hint.textContent=mode.value==='new'?'Skip previously captured URLs. Replacements at the same URL require an update check.':updateWarning
  }
  mode.onchange()
 }
 if(needsKey){
  const balance=$('#resumeCredit'),snapshot=runsData.credit
  if(budget?.unlimitedClassification)balance.min='0'
  if(snapshot)balance.dataset.revision=snapshot.revision
  if(snapshot?.revision){
   balance.value=creditValue(snapshot)
   balance.readOnly=true
   balance.parentNode.insertAdjacentHTML('afterend','<small>Desk estimate. To change it, close this panel and choose Update balance.</small>')
  }else if(tabRef&&credit.ref===tabRef&&credit.day===new Date().toDateString())balance.value=credit.balance||''
 }
 $('#cancelContinue').onclick=()=>drawer.close()
 const button=$('#confirmContinue'),error=$('#resumeError')
 const limits=editors.map(j=>{
  const section=$('[data-limit-run="'+j.id+'"]'),input=section.querySelector('input[type=number]'),remove=section.querySelector('input[type=checkbox]')
  if(remove)remove.onchange=()=>{input.disabled=remove.checked}
  return {job:j,input}
 })
 if(offer)$('#resumeEconomy').onchange=e=>{$('#economyInfo').hidden=!e.target.checked}
 const readModels=resumeModelEditor(jobs,fields)
 if(retries.length){
  button.disabled=true
  $('#confirmRetry').onchange=e=>{button.disabled=!e.target.checked}
 }
 button.onclick=async()=>{
  button.disabled=true
  try{
   // A pausing worker may have changed the batch membership while the dialog was open.
   const fresh=await api('runs')
   if(!button.isConnected||!drawer.open)return
   if(resumeScope(body,fresh).signature!==signature){
    updateRunStatus(fresh)
    error.textContent='The eligible jobs or budget changed. Close this window and check the updated work.'
    return
   }
   const args={...body,...readModels()}
   if(interrupted.length)args.retryDiscovery=Object.fromEntries(interrupted.map(j=>[j.id,j.retryDiscovery]))
   if(resumeSigned)args.resumeSigned=true
   for(const j of downloads){
    const edit={updated:j.updated,mode:$('#resumeMode').value}
    if(strictJobs.includes(j))edit.requireYear=$('#resumeYear').checked
    if(edit.mode!==j.spec.mode||!!edit.requireYear!==!!j.spec.requireYear)
     (args.collectionFilters??={})[j.id]=edit
   }
   for(const {job,input} of limits){
    if(!supportedAgent(fresh)||fresh.sourceAgentPolicy!==runsData.sourceAgentPolicy)throw Error('Collection Desk changed. Refresh before continuing.')
    if(!input.reportValidity())throw Error('Enter a positive whole number or choose to continue without a limit.')
    if(input.disabled||input.value){
     const edit={reviewLimit:input.disabled?0:input.valueAsNumber,reviewSnapshot:job.updated}
     if(single)Object.assign(args,edit)
     else (args.reviewLimits??={})[job.id]=edit
    }
   }
   if(recoveries.some(r=>r.citation))args.confirmCitations=recoveries.filter(r=>r.citation).map(r=>r.id)
   if($('#upgradeAgent')?.checked)args.upgradeAgent=true
   if($('#pauseAfterReview')?.checked)args.pauseAfterReview=recoveries[0].id
   if(offer&&$('#resumeEconomy').checked)args.economy=true
   if(retries.length){
    if(!$('#confirmRetry').checked)throw Error('Confirm the paid retry first.')
    args.retryJobs=retries.map(r=>r.retry)
   }
   if(needsKey){
    const balance=$('#resumeCredit'),key=$('#resumeKey')
    if(!balance.reportValidity()||((replaceKey||!tabRef)&&!key.value.trim()))throw Error('Enter the available credit and a project key.')
    if(balance.dataset.revision)args.creditRevision=Number(balance.dataset.revision)
    const replace=!!$('#saveReplacement')?.checked
    args.restoreKey=replace||!!$('#resumeRestore')?.checked
    if(args.restoreKey&&!key.value.trim()&&!tabRef?.startsWith('mac-'))throw Error('Enter your project key to save it in Mac Keychain.')
    if(args.restoreKey&&key.value.trim()){
     if(keyRef()!==tabRef)throw Error('The saved key changed. Open Continue again.')
     const saved=await postRun({action:'saveMacKey',tabRef,replaceSaved:replace,apiKey:key.value.trim()})
     localStorage.setItem(macRef,saved.tabRef)
     localStorage.removeItem(balanceKey)
     sessionStorage.removeItem(refKey)
     sessionStorage.removeItem(balanceKey)
     Object.assign(args,{tabRef:saved.tabRef})
    }else Object.assign(args,{tabRef,apiKey:key.value.trim()})
    Object.assign(args,{availableCents:Math.round(balance.valueAsNumber*100),allowAPI:true})
    key.value=''
   }
   const result=await postRun(args)
   if(button.isConnected&&drawer.open)drawer.close()
   if(!$('#runForm'))return
   $('#historyBatch').value=String(jobs[0].batch||'')
   $('#historyStatus').value=$('#historyFilter').value=''
   historyLimit=20
   collectionView('work')
   $('#workNotice').textContent=kind.label+' · Continued for '+cityCount(result.changed||jobs.length)+'.'+
     (result.skipped?.length?' '+result.skipped.length+' stayed paused.':'')
   await refreshRuns()
  }catch(e){error.textContent=e.message;button.disabled=false}
 }
}
// Keep setup (including the preview) mounted while inspecting another run.
// Switching views must never submit the form or repeat a paid action.
const deskViewKey='desk.collection.page'
function collectionView(view,scroll=true){
 const results=view==='results',finishing=view==='finish',work=view==='work'
 if(followup&&!finishing){
  followup=null
  $('#finishDesk').replaceChildren()
  formState(false)
 }
 $('#finishDesk').hidden=!finishing
 $('#setupDesk').hidden=results||work
 $('#workDesk').hidden=!work
 $('#showWork').setAttribute('aria-pressed',String(work))
 if(finishing)$('#runForm').hidden=true
 $('#resultsDesk').hidden=!results
 $('#showSetup').setAttribute('aria-pressed',String(!results&&!finishing&&!work))
 $('#showResults').setAttribute('aria-pressed',String(results||finishing))
 sessionStorage.setItem(deskViewKey,finishing?'results':view)
 if(scroll)window.scrollTo(0,0)
}
async function renderRuns(n){
 const d=await api('runs',{catalog:1})
 if(n!==seq)return
 clearInterval(runTimer)
 followup=null
 catalog=d.catalog
 classificationRates=d.classOptions
 selectedCities=new Set(state.city?[state.city]:[])
 screenEl.innerHTML=`<div id="deskNav">
 <div class="deskViews" role="group" aria-label="Collection workspace">
  <button id="showWork" aria-controls="workDesk">Work<span id="liveCount"></span></button>
  <button id="showResults" aria-controls="resultsDesk finishDesk">Results</button>
  <button id="mergeQueue" data-control="mergeQueue">Review</button>
 </div>
 <div class="deskCommands"><button id="toggleCollection" class="secondary"></button>
 <button id="showSetup" aria-controls="setupDesk">+ New collection</button></div>
 </div>
 <section class="opinionBatch" id="liveOpinions" role="status" hidden></section>
 ${d.credit?`<section id="apiCreditPanel" class="panel" aria-label="OpenAI API spending">
 <details><summary>OpenAI API <b id="apiCreditSummary"></b></summary><small id="apiCreditUsage"></small>
 <small>One organization · Excludes Codex, web search providers and spending elsewhere. ${billingLinks}</small></details>
 <button type="button" class="link" id="editApiCredit">Set balance</button></section>`:''}
 <section class="panel runBlock" id="allSchedules"></section>
 <section id="setupDesk">${runForm(d)}
 <section id="finishDesk" hidden></section>
 <div class="runLayout" id="runPreview" hidden></div>
 <p id="runError" role="alert"></p>
 </section>
 <section id="workDesk" hidden>
 <div class="workHeading"><h2>Current work</h2><span id="deskStatus"></span></div>
 <div id="workNotice" role="status"></div>
 <details id="workSettings"><summary>Usage &amp; settings · Parallel limits</summary>
 <p class="sub">Change either limit while jobs run. Lowering a limit lets active steps finish. For more simultaneous classifications, raise both limits.</p>
 <section id="switches" class="panel runStrip">
 <div><strong id="queueCounts"></strong><small id="deskSpace"></small></div>
 <div><h3>Recorded usage</h3><p id="usageTotals" class="runTotals"></p>
 <small>All batches · Reported calls only. API equivalent compares priced Codex tokens at Standard rates. It is not an extra charge. · <a href="https://platform.openai.com/usage" target="_blank" rel="noopener noreferrer">OpenAI usage</a></small></div>
 <div><label class="workerSetting">Parallel municipalities<select id="workerLimit"></select><small>Shared by all batches</small></label>
 <label class="workerSetting" hidden>Parallel classifications<select id="classificationLimit"></select><small>Shared by API and signed-in Codex · One per municipality</small></label></div>
 </section>
 <button class="link" data-control="pauseAll" id="disableCollection">Disable collection</button></details>
 <section id="batchList" aria-label="Current tasks"></section>
 </section>
 <section id="resultsDesk" hidden>
 <section class="panel" id="history"><div class="panelHead"><h2>Results by municipality</h2><button class="link" data-control="console">Terminal</button></div>
 <div class="historySearch">
 <div class="runGrid"><select id="historyBatch" aria-label="Filter by batch"></select>
 <select id="historyStatus" aria-label="Filter by status">${options({'':'All statuses',running:'Running',queued:'Queued',waiting:'Waiting',paused:'Paused',attention:'Needs attention',coverage:'Coverage incomplete or unassessed',unfinished:'Saved files to finish',followup:'Processing saved files',blocked:'Cannot continue',failed:'Failed',finished:'Finished (all)',merge:'Awaiting review',gaps:'Finished with gaps',classified:'Fully classified',stopped:'Stopped',pausing:'Pausing',stopping:'Stopping'},'')}</select></div>
 <input id="historyFilter" type="search" placeholder="Find a city, status or batch #" aria-label="Search run history">
 <div class="row"><button type="button" class="secondary" id="coverageFilter">Coverage incomplete or unassessed</button><small id="historyCount"></small><button class="link" id="clearRunFilters" hidden>Show all runs</button><button class="link" id="repairMatches" hidden>Process saved files</button><button class="link" id="copyMatches" hidden></button></div>
 <div class="row"><button class="link" id="pickResults" hidden></button><button class="link" id="clearResults" hidden>Clear selection</button><button class="link" id="discoverMatches" hidden>Discover and collect selected</button><button class="link" id="outsideMatches" hidden>Search outside municipal sites</button><button class="link" id="changeMatches" hidden></button><small id="resultScope"></small></div></div>
 <details id="pastCosts"><summary>Completed batch costs</summary><div id="historyBudgets"></div></details><div id="runList"></div><button class="secondary" id="moreRuns" hidden>Show 20 more</button></section></section>`
 const f=$('#runForm')
 // Native validation needs the invalid field to be visible, even in a collapsed group.
 f.addEventListener('invalid',e=>{for(let el=e.target.closest('details');el;el=el.parentElement.closest('details'))el.open=true},true)
 setupCities()
 $('#webProvider').onchange=()=>{
  $('#useWeb').checked=$('#preset').value==='outside'
  webCredits('select')
 }
 $('#refreshWeb').onclick=()=>webCredits()
 $('#saveWebKey').onclick=()=>webCredits('save')
 $('#saveBrave').onclick=()=>webCredits('amount')
 $('#showWork').onclick=()=>collectionView('work')
 if(d.credit)$('#editApiCredit').onclick=editCredit
 $('#showSetup').onclick=()=>{
  if(!$('#setupDesk').hidden&&$('#editSettings'))editCollection()
  else collectionView('setup')
 }
 $('#showResults').onclick=()=>collectionView('results')
 const previousView=sessionStorage.getItem(deskViewKey)
 collectionView(draft||state.city?'setup':previousView||(d.runs.some(openJob)?'work':'setup'),false)
 workerControls(d)
 historyLimit=20
 $('#historyStatus').add(new Option('No documents reviewed','unreviewed'))
 $('#historyStatus').add(new Option('No new documents stored','empty'))
 $('#historyStatus').add(new Option('Deleted results','deleted'))
 pickedResults.clear()
 $('#runList').onchange=e=>{
  const id=Number(e.target.dataset.resultPick)
  if(!id)return
  if(e.target.checked)pickedResults.add(id);else pickedResults.delete(id)
  renderHistory()
  $('#runList [data-result-pick="'+id+'"]')?.focus({preventScroll:true})
 }
 $('#pickResults').onclick=()=>{
  for(const j of historyMatches())if(!openJob(j))pickedResults.add(j.id)
  renderHistory()
 }
 $('#clearResults').onclick=()=>{pickedResults.clear();renderHistory()}
 $('#discoverMatches').onclick=()=>prepareDiscovery('municipal')
 $('#outsideMatches').onclick=()=>prepareDiscovery('outside')
 function prepareDiscovery(goal){
  const jobs=historyMatches().filter(j=>pickedResults.has(j.id)&&finishedBuild(j))
  if(!jobs.length)return
  const cities=new Set(jobs.map(j=>j.city))
  if(!confirm((goal==='municipal'?'Prepare discovery and download for ':'Prepare an outside web search for ')+cityCount(cities.size)+'? This replaces the form settings. Review years, filters and costs before starting.'))return
  f.reset()
  selectedCities=cities
  $('#runCity').value=''
  $('#cityFilter').value='selected'
  if(jobs.every(j=>j.spec.start===jobs[0].spec.start&&j.spec.end===jobs[0].spec.end)){
   f.elements.start.value=jobs[0].spec.start
   f.elements.end.value=jobs[0].spec.end
  }
  databaseDefaults(f,goal)
  formState()
  collectionView('setup')
 }
 $('#changeMatches').onclick=()=>changeResults(historyMatches().filter(j=>pickedResults.has(j.id)&&!openJob(j)),$('#historyStatus').value==='deleted').catch(report)
 $('#historyFilter').oninput=$('#historyStatus').onchange=$('#historyBatch').onchange=filterHistory
 $('#coverageFilter').onclick=()=>{
  const status=$('#historyStatus')
  status.value=status.value==='coverage'?'':'coverage'
  filterHistory()
 }
 $('#clearRunFilters').onclick=()=>{
  $('#historyBatch').value=$('#historyStatus').value=$('#historyFilter').value=''
  filterHistory()
 }
 $('#moreRuns').onclick=()=>{historyLimit+=20;renderHistory()}
 $('#repairMatches').onclick=()=>reprocess(historyMatches(),'batch:'+$('#historyBatch').value)
 $('#copyMatches').onclick=()=>{
  const jobs=historyMatches()
  if(!jobs.length||!$('#historyBatch').value||jobs.some(j=>j.spec.history))return
  if(!confirm('Replace the form with settings for '+jobs.length+' matching municipalities from batch #'+jobs[0].batch+'? You can preview before starting a new run. Existing runs stay unchanged.'))return
  selectedCities=new Set(jobs.map(j=>j.city))
  $('#runCity').value=''
  $('#cityFilter').value='selected'
  const homepages=jobs.length>1&&jobs.every(j=>j.spec.seed&&j.spec.seed===catalog[j.city]?.home)
  useSettings(jobs[0].spec,homepages)
  collectionView('setup')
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
 for(const button of f.querySelectorAll('[data-goal]'))button.onclick=()=>{
  databaseDefaults(f,button.dataset.goal)
  formState()
 }
 databaseDefaults(f,'build',d)
 updateRunStatus(d)
 formState(false)
 $('#resetSettings').onclick=e=>{
  e.preventDefault()
  f.reset()
  databaseDefaults(f)
 }
 f.onreset=()=>queueMicrotask(()=>{if(f.isConnected){
  $('#removeConfig').disabled=!$('#savedConfigs').value
  paintCities();formState()
 }})
 f.oninput=e=>{if(e.target.id!=='preset'&&!e.target.closest('#citySelector'))formState()}
 f.onchange=e=>{
  if(e.target.closest('#citySelector'))return
  const k=e.target.id
  if(k==='preset'){
   if((!$('#exploreHelp').hidden||$('#useWeb').closest('label').hidden)&&!['explore','outside'].includes(e.target.value)){
    $('#useWeb').checked=false
    $('#planner').value=''
    $('#eachHome').checked=f.elements.broad.checked=false
    paintCities()
   }
   if(Object.hasOwn(goals,e.target.value)||e.target.value==='explore')databaseDefaults(f,e.target.value)
   else if(!$('#buildHelp').hidden){
    $('#classificationWorkflow').value='legacy'
    $('#classificationWorkflowArchive').value='manual'
    if($('#classificationWorkflowOcr'))$('#classificationWorkflowOcr').checked=false
    if($('#classificationWorkflowPaidOcr'))$('#classificationWorkflowPaidOcr').checked=false
   }
   $('#stagePicker').open=e.target.value==='custom'
   if(e.target.value==='custom')$('#moreSettings').open=true
  }
  if(k==='preset'&&stageSets[e.target.value]){
   for(const el of f.querySelectorAll('[name=lanes]'))el.checked=stageSets[e.target.value].includes(el.value)
  }
  if(e.target.name==='lanes'){
   $('#preset').value='custom'
   const checked=k=>f.querySelector('[name=lanes][value="'+k+'"]')
   if(checked('file').checked&&checked('classify').checked&&!checked('process').checked){
    if(e.target.value==='process')checked('classify').checked=false
    else checked('process').checked=true
   }
  }
  if(k==='reviewBeforeMerge')localStorage.setItem('desk.merge.hold',e.target.checked?'1':'0')
  if(k==='classModel'||k==='classEffort'){
   localStorage.setItem('desk.review.providerModel',$('#classModel').value)
   localStorage.setItem('desk.review.effort',$('#classEffort').value)
  }
  if(k==='planner'&&e.target.value==='codex')loadModels()
  if(k==='runModel')renderModels(e.target.value,$('#preset').value==='outside'?'low':'')
  formState()
 }
 agentPicker($('#classAccess'),$('#classModel'),classificationRates)
 $('#checkCodex').onclick=()=>{formState();loadModels($('#runModel').value,$('#preset').value==='outside'?'low':$('#runEffort').value)}
 f.onsubmit=async e=>{
  e.preventDefault()
  $('#error').hidden=true
  try{
   if(f.hidden||$('#previewRun').disabled)return
   formState()
   const spec=runSpec(), key=JSON.stringify(spec)
   $('#previewRun').disabled=true
   $('#previewRun').textContent='Checking local records…'
   const r=await previewFunding(spec)
   if(!f.isConnected||followup||key!==JSON.stringify(runSpec()))return
   previewInput=key
   previewKey=JSON.stringify(spec)
   previewResult(r,spec)
  }catch(e){
   if(f.isConnected){$('#runError').textContent=e.message;$('#runError').scrollIntoView({block:'nearest'})}
  }finally{if(f.isConnected)paintCities()}
 }
 if(state.filter==='trigger'&&overviewTrigger){
  const spec=overviewTrigger
  overviewTrigger=null
  state.filter=''
  collectionView('setup',false)
  f.elements.mode.value=spec.mode
  f.elements.workflow.value='calendar'
  $('#firstStart').value=localInput(spec.startAt)
  f.elements.runCount.value=spec.passes
  f.elements.spacing.value=spec.minutes
  formState(false)
 }else if(draft&&draft.city===state.city){
  const preview=draft.previewRemaining
  useSettings(draft);draft=null
  if(preview)queueMicrotask(()=>{if(f.isConnected)f.requestSubmit()})
 }
 else if(!state.city){
  const saved=JSON.parse(sessionStorage.getItem(draftKey)||'null')
  if(saved?.spec?.classModel&&!saved.classifierVersion){
   Object.assign(saved.spec,{classModel:'codex',classEffort:'high',economy:false})
   if(saved.spec.provider!=='responses')Object.assign(saved.spec,{budgetCents:0,grantUntil:''})
   saved.preview=false
  }
  if(saved?.preset==='discover'&&saved.spec.lanes?.includes('file'))saved.preset='municipal'
  if(saved?.spec.history){
   // A legacy history draft is never allowed to turn into a fresh download.
   sessionStorage.removeItem(draftKey)
   restoreFollowup(saved)
  }else if(saved&&saved.cities.every(city=>catalog[city])){
   selectedCities=new Set(saved.cities)
   useSettings(saved.spec,saved.homepages,true)
   if(Object.hasOwn(goals,saved.preset)&&$('#preset option[value="build"]')){
    $('#preset').value=saved.preset
    if(saved.spec.agentReview){
     $('#classificationWorkflowArchive').value=saved.spec.archiveMode||'manual'
     if(saved.spec.paidOcr&&$('#classificationWorkflowScanCoverage')){
      $('#classificationWorkflowPaidOcr').checked=true
      $('#classificationWorkflowScanCoverage').value=saved.spec.ocrMode
     }
    }
    formState(false)
   }else if(!Object.hasOwn(goals,saved.preset))$('#preset').value=saved.preset==='all'&&!saved.spec.classModel?'custom':saved.preset||'custom'
   queueMicrotask(()=>{
    if(f.isConnected&&saved.preview&&$('#planner').value!=='codex')f.requestSubmit()
   })
  }
 }
 const coverageBatch=new URLSearchParams(location.search).get('coverageBatch')
 if(coverageBatch&&Array.from($('#historyBatch').options).some(option=>option.value===coverageBatch)){
  $('#historyBatch').value=coverageBatch
  $('#historyStatus').value='coverage'
  filterHistory()
  collectionView('results',false)
 }
 runTimer=setInterval(()=>{
  if(state.view!=='runs')return clearInterval(runTimer)
  pollRuns()
 },2000)
}
// A follow-up is bound to a saved run or batch. Never borrow a search, date
// filter, seed or unrelated city from the new-collection form.
function followupSpec(){
 const {form,origin}=followup
 const cities=Array.from(form.querySelectorAll('[name=target]:checked'),el=>el.value)
 const limit=$('#finishDocuments')
 const spec={history:origin,workflow:limit.value?'quick':'complete',...(limit.value?{documents:limit.valueAsNumber}:{}),lanes:['process','classify','store'],
  sectional:true,completeArchive:true,undated:true,articles:true,start:2020,end:currentYear+1,
  classModel:$('#finishModel').value,classEffort:$('#finishEffort').value,economy:$('#finishEconomy').checked,
  reviewBeforeMerge:$('#finishHold').checked,budgetCents:Math.round($('#finishBudget').valueAsNumber*100),
  grantUntil:$('#finishUntil').value}
 applyFields(spec,$('#finishWorkflow'))
 if(spec.agentReview&&$('#finishArchiveOnly')?.checked)spec.archiveOnly=true
 if(codexClass(spec.classModel)&&!spec.paidOcr)Object.assign(spec,{economy:false,budgetCents:0,grantUntil:''})
 if(!paidExtras(spec))spec.budgetCents=0
 return {spec,cities,homepages:false}
}
function resetFollowup(){
 followup.version++
 previewKey=''
 readyCities=[]
 $('#runError').textContent=''
 $('#finishEstimate').textContent='Refresh the free preview to check these settings.'
 $('#finishPayment').replaceChildren()
 $('#finishRefresh').hidden=false
 $('#finishRefresh').disabled=!followup.form.querySelector('[name=target]:checked')
 if($('#finishRefresh').disabled)$('#finishEstimate').textContent='Choose at least one municipality from this batch.'
}
async function checkFollowup(){
 const request=followup
 resetFollowup()
 const version=request.version,selection=followupSpec()
 if(!selection.cities.length)return
 if(!request.form.checkValidity()){
  $('#finishOptions').open=true
  request.form.reportValidity()
  return
 }
 const pending=()=>request===followup&&request.form.isConnected&&request.version===version
 const summary=$('#finishEstimate')
 summary.textContent='Checking saved files locally…'
 $('#finishRefresh').disabled=true
 try{
  const rawKey=JSON.stringify(selection)
  const r=await previewFunding(selection)
  if(!pending())return
  const {counts,rows}=r
  const available=counts.process+counts.classify+counts.store
  const ready=rows.filter(x=>!x.skip)
  const incomplete=request.jobs.filter(j=>ready.some(x=>x.city===j.city)).reduce((sum,j)=>sum+unfinishedFiles(j),0)
  const largest=Math.max(0,...ready.map(x=>x.largest||0))
  const topicCount=ready.reduce((n,row)=>n+(row.topicCount||0),0)
  const topicEstimate=ready.reduce((n,row)=>n+(row.topicEstimate||0),0)
  const deferred=ready.reduce((n,row)=>n+(row.deferred||0),0)
  const missing=Math.max(0,incomplete-available-deferred)
  const skipped=rows.filter(x=>x.skip)
  summary.innerHTML=`<h3>${fmt(available)} ${available===1?'file':'files'} ready to continue</h3>
   ${deferred?'<small>'+fmt(deferred)+' more eligible files left for later by your limit.</small>':''}
   <details><summary>See processing steps</summary><div class="nextSteps">${[['process','Extract text & tables'],['classify','Classify or fill missing fields'],['store','Retry database import']].map(([k,label])=>'<div class="row estimate"><span>'+label+'</span><b>'+fmt(counts[k])+'</b></div>').join('')}</div>
   <small>Each file appears once, under its next step. Later steps run automatically for eligible files.</small></details>
   ${missing?'<p class="finishWarning">'+fmt(missing)+(missing===1?' incomplete file has':' incomplete files have')+' no automatic step available. Check Documents or Issues for the cause.</p>':''}
   ${skipped.map(x=>'<p>'+esc(x.city)+' · '+esc(x.skip)+'</p>'+exclusionDetails(x)).join('')}
   ${topicCount?'<small>Topics only · '+fmt(topicCount)+' files · ~$'+topicEstimate.toFixed(2)+' if readings agree. Other files and extra checks cost more.</small>':''}
   ${largest>selection.spec.budgetCents?'<p class="finishWarning">Some work may pause. The largest starting reservation is $'+(largest/100).toFixed(2)+'. Your limit is $'+(selection.spec.budgetCents/100).toFixed(2)+'. Only token usage is charged.</p>':''}
   ${rows.some(x=>x.unreadable)?'<p>Some originals need inspection before the desk can calculate their reservation.</p>':''}
   ${r.sample.length?'<details><summary>Example files</summary>'+r.sample.map(x=>'<small dir="auto">'+esc(x.city+' · '+documentName(x))+'</small>').join('')+'</details>':''}`
  if(!available){
   $('#finishPayment').innerHTML='<div class="panel runBlock"><h2>No automatic work available</h2><p>Check Documents and Issues for the original files and any problems.</p></div>'
   return
  }
  previewInput=rawKey
  previewKey=JSON.stringify(selection)
  readyCities=ready.map(x=>x.city)
  overBudget=r.reserve>selection.spec.budgetCents
  $('#finishPayment').innerHTML=launchPanel(r,selection)
  if($('#grantKey'))attachCredit(previewKey,r.reserve)
  $('#finishRefresh').hidden=true
  updateRunStatus(runsData)
 }catch(e){
  if(pending()){$('#finishOptions').open=true;summary.textContent=e.message}
 }finally{
  if(pending())$('#finishRefresh').disabled=false
 }
}
function reprocess(jobs,origin,defaults={}){
 const targets=followupTargets(jobs)
 if(!targets.length){
  const linked=jobs.map(currentFollowup).find(Boolean)
  if(linked)return commandRun('focusFollowup',linked.id)
  return report(Error('No incomplete files in this selection. Check Results.'))
 }
 const existing=jobs.filter(j=>unfinishedFiles(j)&&!targets.includes(j))
 const previous=targets[0].spec
 const hold=$('#reviewBeforeMerge').checked||defaults.reviewBeforeMerge||targets.some(j=>j.spec.reviewBeforeMerge)
 // Drop any previous authorization screen. The ordinary setup and its tab draft stay intact.
 const y=window.scrollY,back=$('#workDesk').hidden?'results':'work'
 formState(false)
 collectionView('finish',false)
 $('#finishDesk').innerHTML=`<div class="finishHeading"><button class="link" id="finishBack">← Back to ${back}</button>
  <h2>Process saved files · ${esc(sourceName(origin))}</h2></div>
 <div class="runLayout">
 <form id="finishForm" class="panel runBlock">
 <fieldset><legend>${targets.length===1?esc(targets[0].city):'Municipalities in this batch'}</legend>
 <p>Uses incomplete files already on disk. The original collection stays unchanged.</p>
 ${targets.length>1?'<details id="finishSelection"><summary id="finishCount"></summary><div class="previewRows">':''}
 ${targets.map(j=>`<label class="choice" ${targets.length===1?'hidden':''}><input type="checkbox" name="target" value="${esc(j.city)}" checked>${esc(j.city)} · ${fmt(unfinishedFiles(j))} incomplete</label>`).join('')}
 ${targets.length>1?'</div></details>':''}
 ${existing.length?'<small>Already assigned to saved-file processing · '+existing.map(j=>esc(j.city)+' #'+currentFollowup(j).id).join(', ')+'</small>':''}
 <div id="finishEstimate" role="status"></div>
 <details id="finishOptions"><summary>Advanced · File limit, model &amp; budget</summary>
 ${fieldChoice('finishWorkflow')}
 ${separateArchive()?'<label class="choice" hidden><input type="checkbox" id="finishArchiveOnly"> Update incomplete archive records only<small>Leave unchecked to process only files outside the archive.</small></label>':''}
 <small id="finishAgentHelp" hidden>${supervisedHelp}</small>
 <label>Documents per municipality<input id="finishDocuments" type="number" min="1" max="10000" step="1" placeholder="All eligible files"></label>
 <small>Leave blank for all. Each file counts once through all processing steps.</small>
 <div class="runGrid"><label>Classification model<select id="finishModel">${$('#classModel').innerHTML}</select></label>
 <label>Reasoning<select id="finishEffort">${$('#classEffort').innerHTML}</select></label></div>
 <button type="button" class="link" id="finishAccess">Load Codex models</button>
 <label class="choice"><input type="checkbox" id="finishEconomy" checked> Economy · Reserve one section at a time</label>
 <div class="runGrid"><label>New batch limit (USD)<input type="number" id="finishBudget" required min="0.01" step="0.01" max="100000"></label>
 <label>Stop API for this batch (optional, Israel time)<input type="datetime-local" id="finishUntil"></label></div></details>
 <label class="choice"><input type="checkbox" id="finishHold" ${hold?'checked':''}> Review before database import</label>
 <button type="submit" class="secondary" id="finishRefresh">Refresh free preview</button></fieldset>
 </form><div id="finishPayment"></div></div>`
 const form=$('#finishForm')
 followup={form,origin,jobs:targets,version:0}
 if(defaults.workflow==='quick')$('#finishDocuments').value=defaults.documents
 restoreWorkflow($('#finishWorkflow'),defaults)
 if(!defaults.workflow&&runsData?.codexFallback&&supportedAgent(runsData)){
  $('#finishWorkflow').value='agent'
  $('#finishWorkflowProvider').value=defaultAgentProvider(runsData)
  if($('#finishWorkflowOcr'))$('#finishWorkflowOcr').checked=true
 }
 $('#finishModel').innerHTML=classifierOptions(classificationRates,defaults.fieldReview?$('#classModel').value:defaults.classModel||$('#classModel').value)
 agentPicker($('#finishAccess'),$('#finishModel'),classificationRates)
 $('#finishEconomy').checked=defaults.economy??$('#economy').checked
 $('#finishEffort').value=defaults.classEffort||$('#classEffort').value
 $('#finishUntil').value=cutoffInput(defaults.grantUntil||$('#grantUntil').value||previous.grantUntil)
 $('#finishBudget').value=defaults.budgetCents?defaults.budgetCents/100:$('#apiBudget').value||10
 const updateCount=()=>{
  const verified=$('#finishWorkflow').value!=='legacy'
  $('#finishAgentHelp').hidden=$('#finishWorkflow').value!=='agent'
  if($('#finishArchiveOnly'))$('#finishArchiveOnly').closest('label').hidden=$('#finishAgentHelp').hidden
  const signed=signedWorkflow($('#finishWorkflow'))||!verified&&codexClass($('#finishModel').value)
  $('#finishAgentHelp').textContent=supervisedHelp+(signed?' '+agentAccountNote:'')
  $('#finishModel').closest('.runGrid').hidden=$('#finishAccess').hidden=verified
  $('#finishHold').closest('label').hidden=$('#finishWorkflow').value==='agent'
  $('#finishHold').disabled=verified
  if(verified)$('#finishHold').checked=true
  classReasoning($('#finishModel'),$('#finishEffort'))
  $('#finishEconomy').closest('label').hidden=verified||!!signed
  const hideAPI=!!signed&&!hybridScan($('#finishWorkflow'))
  $('#finishBudget').closest('.runGrid').hidden=hideAPI
  $('#finishBudget').closest('label').hidden=!hybridScan($('#finishWorkflow'))
  $('#finishBudget').disabled=$('#finishUntil').disabled=hideAPI
  if($('#finishCount'))$('#finishCount').textContent=form.querySelectorAll('[name=target]:checked').length+' of '+targets.length+' municipalities selected'
 }
 updateCount()
 form.oninput=e=>{
  if(e.target.id==='finishArchiveOnly')$('#finishWorkflowArchive').value=e.target.checked?'manual':defaults.archiveMode||(matchedReaders(runsData)?'eligible':'manual')
  updateCount();resetFollowup()
 }
 form.onsubmit=e=>{e.preventDefault();checkFollowup()}
 $('#finishBack').onclick=()=>{collectionView(back,false);window.scrollTo(0,y)}
 window.scrollTo(0,0)
 return checkFollowup()
}
async function changeResults(jobs,restore){
 if(!jobs.length)return
 const target=jobs.length===1?jobs[0].city+' #'+jobs[0].id:jobs.length+' selected runs across all pages'
 if(!restore&&!confirm('Delete '+target+' from Results? Files, reviews, archive records and API usage stay saved. You can restore the rows under Deleted results.'))return
 const button=$('#changeMatches')
 if(button.disabled)return
 button.disabled=true
 try{
  for(let start=0;start<jobs.length;start+=500){
   const ids=jobs.slice(start,start+500).map(j=>j.id)
   await postRun({action:restore?'restoreResults':'deleteResults',ids})
   for(const id of ids)pickedResults.delete(id)
  }
 }finally{
  button.disabled=false
  await refreshRuns()
 }
}
async function commandRun(action,id,batch){
 const job=runsData.runs.find(j=>j.id===id)
 const body={action,id,city:job?.city}
 let reservation=0,launch
 try{
  $('#error').hidden=true
  if($('#workNotice'))$('#workNotice').textContent=''
  if(action==='costs'){
   if(batch)return showCosts([...batchRows(batch),...(runsData.groups.find(g=>g.batch===batch)?.extraCosts||[])])
   return showCosts([job||(await api('runs',{id})).runs[0]],{id})
  }
  if(action==='increaseLimit')return increaseLimit(job)
  if(action==='deleteWork'){
   const rows=(batch?batchRows(batch):[job]).filter(j=>j&&(openJob(j)||j.restorable))
   if(!rows.length)throw Error('Refresh Current work before deleting.')
   const target=batch?'group #'+batch+' ('+cityCount(rows.length)+')':job.city+' #'+id
   if(!confirm('Delete '+target+' from Current work? This permanently stops the selected work. Requests already sent may still be billed. Saved files, reviews, archive records and usage stay intact. You can restore the history in Results → Deleted results.'))return
   const targets=Object.fromEntries(rows.map(j=>[j.id,['queued','waiting','running'].includes(j.status)?'active':j.status]))
   await postRun({...(batch?{batch}:{id,city:job.city}),action,targets,confirm:true})
   await refreshRuns()
   if($('#workNotice'))$('#workNotice').textContent='Deleted '+target+'. Any running step will stop before the row moves to Deleted results.'
   return
  }
  if(action==='deleteResults'||action==='restoreResults'){
   const restore=action==='restoreResults'
   const row=restore?runsData.deletedResults.find(j=>j.id===id):job
   if(!row||openJob(row))throw Error('Refresh Results and select an ended run.')
   return await changeResults([row],restore)
  }
  if(action==='cities'||action==='attention'){
   collectionView('results',false)
   $('#historyBatch').value=String(batch)
   $('#historyFilter').value=''
   $('#historyStatus').value=action==='attention'?'blocked':''
   filterHistory()
   if(action==='attention')$('#runList').querySelectorAll('details[data-run]').forEach(el=>el.open=true)
   window.scrollTo(0,0)
   return
  }
  if(action==='focusFollowup'){
   collectionView('results',false)
   $('#historyBatch').value=String(job.batch||'')
   $('#historyStatus').value=''
   $('#historyFilter').value=job.city
   filterHistory()
   const details=$('#runList details[data-run="'+id+'"]')
   if(details)details.open=true
   window.scrollTo(0,0)
   return
  }
  if(action==='heldReviews')return await openMergeList(id,'held')
  if(action==='skippedReviews')return await openMergeList(id||0,'skipped')
  if(action==='mergeQueue')return await openMergeList(id||0)
  if(action==='storageQueue')return await openMergeList(id||0,'storage')
  if(action==='reprocess')return reprocess(batch?batchRows(batch):[job],batch?'batch:'+batch:'run:'+id)
  if(action==='budget')return editBudget(batch)
  if(action==='restore'){
   const ids=runsData.groups.find(g=>g.batch===batch)?.restoreIds
   if(!ids?.length||!confirm('Restore '+ids.length+' failed runs in batch #'+batch+' to paused? This keeps completed work and history. No collection or API call starts until you choose to continue.'))return
   await postRun({action,batch,ids})
   await refreshRuns()
   return
  }
  if(action==='files')return await runFiles(job)
  if(action==='publishers')return await publisherReport(id)
  if(action==='finalResults')return await finalResults(job||(await api('runs',{id})).runs[0])
  if(action==='console')return showConsole(id||0,batch||0)
  if(action==='resume')return confirmContinue(batch?{action,batch}:body)
  if(batch){
   const effect=action==='stop'?'This permanently ends all active and paused runs in this batch. Files, records and history stay saved.':'You can continue later. Requests already sent may still be billed.'
   if(!confirm(human(action)+' batch #'+batch+'? '+effect))return
   await postRun({action,batch})
   await refreshRuns()
   return
  }
  if(action==='detail'){
   const j=(await api('runs',{id})).runs[0]
   openDialog('Run #'+id,'<h2>'+esc(j.city)+'</h2>'+line('Status',outcomeTitle(j))+line('Mode',modeLabel(j.spec))+
    (j.agentTokens?.inputs!=null?line('Codex usage',classificationTokens(j)):'')+
    (j.input_tokens!=null?line('API usage',apiTokens(j)):'')+'<p>'+esc(j.message)+'</p>'+sub('Collection settings',j.spec)+(j.plan?sub('Search plan',j.plan):'')+
    '<h3>Completed operations</h3>'+Object.entries(j.counts).map(([k,v])=>line(stages[k]||'Planning',v)).join('')+
    line('Unchanged responses',j.results.unchanged)+line('Duplicate files',j.results.duplicates)+
    '<h3>Recent activity</h3>'+j.steps.map(t=>'<details><summary>'+esc(t.lane==='codex'?'Planning':human(t.lane))+' · '+esc(t.status)+' · '+date(t.at)+'</summary><p dir="auto">'+esc(t.label)+'</p>'+
      (t.ref?'<button class="link" data-detail="'+(['register','file'].includes(t.lane)?'source':'item')+'" data-id="'+t.ref+'">Open #'+t.ref+'</button>':'')+
      '<pre>'+esc(JSON.stringify(JSON.parse(t.detail),null,2))+'</pre></details>').join('')+
      '<div class="flex"><button class="secondary" data-view="issues" data-city="'+esc(j.city)+'">Issues</button><button class="secondary" data-view="documents" data-city="'+esc(j.city)+'">Documents</button></div>')
   return
  }
  if(action==='catchUp'){
   draft={...job.spec,finishSaved:true,previewRemaining:true}
   go('runs','',job.city)
   return
  }
  if(action==='copy'){
   if(!job.spec.history){draft=job.spec;go('runs','',job.city)}
   return
  }
  if(action==='enable'){
   if(!confirm('Release the current collection pause ('+runsData.markers.join(', ')+')? This also enables manual archive commands. No job will start until you start or continue it.'))return
   body.key=runsData.key
  }
  if(action==='pauseAll'&&!confirm('Pause all collection runs and the command-line municipal collector?'))return
  if(action==='stop'&&!confirm('Permanently end run #'+id+' for '+job.city+'? Files, database records and history stay saved. Choose Pause to continue later.'))return
  if(action==='start'){
   if(!$('#startRun')||$('#startRun').disabled)return
   const count=readyCities.length
   if(!count||!previewKey||previewInput!==JSON.stringify(followup?followupSpec():runSpec()))throw Error('Preview the current settings first.')
   const selection=JSON.parse(previewKey),s=selection.spec
   const startOnCodex=!!s.codexFallback&&!!$('#fundingNotice')
   const store=s.lanes.includes('store')||!!s.classModel,api=usesAPI(s)&&!startOnCodex
   if(startOnCodex)body.startOnCodex=true
   if(s.codexFallback&&s.provider==='responses')body.allowSearchFallback=true
   Object.assign(body,{...selection,checkPending:!!$('#checkFuturePending')?.checked,sampleArchive:!!$('#checkFuturePending')?.checked,cities:readyCities,allowStore:store&&!s.reviewBeforeMerge,shareOriginals:!!s.classModel,allowCodex:!!$('#checkFuturePending')?.checked||!!s.codexFallback||!!codexClass(s.classModel)||!!s.model&&s.provider!=='responses'})
   if(archivePolicy(s)){
    if(!$('#archiveConsent')?.checked)throw Error('Confirm automatic archive approval or choose Manual.')
    body.authorizeArchive=s.archiveMode
   }
   if($('#nonBidderConsent')?.checked)body.confirmNonBidder=true
   if(s.webProvider)body.allowSearch=s.webProvider
   if(s.publisherNetwork)body.allowPublishers=true
   if(s.paidOcr)body.allowPaidOcr=true
   if(s.excerpt)body.allowExcerpt=true
   if(api){
    body.restoreKey=!!$('#restoreStart')?.checked
    const balance=$('#grantBalance')
    reservation=Number(balance.dataset.reserve)
    if(balance.dataset.revision)body.creditRevision=Number(balance.dataset.revision)
    const key=$('#grantKey'),ref=key.dataset.ref,verified=$('#grantVerified')
    if(verified.disabled)throw Error('Checking the saved key. Try Start again in a moment.')
    if(body.creditRevision!==runsData.credit?.revision)throw Error('API balance changed. Reopen the preview before starting.')
    if(!ref&&!key.value.trim()){
     key.focus()
     throw Error('Enter the project key or connect a saved key.')
    }
    if(!balance.value||!balance.reportValidity()||Math.round(balance.valueAsNumber*100)<reservation){
     balance.focus()
     throw Error('Check the minimum to start and update your API balance.')
    }
    const saved=creditDetails()
    if(ref&&ref!==keyRef())throw Error('The saved key changed. Preview again to reconnect.')
    if(ref&&saved.ref===ref&&(!balance.readOnly&&!sameBalance(balance,saved.balance)||saved.until!==s.grantUntil))
     throw Error('The saved balance or expiry changed in another preview. Preview again to load it.')
    if(!verified.checked||ref&&(saved.ref!==ref||saved.day!==new Date().toDateString()||!saved.confirmed)){
     verified.checked=false
     verified.focus()
     const message='Confirm the balance and expiry using the checkbox above '+(followup?'Start processing.':'Start collection.')
     $('#creditHint').textContent=message
     throw Error(message)
    }
    Object.assign(body,{allowAPI:true,allowExcerpt:s.excerpt,tabRef:$('#grantKey').dataset.ref||'',apiKey:$('#grantKey').value.trim(),availableCents:Math.round(balance.valueAsNumber*100)})
   }
   // Keep the final cost and write decision explicit, even for a saved configuration.
   const confirmation=[
    $('#fundingNotice')?.textContent,
    s.workflow==='calendar'?'Schedule '+count+' municipalities? '+repeatSummary(s):
    followup?'Start processing saved files for '+count+' '+(count===1?'municipality':'municipalities')+' from '+sourceName(s.history)+'? Saved files only.':'Start '+count+' of '+selection.cities.length+' municipalities? '+modeLabel(s)+'.',
    s.workflow!=='calendar'&&repeatPolicy(s)?repeatSummary(s):'',
    repeatPolicy(s)?'Future runs use these permissions without another confirmation. Pause or stop them in Work.':'',
    api&&paidClass(s)?classificationSpend:'',
    api&&paidExtras(s)?'Search and paid OCR limit $'+(s.budgetCents/100).toFixed(2)+'.':'',
    startOnCodex?'Use signed-in Codex now. The OpenAI API stays off until connected in Funding.':s.paidOcr?scanSummary(s):'',
    s.codexFallback&&!startOnCodex?fallbackNote:'',
    body.allowSearchFallback?'If the API is unavailable, Codex Sol Low can plan search. Optional API follow-up is skipped.':'',
    s.backgroundReview&&!startOnCodex?backgroundNote:'',
    s.webProvider?webNotice(s,count):'',
    s.classModel?'Send public originals and extracted text to '+classificationName(s)+'.':'',
    s.economy?economyText(s.classModel):'',
    s.provider==='responses'?'Up to '+count*(s.explore?runsData.explorationRounds:s.investigator?2:1)+' search calls.'+(s.excerpt?' Send one public excerpt per city.':''):'',
    codexClass(s.classModel)?'Classification and review use signed-in Codex and never switch to API billing.':'',
    s.model&&s.provider!=='responses'?'Up to '+count*(s.explore?runsData.explorationRounds:s.workflow==='complete'&&s.lanes.includes('register')&&s.lanes.includes('file')&&!s.onlySeed?1+(runsData.explorationRounds||0):1)+' Codex turns with '+s.model+' using your Codex allowance.':'',
    archivePolicy(s)?archivePolicy(s):s.reviewBeforeMerge?'Results wait for your approval.':store?'Passing results go straight to the main database.':'Archive writes are off.'
   ]
   if(!confirm(confirmation.filter(Boolean).join('\n')))return
   launch=$('#startRun')
   launch.dataset.pending='1'
   launch.disabled=true
   if(followup)followup.form.querySelector('fieldset').disabled=true
   else $('#editSettings').disabled=$('#backToSettings').disabled=true
   launch.textContent=s.workflow==='calendar'?'Saving schedule…':followup?'Starting processing…':'Starting collection…'
   if($('#grantKey'))$('#grantKey').value=''
  }
  const result=await postRun(body)
  if(reservation&&!runsData.credit)deductCredit(reservation,body.availableCents,body.tabRef)
  if(action==='start'&&$('#runForm')){
   if(!followup)formState()
   collectionView('work')
   $('#workNotice').textContent=''
   $('#historyBatch').value=$('#historyStatus').value=$('#historyFilter').value=''
   historyLimit=20
  }
  await refreshRuns()
  if(action==='start'&&$('#historyBatch')&&result.batch){
   $('#historyBatch').value=String(result.batch)
   filterHistory()
   if(!batchRows(result.batch).some(openJob))collectionView('results')
   else $('#workNotice').textContent=body.spec.workflow==='calendar'?'Scheduled for '+scheduleDate(body.spec.startAt)+'.':
    'Started '+(body.spec.history?'processing saved files':'collection')+' for '+cityCount(body.cities.length)+'.'
  }
 }catch(e){
  report(e)
  if($('#runError'))$('#runError').textContent=e.message
  if(launch?.isConnected){
   delete launch.dataset.pending
   if(followup)followup.form.querySelector('fieldset').disabled=false
   else $('#editSettings').disabled=$('#backToSettings').disabled=false
   launch.textContent=startCaption()
   updateRunStatus(runsData)
  }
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

function showConsole(run,batch=0){
 openDialog('Collection terminal'+(batch?' · Batch #'+batch:run?' · #'+run:' · All runs'),
  '<div class="flex"><button class="secondary" id="older">Older</button><button class="secondary" id="newer">Newer</button>'+
  '<button class="secondary" id="follow">Pause display</button><button class="link" id="native">Open Mac Terminal · All runs</button></div>'+
  '<p id="consoleStatus">Live · Read only</p><pre id="stream" tabindex="0"></pre>'+
  '<small>Settings, model messages, operations and results. Files appear as references. Closing this window leaves collection running.</small>')
 const stream=$('#stream'),status=$('#consoleStatus'),follow=$('#follow')
 let lines=[],live=true,busy=false
 function describe(){
  status.textContent=(live?'Live':'Display paused')+' · '+lines.length+' events in view'
 }
 function paint(){
  follow.textContent=live?'Pause display':'Follow live'
  describe()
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
   if(!rows.length&&lines.length){if(live)describe();else status.textContent='No more events in this direction';return}
   lines=which==='poll'?[...lines,...rows].slice(-150):rows
   paint()
   if(which==='poll'&&rows.length===50)setTimeout(()=>{if(live)read('poll')},50)
  }catch(e){status.textContent=live?'Terminal disconnected. Retrying…':e.message}finally{busy=false}
 }
 $('#older').onclick=()=>{live=false;paint();read('older')}
 $('#newer').onclick=()=>{live=false;paint();read('newer')}
 follow.onclick=()=>{live=!live;paint();if(live)read('latest')}
 $('#native').onclick=async()=>{try{await postRun({action:'terminal'})}catch(e){status.textContent=e.message}}
 read('latest')
 const timer=setInterval(()=>{if(!drawer.open||!stream.isConnected)clearInterval(timer);else if(live)read('poll')},1500)
 drawer.addEventListener('close',()=>clearInterval(timer),{once:true})
}
