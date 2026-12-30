'use strict'
const $=s=>document.querySelector(s)
const fmt=n=>Number(n||0).toLocaleString('en-US')
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const date=t=>t?new Date(t*1000).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'}):'Never'
const human=s=>String(s||'').replaceAll('_',' ').replace(/^./,c=>c.toUpperCase())
const subjectNames=topics=>Array.isArray(topics)?topics.map(t=>human(t).replaceAll('.',' / ')).join(', '):topics
const join=s=>JSON.parse(s||'[]').map(human).join(', ')
const paths={
  pin:'M3 21h18M5 21V7l7-4 7 4v14M9 10v2m6-2v2m-6 4v5m6-5v5',
  refresh:'M20 11a8 8 0 1 0-2.3 6M20 4v7h-7',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  file:'M6 3h8l5 5v13H6zM14 3v6h5M9 13h7m-7 4h5',
  verified:'M12 2 3.5 6v5c0 5 4 9 8.5 11 4.5-2 8.5-6 8.5-11V6zM8 12l3 3 5-6',
  db:'M4 6c0-5 16-5 16 0S4 11 4 6v12c0 5 16 5 16 0V6M4 12c0 5 16 5 16 0',
  info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.5',
  right:'M9 6l6 6-6 6',arrow:'M5 12h14m-6-6 6 6-6 6',open:'M6 18 18 6M7 6h11v11',
  alert:'M12 4 2 21h20L12 4ZM12 10v5m0 2v.5',
  link:'M10 13a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-2 2M14 11a4 4 0 0 0-6 0l-4 4a4 4 0 0 0 6 6l2-2',
  stack:'m3 7 9-4 9 4-9 4-9-4zm0 5 9 4 9-4M3 17l9 4 9-4',clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v6l4 2'
}
const icon=k=>'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="'+paths[k]+'"/></svg>'
const tone=(k,n=0)=>'<span class="icon" style="--tint:'+['#e6f4ee','#e9f2fe','#f1ecfd','#fff3dc','#ffede7'][n]+';--tone:'+['#116750','#3169a7','#7554b1','#ac690e','#ab4832'][n]+'">'+icon(k)+'</span>'
const name={runs:'Collection runs',archive:'Archive records',overview:'Collection overview',documents:'Documents',registry:'Source registry',sources:'Publisher sources',gaps:'Municipal coverage',missing:'Missing register routes',issues:'Issue log'}
const kinds={council:'Council minutes',signed_audit:'Signed FY2025 statements',planning:'Planning instructions',programme:'Annual work programmes',budget_book:'Budget proposal or schedule',adoption:'Council budget adoption',ministry:'Ministry budget approval'}
const labels={meeting_skip:'Skipped · Outside years',merge:'Awaiting review',approved_storage:'Approved · Awaiting storage',rejected:'Rejected before merge',process:'Process text',initial:'Initial judgment',independent:'Independent review',adjudicate:'Adjudication',proof:'Check text',store:'Store in DB',done:'Stored',recover:'Text missing',inspect:'Inspect source',text_check:'Check for scans',repair:'Processing issue',prior_review:'Prior review packet',review_failed:'Held · incomplete evidence',closed:'Held'}
const filters={
 archive:{'':'All records',searchable:'With searchable text',empty:'Openable without text'},
 documents:{'':'All originals',downloaded:'Downloaded',candidate:'Extracted text & tables',advanced:'Ready for classification',classified:'Classified & imported',processed:'Processed',verified:'Verified',stored:'Stored in DB',process:'Ready to process',review:'Awaiting classification',pending:'Awaiting archive approval',ready:'Ready to store',inspect:'Needs inspection',recover:'Missing searchable text',held:'Held'},
 sources:{'':'All sources',register:'Active registers',untried:'Untried links',failed:'Failed requests',check:'Check route',seen:'Checked by monitor'},
 gaps:{'':'All municipalities',...kinds},issues:{'':'Open issues',resolved:'Resolved',all:'All issues'}
}
let data,seq=0,queryTimer
const docFilters={'#review':'advanced','#classified':'classified','#extracted':'candidate'}
let state={view:location.hash==='#registry'?'registry':location.hash==='#collect'?'runs':docFilters[location.hash]?'documents':'overview',city:location.hash==='#registry'?new URLSearchParams(location.search).get('city')||'':'',q:'',filter:docFilters[location.hash]||'',year:'',family:'',offset:0}
const drawer=$('#drawer')
const connection=$('#deskConnection')
// The modal covers the page. Keep a lost connection visible even in Terminal.
drawer.addEventListener('close',()=>document.body.prepend(connection))
const screenEl=$('#screen')
const action=(view,text,filter='')=>'<button class="action" data-view="'+view+'" data-filter="'+filter+'">'+text+icon('arrow')+'</button>'
const options=(obj,value)=>Object.entries(obj).map(([key,text])=>'<option value="'+esc(key)+'" '+(key===value?'selected':'')+'>'+esc(text)+'</option>').join('')
const cityOptions=(val,blank)=>'<option value="">'+blank+'</option>'+data.cities.map(c=>'<option value="'+esc(c.city)+'" '+(val===c.city?'selected':'')+'>'+esc(c.city)+' · '+esc(c.he)+'</option>').join('')
const pill=(s,c='')=>'<span class="pill '+c+'">'+esc(s)+'</span>'
const safeUrl=u=>/^https?:\/\//i.test(u)?'<a href="'+esc(u)+'" target="_blank" rel="noopener noreferrer">'+esc(u)+'</a>':esc(u)
const metric=(i,k,t,sub,n)=>'<button class="metric" data-view="documents" data-filter="'+k+'"><span class="inline">'+tone(i,n)+t+'</span><span class="arrow">'+icon('open')+'</span><strong>'+fmt(data.stats[k])+'</strong><small>'+sub+'</small></button>'
function overview(){
  const s=data.stats, early=data.baseline?.council_audit_scope?.startsWith('earlier'),single=!!state.city
  const gap=(k,count,period)=>{
    const missing=s.gaps[k]||0,excluded=early&&['council','signed_audit'].includes(k)
    const total=single?(k==='council'?7:1):count
    return '<button class="cover" data-view="gaps" data-filter="'+(excluded?'':k)+'"><span class="row"><strong>'+kinds[k]+' <span class="muted"> · '+period+'</span></strong><span class="num">'+(excluded?'Outside grid':fmt(missing)+' open')+'</span></span><span class="track"><span style="width:'+(excluded?0:100*(1-missing/total))+'%"></span></span></button>'
  }
  const task=(i,n,v,k,text,value)=>'<button data-view="'+v+'" data-filter="'+k+'">'+tone(i,n)+text+'<strong>'+fmt(value)+'</strong><span class="arrow">'+icon('right')+'</span></button>'
  return '<div class="row scope"><h3>Collection progress</h3>'+action('archive','Browse '+fmt(s.archive)+' archive records')+'</div><div class="metrics">'+metric('download','downloaded','Downloaded','Distinct files received',1)+metric('file','processed','Processed','Text extracted or indexed',2)+metric('verified','verified','Verified','Recorded verification',0)+metric('db','stored','Stored in DB','Matched archive originals',3)+'</div>'+
    '<button class="legend" id="explain">'+icon('info')+'Downloaded files are local. Stored files have an archive record. A file can count toward both totals.</button>'+
    overviewControls()+
    '<div class="columns"><article class="panel"><div class="panelHead"><h2>Coverage gaps</h2>'+action('gaps','View coverage')+'</div><div class="coverage">'+
    gap('council',1358,'2020–26')+gap('signed_audit',194,'2025')+gap('planning',224,'2023 onward')+gap('programme',224,'2023 onward')+'</div>'+
    '<div class="footnote">'+fmt(s.recent)+' open council years since 2023. The bars show covered years or municipalities. '+(early?'Council and audit checks use a separate grid.':'One held meeting counts for a council year.')+'</div></article>'+
    '<article class="panel"><div class="panelHead"><h2>Work queue</h2>'+action('issues','View issues')+'</div><div class="queue">'+
    task('link',1,'sources','untried','Untried document links',s.untried)+task('file',2,'documents','process','Ready to process',s.process)+task('clock',3,'documents','review','Awaiting classification',s.review)+task('db',0,'documents','pending','Awaiting archive approval',s.pending)+
    task('stack',3,'documents','recover','Stored without text',s.recover)+task('verified',0,'documents','ready','Ready to store',s.ready)+task('alert',4,'issues','','Open issues',s.errors)+'</div></article></div>'+
    '<article class="panel band">'+tone('pin')+'<div><h3>'+fmt(s.routes)+' active register routes</h3><p>'+fmt(s.check)+' source addresses need a route check. '+(single?(s.missing?'No active register for this municipality.':''):'<button class="link" data-view="missing">'+fmt(s.missing)+' municipalities</button> have no active register.')+'</p></div>'+action('sources','Browse sources','register')+'</article>'
}
function toolbar(){
 const view=state.view
 const years=Array.from({length:Math.max(7,new Date().getFullYear()-2018)},(_,i)=>2020+i).reverse()
 const docs=['documents','sources'].includes(view)
 return '<div class="filters"><input type="search" id="search" aria-label="Search" placeholder="'+(view==='gaps'||view==='missing'?'Search municipality or code':'Search '+view+'…')+'" value="'+esc(state.q)+'">'+
 (filters[view]?'<select id="filter" aria-label="Filter">'+options(view==='archive'&&data.scanSearch?
    {...filters.archive,ocr:'Scan OCR · unverified'}:filters[view],state.filter)+'</select>':'')+
 (docs?'<select id="family" aria-label="Family clue">'+options({'':'All families',protocols:'Protocols',finance:'Finance',planning:'Planning',work_plans:'Work plans',audit:'Audit',procurement:'Procurement'},state.family)+'</select>':'')+
 (docs||view==='gaps'?'<select id="year" aria-label="Year"><option value="">'+(docs?'Any year clue':'All periods')+'</option>'+(docs?'':'<option value="0" '+(state.year==='0'?'selected':'')+'>Recent inventory</option>')+years.map(y=>'<option '+(String(y)===state.year?'selected':'')+'>'+y+'</option>').join('')+'</select>':'')+
 (view==='issues'?'<button class="primary" id="newNote">+ Log issue</button>':'')+'</div><div id="results" class="panel"></div>'
}
// Search stays inside the Desk. Show original pixels at the hit, never OCR-generated prose.
function scanPanel(target,term='',label='Search scanned pages'){
 if(!data?.scanSearch)return ''
 return `<section class="inspection scanPanel" data-target="${esc(JSON.stringify(target))}">
  <button type="button" class="link scanToggle" aria-expanded="false">${esc(label)}</button>
  <div class="scanBody" hidden>
   <small>Use OCR to find the original. Check names, places, dates and table cells in the highlighted area. Search hints cannot establish dates or decisions.</small>
   <p class="scanStatus" role="status"></p>
   <button type="button" class="secondary scanStart" hidden>Run local OCR</button>
   <details class="scanPaid" hidden>
    <summary>Check with Terra Low · Paid API</summary>
    <p>Runs local OCR first. Sends each scanned page and its local readings to OpenAI. A second reading checks proposed corrections on original crops. Up to one additional check can investigate disputes with wider context. Completed checks are reused. Classification stays unchanged.</p>
    <div class="runGrid">
     <label>Manual OCR limit for this PDF (USD)<input class="scanLimit" type="number" step="0.01" min="0.01" max="1000" required value="0.25"></label>
     <label>Available API credit (USD)<input class="scanCredit" type="number" step="0.01" min="0.01" required></label>
     <label>Stop before<input class="scanUntil" type="date" required></label>
     <label><span class="scanKeyLabel">Project key</span><input class="scanKey" type="password" autocomplete="off" spellcheck="false"></label>
    </div>
    <small class="scanTerms"></small>
    <button type="button" class="secondary scanCheck">Run paid scan check</button>
   </details>
   <div class="scanFind" hidden>
    <label>Find a name, place, date or number<input type="search" dir="auto" value="${esc(term)}" maxlength="180"></label>
    <small>Enter whole numbers with or without thousands commas.</small>
    <div class="pageControls"><button type="button" class="scanPrev">Previous</button>
     <select aria-label="Matching scan page"></select><button type="button" class="scanNext">Next</button>
     <button type="button" class="scanZoom">Zoom in</button>
     <button type="button" class="scanArea" hidden></button></div>
    <div class="paper" hidden><canvas aria-label="Original PDF page"></canvas></div>
   </div>
   <a class="readingLink" href="/api/reading-original?${new URLSearchParams(target)}" target="_blank" rel="noopener">Original PDF ↗</a>
  </div></section>`
}
drawer.addEventListener('click',event=>{
 const toggle=event.target.closest('.scanToggle')
 if(!toggle)return
 const root=toggle.closest('.scanPanel'),one=s=>root.querySelector(s)
 const target=JSON.parse(root.dataset.target),body=one('.scanBody')
 const open=body.hidden
 body.hidden=!open
 toggle.setAttribute('aria-expanded',String(open))
 toggle.dataset.label??=toggle.textContent
 toggle.textContent=open?'Close scan search':toggle.dataset.label
 clearTimeout(root.timer)
 const session=root.session=(root.session||0)+1
 if(!open)return
 const note=one('.scanStatus'),start=one('.scanStart'),search=one('.scanFind input'),pages=one('select')
 const paid=one('.scanPaid'),runPaid=one('.scanCheck'),limit=one('.scanLimit'),credit=one('.scanCredit')
 const cutoff=one('.scanUntil'),project=one('.scanKey'),ref=keyRef(),saved=creditDetails()
 if(ref)one('.scanKeyLabel').textContent='Saved key selected · Optional override'
 if(ref&&ref===saved.ref){
  if(saved.day===new Date().toDateString())credit.value=saved.balance||''
  cutoff.value=saved.until||''
 }
 let sourceHash
 const canvas=one('canvas'),zoom=one('.scanZoom'),paper=one('.paper'),area=one('.scanArea')
 const valid=()=>root.isConnected&&drawer.open&&session===root.session
 let serial=0,focus=null,shownPage=0
 function fit(large){
  canvas.style.width=large?'200%':'100%'
  zoom.textContent=large?'Fit page':'Zoom in'
  paper.scrollLeft=focus?canvas.offsetWidth*focus.x-paper.clientWidth/2:0
  paper.scrollTop=focus?canvas.offsetHeight*focus.y-paper.clientHeight/2:0
  // The page scrolls inside the review drawer. A centered row can still
  // be below the screen when the controls sit near the drawer's bottom.
  if(large){
   const top=one('.pageControls').getBoundingClientRect().top
   const head=drawer.querySelector('.dialogHead').getBoundingClientRect().bottom+8
   const clipped=paper.getBoundingClientRect().bottom-drawer.getBoundingClientRect().bottom
   if(top<head||clipped>0)drawer.scrollTop+=top-head
  }
 }
 async function load(page=0,submit=false,poll=false){
  const ticket=++serial
  clearTimeout(root.timer)
  if(!valid())return
  start.hidden=true
  if(!poll)note.textContent=submit?'Queueing scan…':'Checking scanned pages…'
  const q=search.value.trim()
  try{
   if(submit){
    await api('scan',{},submit===true?target:{...target,...submit})
    if(submit.tabRef)deductCredit(submit.budgetCents,submit.availableCents,submit.tabRef)
   }
   // Keep zoom and scroll position while the background worker reads later pages.
   const keep=poll&&page&&!paper.hidden
   const x=await api('scan',keep?{...target,q}:{...target,q,page})
   if(!valid()||ticket!==serial)return
   if(keep&&!x.hits.includes(page))return load()
   // Publish the match count and controls only when the corresponding pixels are ready.
   const bitmap=x.image?await createImageBitmap(new Blob([Uint8Array.from(atob(x.image),c=>c.charCodeAt(0))],{type:'image/jpeg'})):null
   if(!valid()||ticket!==serial){bitmap?.close();return}
   const busy=['running','queued'].includes(x.state)
   const failed=['failed','partial'].includes(x.state)
   const progress=x.total?fmt(x.processed)+' of '+fmt(x.total)+(x.total===1?' scan page read':' scan pages read'):x.processed?fmt(x.processed)+(x.processed===1?' page read':' pages read'):''
   const stateText={queued:'Queued for local OCR',running:'Reading scans',idle:x.processed?'Saved scan pages available':'No local scan index yet',failed:'OCR stopped',partial:'Partial OCR'}[x.state]
   const money=n=>'$'+(n/1e9).toFixed(4)
   sourceHash=x.sha
   if(x.fieldSearch)one('.scanFind small').textContent='Dates can use slashes, dots or hyphens. Keep the printed year length. Thousands commas are optional.'
   paid.hidden=!x.available||!x.api||busy||!!x.api.held||x.state==='finished'&&x.assisted===x.total
   runPaid.disabled=busy
   if(x.manual)one('.scanTerms').textContent='Includes prior manual checks on this PDF ('+money(x.manual.spent)+'). Separate from any collection budget. Purchased credits may be used.'
   note.textContent=[stateText,progress,x.note,
    x.assisted?'Terra Low checked '+fmt(x.assisted)+(x.assisted===1?' page':' pages')+' · '+fmt(x.additions)+(x.additions===1?' search hint':' search hints')+' retained · '+fmt(x.withheld)+(x.withheld===1?' full reading':' full readings')+' withheld':'',
    x.suppressed?fmt(x.suppressed)+' disputed local '+(x.suppressed===1?'reading':'readings')+' removed from search':'',
    x.localErrors?'Local OCR failed on '+fmt(x.localErrors)+' page(s). Terra checked the original.':'',
    x.incomplete?'Some areas could not be checked completely':'',
    x.api?.calls?'OCR API '+money(x.api.spent)+' · '+fmt(x.api.calls)+' requests':'',
    x.api?.held?money(x.api.held)+' reserved'+(busy?'':' · check the missing receipt before continuing'):'',
    x.processed?(x.hits.length?fmt(x.hits.length)+(q?' matching':'')+(x.hits.length===1?' page':' pages')+(q?'':' with search hints'):'No matching pages'):'',
    !x.available?'Local OCR model unavailable':''].filter(Boolean).join(' · ')
   start.hidden=!x.available||!(failed||x.state==='idle')
   start.textContent=failed?'Retry local OCR only':'Run local OCR'
   one('.scanFind').hidden=!x.processed
   one('.pageControls').hidden=paper.hidden=!keep&&!x.image
   if(keep||x.image){
    const current=keep?page:x.page
    pages.innerHTML=x.hits.map(n=>`<option value="${n}" ${n===current?'selected':''}>Page ${n}</option>`).join('')
    one('.scanPrev').disabled=current===x.hits[0]
    one('.scanNext').disabled=current===x.hits.at(-1)
   }
   if(bitmap){
    shownPage=x.page
    canvas.width=bitmap.width
    canvas.height=bitmap.height
    const ctx=canvas.getContext('2d')
    ctx.drawImage(bitmap,0,0)
    bitmap.close()
    ctx.scale(canvas.width/x.width,canvas.height/x.height)
    ctx.strokeStyle='#b45c00'
    ctx.fillStyle='rgba(255,201,45,.25)'
    ctx.lineWidth=4
    for(const [x0,y0,x1,y1] of x.boxes){
     ctx.fillRect(x0,y0,x1-x0,y1-y0)
     ctx.strokeRect(x0,y0,x1-x0,y1-y0)
    }
    const {boxes,width,height}=x
    let current=0
    area.hidden=boxes.length<2
    function focusArea(index,large){
     current=index
     const box=boxes[current]
     focus=box?{x:(box[0]+box[2])/(2*width),y:(box[1]+box[3])/(2*height)}:null
     if(!area.hidden){
      area.textContent='Area '+fmt(current+1)+' of '+fmt(boxes.length)+' · Next area'
      for(const [i,[x0,y0,x1,y1]] of boxes.entries()){
       ctx.strokeStyle=i===current?'#005c50':'#b45c00'
       ctx.strokeRect(x0,y0,x1-x0,y1-y0)
      }
     }
     fit(large)
    }
    area.onclick=area.hidden?null:()=>focusArea((current+1)%boxes.length,true)
    focusArea(0,false)
    one('a').href='/api/reading-original?'+new URLSearchParams(target)+'#page='+x.page
   }
   if(busy)root.timer=setTimeout(()=>load(paper.hidden?0:Number(pages.value),false,true),5000)
  }catch(error){
   if(!valid()||ticket!==serial)return
   note.textContent=error.message
   runPaid.disabled=false
   one('.pageControls').hidden=paper.hidden=true
  }
 }
 start.onclick=()=>load(0,true)
 runPaid.onclick=()=>{
  const key=project.value.trim()
  project.required=!ref
  credit.min=limit.value||'0.01'
  if(![limit,credit,cutoff,project].every(input=>input.reportValidity()))return
  if(!confirm('Send this public PDF’s scanned pages and local readings to OpenAI? Manual OCR limit $'+limit.valueAsNumber.toFixed(2)+' for this PDF. This uses API credit.'))return
  runPaid.disabled=true
  project.value=''
  load(0,{sha:sourceHash,paidOcr:true,allowAPI:true,shareOriginals:true,grantUntil:cutoff.value,
   apiKey:key,tabRef:key?'':ref,availableCents:Math.round(credit.valueAsNumber*100),budgetCents:Math.round(limit.valueAsNumber*100)})
 }
 search.oninput=()=>{
  ++serial
  clearTimeout(root.timer)
  note.textContent='Checking scanned pages…'
  one('.pageControls').hidden=paper.hidden=true
  root.timer=setTimeout(()=>load(),300)
 }
 pages.onchange=()=>{if(Number(pages.value)!==shownPage)load(Number(pages.value))}
 one('.scanPrev').onclick=()=>load(Number(pages.options[pages.selectedIndex-1].value))
 one('.scanNext').onclick=()=>load(Number(pages.options[pages.selectedIndex+1].value))
 zoom.onclick=()=>fit(canvas.style.width==='100%')
 load()
})

function readingLink(id,kind,archive=false){
 if(!kind)return ''
 const href='/reader?'+(archive?'doc':'item')+'='+encodeURIComponent(id)
 return '<a class="readingLink" href="'+href+'" target="_blank" rel="noopener">'+
  (kind==='archive'?'Archive text':'Text &amp; tables')+' ↗</a>'
}
function archiveLink(id,label='View archive record'){
 return id?'<a class="readingLink" target="_blank" rel="noopener" href="/?archive='+encodeURIComponent(id)+'">'+esc(label)+' ↗</a>':''
}
function textLinks(x){
 return readingLink(x.id,x.reading)+(x.reading==='candidate'&&x.doc?readingLink(x.doc,'archive',true):'')
}
function tableRow(x){
 const v=state.view
 let id=x.id,entity,cols
 const link=(v)=>'<button>'+esc(v)+'</button>'
 if(v==='archive'){
    entity='archive'
    cols=[link(x.city||'Shared / unassigned')+'<small>'+esc(id)+'</small>','<div dir="auto">'+esc(x.title)+'</div>'+(x.archiveClass==='context_only'?pill('Context only · No decision extraction','warn'):x.archiveClass?'<small>'+archiveName(x.archiveClass)+'</small>':'')+readingLink(id,x.text_pages&&x.retrieval_status!=='sealed_not_opened'?'archive':'',true)+(x.retrieval_status==='sealed_not_opened'?'':classLink(id,true)),pill(x.retrieval_status==='sealed_not_opened'?'Sealed':x.text_pages?'Has text':'No text',x.text_pages?'':'warn'),fmt(x.text_pages)+' / '+fmt(x.pages)]
    if(x.scanHits){
     cols[2]=pill('OCR match','warn')
     cols[3]=fmt(x.scanHits)+(x.scanHits===1?' page':' pages')
    }
 }else if(v==='documents'||v==='sources'){
    const file=v==='documents'
    entity=file?'item':'source'
    let url=x.url
    try{url=decodeURIComponent(url.split('/').pop()||url)}catch{}
    cols=[link(x.city)+'<small>#'+id+' · '+(file?esc(x.stage):esc(x.kind))+'</small>',
      '<div dir="auto">'+esc(x.title||url.slice(0,100))+'</div><small>'+esc([join(x.hints),join(x.years)].filter(Boolean).join(' · ')||'No register clues')+'</small>'+(file?(x.documentType?'<small class="recordedType">'+esc(human(x.documentType))+'</small>':'')+documentLinks(x):''),
      file?pill(labels[x.step],['recover','repair','inspect','prior_review'].includes(x.step)?'warn':x.step==='done'?'':'blue')+verifyButton(x):pill(human(x.status),x.status==='ready'?'':'warn'),
      file?((x.doc?archiveLink(x.doc,'Already archived'):pill('Local only','neutral'))+
       '<small>'+esc(x.pending?archiveAction(x.pending):x.receipt?'Verified receipt':x.owner&&x.expires>Date.now()/1000?'Claimed':human(x.origin))+'</small>'):(x.last?date(x.last):x.status==='failed'?'Prior failure':'Awaiting check')]
 }else if(v==='issues'){
    entity='issue'
    cols=[link(x.city||'Unassigned')+'<small>'+esc(x.category)+' · #'+id+'</small>',esc(x.message)+(x.resolved?'<small>'+esc(x.resolution)+'</small>':''),pill(x.resolved?'Resolved':'Open',x.resolved?'':'fail'),x.ref?esc(human(x.entity))+' #'+x.ref:'Local note']
 }else{
    entity='authority'
    const early=x.baseline.council_audit_scope.startsWith('earlier')
    const kindsHere=Object.keys(x.open).filter(k=>!['adoption','ministry','budget_book'].includes(k))
    let summary=kindsHere.map(k=>kinds[k]+(k==='council'?' · '+x.open[k].join(', '):'')).join(' / ')
    if(state.filter)summary=kinds[state.filter]+' · '+(x.open[state.filter]?.[0]===0?'2023 onward':x.open[state.filter]?.join(', '))
    cols=[link(x.city)+'<small>'+esc(x.he)+' · '+x.id+'</small>',v==='missing'?'Check public register or alternate publisher':esc(summary||'No gaps in the four headline checks'),pill(early?'Earlier 30':'Later 194','neutral'),fmt(x.archive_count)+' records']
 }
 return '<tr data-detail="'+entity+'" data-id="'+esc(id)+'">'+cols.map((c,i)=>'<td'+(i===3?' data-label="'+(v==='archive'?'Text sections':v==='issues'?'Reference':v==='gaps'||v==='missing'?'Checkpoint':v==='sources'?'Last check':'Archive status')+'"':'')+'>'+c+'</td>').join('')+'<td>'+icon('right')+'</td></tr>'
}
function table(d){
 const v=state.view
 const head={archive:['Municipality','Archive file','Text status',state.filter==='ocr'?'OCR hits':'Text / total'],documents:['Municipality','Document / clues','Next step','Archive status'],sources:['Municipality','Source / clues','Status','Last check'],issues:['Municipality','Problem','Status','Reference']}[v]||['Municipality','Open evidence checks','Audit scope','Checkpoint']
 return '<div class="panelHead listHead"><b>'+fmt(d.total)+' '+(v==='missing'||v==='gaps'?'municipalities':v==='archive'?'archive records':v)+'</b><button class="link" id="clear">Clear filters</button></div>'+
 (d.total?'<div class="scroller"><table><colgroup><col style="width:21%"><col style="width:42%"><col style="width:18%"><col style="width:15%"><col style="width:4%"></colgroup><thead><tr>'+head.map(h=>'<th>'+h+'</th>').join('')+'<th></th></tr></thead><tbody>'+d.items.map(tableRow).join('')+'</tbody></table></div>':
  v==='archive'&&state.filter==='ocr'?'<div class="empty">No matches in locally read scans. To add a PDF, clear the filters, open the record and choose Search scanned pages → Run local OCR.</div>':
  '<div class="empty">No entries for these filters. Try another municipality or clear the filters.</div>')+
 (d.total>25?'<div class="row pager"><button class="secondary" data-page="-25" '+(d.offset?'':'disabled')+'>Previous</button><span>'+fmt(d.offset+1)+'–'+fmt(d.offset+d.items.length)+' of '+fmt(d.total)+'</span><button class="secondary" data-page="25" '+(d.offset+25>=d.total?'disabled':'')+'>Next</button></div>':'')
}
async function api(path,params={},body){
 const status=!body&&path==='runs'
 if(status&&!params.id&&!params.city&&!params.batch)params={...params,quick:1}
 const opening=status&&params.catalog||!body&&path==='overview'
 if(body&&!connection.hidden)throw Error('Live updates are disconnected. Wait for the current status before trying again.')
 let r,d
 try{
  r=await fetch('/api/'+path+'?'+new URLSearchParams(params),body?{method:'POST',headers:{'Content-Type':'application/json','X-Desk-Token':data.token},body:JSON.stringify(body)}:
   status||opening?{signal:AbortSignal.timeout(45000)}:(['review-page','scan'].includes(path)||params.stored)?{headers:{'X-Desk-Token':data.token}}:{})
  d=await r.json()
 }catch(e){
  // A lost reply does not tell us whether a command ran. Never resend it.
  if(body)throw Error('No confirmation from the desk. Check the current status before trying again.')
  if(opening&&(e.name==='TimeoutError'||e.name==='AbortError'))throw Error('The Desk took too long to respond. Use Refresh data to try again.')
  if(status&&(e.name==='TimeoutError'||e.name==='AbortError'))throw Error('Could not refresh the collection status in time. Wait for live updates, then try again.')
  throw e
 }
 if(body&&r.status===403)throw Error('The desk rejected this request. Refresh the page and check the current status.')
 if(!r.ok)throw Error(d.error)
 if(!body&&path==='runs'&&d.token&&data)data.token=d.token
 return d
}
function report(e){$('#error').textContent=e.message;$('#error').hidden=false}
function stamp(){$('#updated').textContent='Local ledger · Updated '+new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})}
function documentCities(){
 const picker=$('#city').closest('.picker')
 $('#docCities')?.remove()
 picker.style.display=state.view==='documents'?'none':''
 if(state.view!=='documents')return
 const selected=state.cities|| (state.city?[state.city]:[])
 const menu=document.createElement('details')
 menu.id='docCities'
 const caption=!selected.length?'All municipalities':selected.length===data.cities.length?'All '+fmt(selected.length)+' selected':selected.length<=2?selected.join(', '):fmt(selected.length)+' municipalities'
 menu.innerHTML=`<summary aria-label="Municipalities · ${esc(caption)}">${icon('pin')}<span>${esc(caption)}</span>▾</summary>
  <div class="panel"><input type="search" aria-label="Find municipalities" placeholder="Search English or Hebrew…">
   <div class="row"><button class="link" id="matchCities">Select all</button><button class="link" id="resetCities">Clear selection</button></div>
   <div id="docOptions"></div>
   <label class="applyDocuments"><input type="checkbox" id="selectCityDocs"> Also select all matching documents</label>
   <div class="row"><span aria-live="polite"></span><button class="primary" id="applyCities">Apply</button></div></div>`
 picker.after(menu)
 const search=menu.querySelector('input'),list=$('#docOptions')
 const draft=new Set(selected)
 let matches=[]
 function count(){
  menu.querySelector('[aria-live]').textContent=draft.size?fmt(draft.size)+' selected':'No municipality filter'
 }
 function draw(){
  const text=search.value.trim().toLowerCase()
  matches=data.cities.filter(c=>(c.city+' '+c.he).toLowerCase().includes(text))
  list.innerHTML=matches.map(c=>`<label><input type="checkbox" value="${esc(c.city)}" ${draft.has(c.city)?'checked':''}>
   <span>${esc(c.city)} · <bdi>${esc(c.he)}</bdi></span></label>`).join('')||'<p>No matches</p>'
  $('#matchCities').textContent=(text?'Select matches':'Select all')+' ('+fmt(matches.length)+')'
  $('#matchCities').disabled=!matches.length
  count()
 }
 menu.ontoggle=()=>{
  if(!menu.open)return
  draft.clear()
  selected.forEach(c=>draft.add(c))
  $('#selectCityDocs').checked=false
  search.value=''
  draw()
  search.focus()
 }
 search.oninput=draw
 list.onchange=e=>{
  if(e.target.checked)draft.add(e.target.value)
  else draft.delete(e.target.value)
  count()
 }
 $('#matchCities').onclick=()=>{matches.forEach(c=>draft.add(c.city));draw()}
 $('#resetCities').onclick=()=>{draft.clear();search.value='';$('#selectCityDocs').checked=false;draw()}
 $('#applyCities').onclick=()=>{
  const selectDocuments=$('#selectCityDocs').checked
  const names=[...draft].sort()
  state.city=names.length===1?names[0]:''
  state.cities=names.length>1?names:undefined
  state.offset=0
  $('#city').value=state.city
  documentCities()
  $('#docCities summary').focus()
  showList(selectDocuments)
 }
 menu.onkeydown=e=>{
  if(e.key==='Escape'){menu.open=false;menu.querySelector('summary').focus()}
 }
}
document.addEventListener('click',e=>{
 const menu=$('#docCities[open]')
 if(menu&&!menu.contains(e.target))menu.open=false
})
async function showList(selectDocuments=false){
 const n=++seq
 try{
  // Keep explicit checkmarks in the picker. An unrestricted query also includes
  // shared documents whose publishers aren't in the municipality catalog.
  const cities=state.cities?.length===data.cities.length?[]:state.cities||[]
  const d=await api('list',state.view==='documents'?{...state,cities:JSON.stringify(cities),breakdown:1}:state)
  if(n!==seq)return
  $('#results').innerHTML=table(d);stamp()
  if(state.view==='documents'){
   history.replaceState(null,'',location.pathname+(Object.keys(docFilters).find(k=>docFilters[k]===state.filter)||''))
   state.offset=d.offset
   setupReview(d,selectDocuments)
   if(selectDocuments)$('#results').scrollIntoView()
  }
 }catch(e){report(e)}
}
async function show(){
 const n=++seq
 const opening=!data||(state.view==='runs'&&!$('#runForm'))
 if(opening)screenEl.innerHTML='<div class="panel empty">Connecting to the Collection Desk…</div>'
 $('#error').hidden=true
 try{
  const d=await api('overview',{city:state.city})
  if(n!==seq)return
  data=d
  const v=state.view, s=d.stats
  if(v!=='runs')connection.hidden=true
  $('#city').innerHTML=cityOptions(state.city,'All municipalities')
  documentCities()
  $('#status').textContent=d.paused?'Collection paused':'Collection enabled'
  $('#status').className='badge '+(d.paused?'warn':'')
  $('#eyebrow').hidden=v!=='overview'
  $('#eyebrow').textContent='Municipal archive  /  Checkpoint '+d.checkpoint
  $('#heading').textContent=name[v]
  $('#subtitle').textContent={runs:'Select municipalities, preview shared settings and control the batch or individual runs.',
    archive:'Open a record to view stored fields, text and evidence.',
    overview:fmt(s.archive)+' archive records  ·  '+(state.city||d.cities.length+' eligible municipalities'),
    documents:'Select files for classification or open a pending proposal. Archive status shows which originals are already stored.',
    registry:state.city?'Archive links are suggestions. Verify a public address before adding it to collection.':'Choose a municipality to see its publishers and add a source. Municipalities without an active index appear first.',
    sources:'Inspect publisher links or add a verified index in the source registry.',
    gaps:'Find missing years and document types to target in your next collection.',
    missing:'No active register route in this ledger. Earlier archived documents are still available.',
    issues:'Open an issue to review it or add a note. Resolving it does not retry the file.'}[v]
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.view===(v==='missing'?'gaps':v==='registry'?'sources':v)))
  if(v==='runs'){
   if(opening)screenEl.innerHTML='<div class="panel empty">Loading collections…</div>'
   await renderRuns(n)
   if(n===seq)stamp()
  }
  else if(v==='overview'){screenEl.innerHTML=overview();setupOverviewTrigger();stamp()}
  else if(v==='registry'){await renderRegistry(n);stamp()}
  else{screenEl.innerHTML=(v==='sources'?registryTabs(false):'')+toolbar();await showList()}
 }catch(e){
  if(n!==seq)return
  if(opening)screenEl.innerHTML='<div class="panel empty">Collection status unavailable. <button class="secondary" id="retryOpen">Try again</button></div>'
  report(e)
 }
}

function openDialog(title,html){
 if(!connection.hidden)drawer.prepend(connection)
 $('#category').textContent=title;$('#detail').innerHTML=html
 if(!drawer.open)drawer.showModal()
 drawer.scrollTop=0
}
const publisherTerms='Up to 6 extra signed-in Codex turns and 18 public pages per municipality, including independent source checks. Up to two confirmed registers can open in a fresh anonymous browser with guest initialization. New interactive results can use 3 more turns. Up to 500 eligible links from these registers can enter regular document processing. Unconfirmed relationships stay on hold.'
async function publisherReport(id){
 openDialog('Publishing bodies · #'+id,'<p id="loadingPublishers">Checking saved evidence…</p>')
 const el=$('#loadingPublishers')
 try{
  const d=await api('publishers',{run:id})
  if(!el.isConnected||!drawer.open)return
  const link=(url,title)=>url&&url.startsWith('https://')?'<a href="'+esc(url)+'" target="_blank" rel="noreferrer">'+esc(title)+'</a>':esc(title)
  const counts=x=>Object.entries(x).map(([key,n])=>esc(key)+' '+fmt(n)).join(' · ')
  const body=d.pages.map(p=>{
   const r=p.assessment||{}
   const name=r.publisher||p.title||p.url
   const status=p.error||[p.state,r.scope].filter(Boolean).join(' · ')
   return '<details class="publisherPage"><summary><bdi>'+esc(name)+'</bdi> · '+esc(status)+
     (p.found!=null?' · '+fmt(p.found)+' file links':'')+'</summary>'+
     '<p>'+link(p.url,p.title||p.url)+'<br><small>'+esc(p.url||'')+'</small></p>'+
     (p.parent?'<p>Linked from '+link(p.parent,p.parent)+'</p>':'')+
     (r.jurisdiction?'<p>'+esc(r.responsibility)+' · '+esc(r.jurisdiction)+'<br>'+esc(r.period)+'</p>':'')+
     (r.evidence?'<p dir="auto">“'+esc(r.evidence)+'”</p>':'')+
     (r.expected?'<p><b>Expected</b> '+esc(r.expected)+'<br><b>Available</b> '+esc(r.available)+'</p>':'')+
     (p.history?.length?'<p>Earlier listings · '+esc(p.history.join(', '))+'</p>':'')+
     (p.browserRows!=null?'<p>'+fmt(p.browserRows)+' rows in the public register'+(p.partial?' · Partial check':'')+'</p>':'')+
     (p.disabled?'<p>'+fmt(p.disabled)+' disabled controls skipped</p>':'')+
     (Object.keys(p.disabledColumns||{}).length?'<p>Unavailable by column<br>'+counts(p.disabledColumns)+'</p>':'')+
     '<p>'+counts(p.counts)+'</p>'+
     (p.distinct?'<p>'+fmt(p.distinct)+' distinct new or revised files</p>':'')+
     Object.entries(p.archived||{}).map(([k,v])=>'<p>Verified archive years · <bdi>'+esc(k)+'</bdi><br>'+counts(v)+'</p>').join('')+
     (r.repository&&p.unverified?.length?'<p>No verified archive match at these URLs for '+p.unverified.map(esc).join(', ')+'</p>':'')+
     Object.entries(p.families||{}).map(([k,v])=>'<p><bdi>'+esc(k)+'</bdi> · Year hints from links<br>'+counts(v)+'</p>').join('')+
     (r.missing?'<p><b>Gaps</b> '+esc(r.missing)+'</p>':'')+
     (r.nextCheck?'<p><b>Next check</b> '+esc(r.nextCheck)+'</p>':'')+'</details>'
  }).join('')
  openDialog('Publishing bodies · #'+id,'<h2>'+esc(d.city)+'</h2>'+
   (d.gap?'<p class="simpleNotice">'+esc(d.gap)+'</p>':'')+
   (d.planning?'<p>'+esc(d.planning)+'</p>':'')+
   '<p>'+(d.complete?'AI source review. A confirmed publisher does not verify every document. Year hints and attachment counts do not establish coverage.':'Research in progress or interrupted. Reopen to see saved progress.')+'</p>'+
   (body||'<p>No public repositories assessed yet.</p>'))
 }catch(e){if(el.isConnected)el.textContent=e.message}
}
const line=(k,v)=>'<div class="row"><span>'+esc(k)+'</span><strong>'+esc(v)+'</strong></div>'
const sub=(k,v)=>'<details><summary>'+esc(k)+'</summary><pre>'+esc(typeof v==='string'?v:JSON.stringify(v,null,2))+'</pre></details>'
function noteButton(city,entity='',ref=''){
 return '<button class="secondary" data-note="'+esc(city)+'" data-entity="'+entity+'" data-ref="'+ref+'">Log issue</button>'
}
// The archive row is authoritative. A linked collection review and Decision Desk
// status are separate, read-only context and never populate missing stored values.
function storedFields(values){
 return '<dl class="storedFields">'+Object.entries(values).map(([key,v])=>{
  const label=human(key)
  const empty=v==null||v===''||typeof v==='object'&&!Object.keys(v).length
  const value=empty?'<span class="muted">Not recorded</span>':
   Array.isArray(v)&&v.every(s=>typeof s==='string')?v.map(s=>'<bdi>'+esc(s)+'</bdi>').join(', '):
   typeof v==='object'?'<pre dir="auto">'+esc(JSON.stringify(v,null,2))+'</pre>':
   key==='source_url'?safeUrl(v):esc(v)
  return '<dt title="'+esc(key)+'">'+esc(label)+'</dt><dd dir="auto">'+value+'</dd>'
 }).join('')+'</dl>'
}
function storedRecord(x){
 const row=x.stored,m=JSON.parse(row.metadata_json||'{}')||{}
 const evidence=m.collection_evidence||{},approval=m.collection_approval
 const pdf=/\.pdf$/i.test(row.source_path)
 const section=(label,body,id='')=>body?'<details class="recordSection" '+(id?'id="'+id+'"':'')+'><summary>'+label+'</summary>'+body+'</details>':''
 const dates=m.verified_source_dates||m.reviewed_source_dates||{}
 const dateText=Object.entries(dates).filter(([k,v])=>k!=='catalogue_year'&&v).map(([k,v])=>human(k)+' · '+v).join(', ')
 const pick=keys=>{
  const pairs=keys.filter(k=>Object.hasOwn(m,k)).map(k=>[k,m[k]])
  return pairs.length?storedFields(Object.fromEntries(pairs)):''
 }
 const status=archiveName(evidence.archive_class)||human(row.metadata_status)
 const text=fmt(row.text_pages)+' / '+fmt(row.pages)+(pdf?' pages':' sections')+' with text'
 const brief={Type:[human(x.role),m.document_subtype].filter(Boolean).join(' · '),
  Date:dateText||(m.information_dates?.length?'No verified issue or meeting date':'No verified date'),Subjects:subjectNames(m.source_topics)}
 if(x.searchDates?.publication?.length)brief.Publication=x.searchDates.publication
 if(x.searchDates&&x.years?.some(y=>!m.catalog_year_strings?.includes(y)))brief['Search years']=x.years
 if(m.document_purpose)brief.Purpose=m.document_purpose
 const review=approval?storedFields({Method:human(approval.method),Run:approval.run?'#'+approval.run:null,
  Approved:approval.approved_at?date(approval.approved_at):null,Policy:approval.policy}):''
 return '<article class="storedRecord">'+
  '<div class="storedHeader"><strong>'+esc(x.city||'Shared archive')+'</strong>'+pill(status||'Archived',evidence.archive_class==='verified'?'':evidence.archive_class==='context_only'?'warn':'neutral')+'</div>'+
  '<h2 dir="auto">'+esc(x.title||x.id)+'</h2>'+
  (x.pending?'<div class="recordHeader pendingUpdate">'+reviewBadges(x.pending)+proposalLink(x.pending)+'</div>':'')+
  storedFields(brief)+informationDates(m.information_dates)+
  '<div class="recordDecision"><b>Decision extraction · '+esc(x.eligibility)+'</b><p>'+esc(x.reason)+'</p></div>'+
  '<div class="documentLinks"><a class="readingLink" target="_blank" rel="noopener" href="/api/reading-original?doc='+encodeURIComponent(x.id)+'">Original'+(pdf?' PDF':'')+' ↗</a>'+
  readingLink(x.id,x.text_pages?'archive':'',true)+'</div>'+
  section('Document information',storedFields({Municipality:row.municipality})+
   pick(['publisher_title','catalog_title','actual_publisher','actual_issuer','issuer_relationship','document_type','original_document_role','document_subtype','document_purpose','meeting_number','document_type_validation','verified_document_type','catalog_document_types']))+
  section('Dates &amp; subjects',pick(['verified_source_dates','reviewed_source_dates','date_validation','meeting_date','catalog_date','catalog_dates','catalog_year_strings','catalogue_year_basis','source_topics','collection_topic_coverage'])+
   (evidence.governing_date?storedFields({Governing_date:evidence.governing_date,Date_basis:evidence.date_basis,Date_value:evidence.date_value}):'')+
   (x.fields?.date_notes?.length?sub('Date evidence and uncertainty',x.fields.date_notes):'')+
   (x.fields?subjectEvidence(x.fields):'')||'<p>No dates or subjects recorded.</p>')+
  section('Text &amp; OCR <small>'+text+'</small>',
   '<p>'+fmt(row.characters)+' stored characters</p>'+pick(['text_validation','retrieval_text_extent','page_locator_kind'])+
   (row.text_pages?'<div id="storedPages" aria-live="polite"></div>':'<p>No text stored in the archive.</p>')+
   (pdf?scanPanel({doc:x.id},state.filter==='ocr'?state.q:'','OCR results · Search scanned pages')||'<small>Scan search unavailable on this Desk.</small>':''),
   'storedText')+
  section('Verification &amp; approval',review+storedFields({Metadata_status:row.metadata_status,Retrieval_status:row.retrieval_status,Semantic_status:row.semantic_status})+
   (evidence.limitations?.length?storedFields({Limitations:evidence.limitations}):'')+
   (x.fields?'<details><summary>Collection review &amp; citations</summary>'+fieldEvidence({...x.fields,information_dates:[]})+'</details>':'')+
   (approval?sub('Approval receipt',approval):'')+(m.collection_evidence?sub('Stored evidence',evidence):''))+
  section('Sources &amp; storage',storedFields({Archive_ID:row.id,Source_path:row.source_path,SHA256:row.sha256})+
   pick(['acquisition_collection','retrieved_at'])+
   '<h3>Publisher sources</h3>'+(x.urls.map(u=>'<p>'+safeUrl(u)+'</p>').join('')||'<p>No URL binding.</p>'))+
  section('Raw database record (JSON)','<p>SQLite · documents · '+fmt(Object.keys(row).length)+' columns · '+fmt(Object.keys(m).length)+' metadata fields</p>'+
   sub('Expanded metadata',m)+'<pre id="rawRecord" dir="ltr">'+esc(JSON.stringify(row,null,2))+'</pre>','storedRaw')+'</article>'
}

function bindStoredText(x){
 const text=$('#storedText'),pages=$('#storedPages')
 if(pages)text.ontoggle=async()=>{
  if(!text.open||pages.children.length)return
  pages.textContent='Loading archive text…'
  try{
   const {packet}=await api('reading',{doc:x.id})
   if(!pages.isConnected)return
   if(packet.sha256!==x.sha256)throw Error('Archive identity changed. Reopen this record.')
   const sections=Object.entries(packet.sections).filter(([,s])=>s.trim())
   if(!sections.length)throw Error('No text found in the stored sections.')
   const label=/\.pdf$/i.test(x.source_path)?'Page':'Section'
   pages.innerHTML='<label>Stored text<select aria-label="Stored text section">'+sections.map(([n],i)=>
    '<option value="'+i+'">'+label+' '+esc(n)+'</option>').join('')+'</select></label><pre dir="auto"></pre>'
   const picker=pages.querySelector('select')
   picker.onchange=()=>{pages.querySelector('pre').textContent=sections[picker.value][1]}
   picker.onchange()
  }catch(e){pages.textContent=e.message}
 }
 if(state.filter==='ocr'){
  text.open=true
  text.querySelector('.scanToggle')?.click()
 }
}

async function viewStored(id,back){
 const title='Stored fields · '+id
 const goBack=back?'<button class="link" id="backToResults">← Final results</button>':''
 const show=body=>{
  openDialog(title,goBack+body)
  if(back)$('#backToResults').onclick=back
 }
 show('<p role="status" id="recordLoading">Loading stored fields…</p>')
 const pending=$('#recordLoading')
 try{
  const x=await api('detail',{entity:'archive',id,stored:1})
  if(!pending.isConnected||!drawer.open)return
  if(x.sealed)return show('<h2>'+esc(x.city)+'</h2><p>Sealed original. No file access.</p>')
  if(!x.stored)throw Error('Restart Collection Desk to load stored fields.')
  show(storedRecord(x))
  bindStoredText(x)
 }catch(e){
  if(!pending.isConnected||!drawer.open)return
  show('<p role="alert">'+esc(e.message)+'</p><button id="retryStored" class="secondary">Try again</button>')
  $('#retryStored').onclick=()=>viewStored(id,back)
 }
}

async function details(entity,id){
 if(entity==='archive')return viewStored(id)
 const x=await api('detail',{entity,id})
 let html='<h2>'+esc(x.city)+'</h2>'
 if(entity==='authority'){
  const b=x.baseline,early=b.council_audit_scope.startsWith('earlier')
  html+='<p>'+esc(x.he)+' · '+id+'</p>'+safeUrl(x.home)+'<h3>Archive at checkpoint '+data.checkpoint+'</h3>'+line('Documents',fmt(x.archive_count))+line('With text',fmt(x.searchable))+
   '<h3>Open evidence checks</h3><p>One dated sitting covers a council year. Recent planning and programme checks cover 2023 onward.</p>'
  for(const [k,label] of Object.entries(kinds)){
    const years=x.open[k]
    html+=line(label,early&&!['planning','programme'].includes(k)?'Outside grid':years?(years[0]===0?'No recent original':years.join(', ')):'Covered in grid')
  }
  if(b.fy2025_exact_candidate_gap_reason)html+='<p>'+esc(b.fy2025_exact_candidate_gap_reason)+'</p>'
  html+='<h3>Recorded years at checkpoint</h3>'+line('Planning',b.dedicated_plan_instruction_edition_years_verified||'—')+line('Work programme',b.municipal_work_programme_years_verified||'—')+line('Signed reports',b.signed_audited_statement_years_verified||'—')+
    (x.closed.length?sub('New evidence',x.closed):'')+'<div class="flex"><button class="primary" data-city="'+esc(x.city)+'" data-view="overview">Municipality overview</button><button class="secondary" data-view="runs" data-city="'+esc(x.city)+'">Collect</button><button class="secondary" data-view="sources" data-city="'+esc(x.city)+'">Sources</button>'+noteButton(x.city)+'</div>'
 }else if(entity==='issue'){
  html+=line(x.category,x.resolved?'Resolved':'Open')+'<p>'+esc(x.message)+'</p>'
  if(x.ref)html+='<button class="link" data-detail="'+esc(x.entity)+'" data-id="'+x.ref+'">Open '+esc(x.entity)+' #'+x.ref+' →</button>'
  html+=x.resolved?'<h3>Resolution</h3><p>'+esc(x.resolution)+'</p>':noteForm('',id)
 }else{
  html+='<h3 dir="auto">'+esc(x.title||'Untitled publisher link')+'</h3><p>'+safeUrl(x.url)+'</p>'
  if(entity==='item'){
    html+=documentLinks(x)+line('Stage',human(x.stage))+line('Next step',labels[x.step])+verifyButton(x)+line('Media',x.media)+line('File size',fmt(x.size)+' bytes')+'<p>'+esc(x.detail)+'</p>'
    if(x.doc)html+='<h3>Database record</h3><button class="link" data-detail="archive" data-id="'+esc(x.doc)+'">View stored fields →</button>'+line('ID',x.doc)+(x.archive?line('Sections with text',x.archive.text_pages+' / '+x.archive.pages)+line('Recorded role',x.archive.role||'Undetermined'):'<p>Archive binding needs rechecking.</p>')
    html+=sub('Original and checksum',x.path+'\n'+x.sha)+sub('Publisher links',x.locations)
    if(x.receipt)html+=sub('Verification receipt',JSON.parse(x.receipt))
    if(!x.sealed&&x.archiveEligibility?.archive_class){
    const a=x.archiveEligibility
    html+='<a class="readingLink" target="_blank" rel="noopener" href="/api/reading-original?doc='+encodeURIComponent(id)+'">Original ↗</a>'
    if(!x.fields)html+=line('Archive status',archiveName(a.archive_class))+line('Decision Desk',
       a.source_review_eligible?'Requires independent review, verified English and a governing date':'Archive only. Decision extraction is blocked.')
   }
   if(x.fields)html+=fieldEvidence(x.fields)+(x.stage==='held'?'<a class="readingLink" target="_blank" rel="noopener" href="/api/reading-original?item='+x.id+'">Original ↗</a>':'')
    else if(x.reviewed){
     html+='<h3>Verified classification</h3>'+line('Role',x.reviewed.role)+line('Issuer',x.reviewed.publisher)+
      line('Topics',x.reviewed.topics.join(', '))+line('Year based on',x.reviewed.year_field)+
      sub('Evidence and dates',x.reviewed)
    }
    if(x.reviews.length)html+=sub('Review steps',x.reviews)
    if(x.extraction)html+=sub('Candidate text location',x.extraction)
  }else{
    html+=line('Route',human(x.kind))+line('Status',human(x.status))+line('Last monitor check',date(x.last))+line('Next eligible',x.status!=='ready'?'On hold':x.due>Date.now()/1000?date(x.due):data.paused?'When resumed':'Due')+
    sub('Discovery evidence',JSON.parse(x.proof))
    if(x.kind==='register'&&x.status==='ready'){
      html+='<button class="primary" data-register="'+esc(x.url)+'" data-city="'+esc(x.city)+'">Collect from this index</button>'
    }
  }
  if(x.events?.length)html+=sub('History',x.events)
  html+='<div class="flex">'+noteButton(x.city,entity,id)+'<button class="secondary" data-view="overview" data-city="'+esc(x.city)+'">Municipality overview</button></div>'
 }
 openDialog(human(entity)+' #'+id,html)
}
function noteForm(city,resolve='',entity='',ref=''){
 return '<form id="noteForm"><h3>'+(resolve?'Record a resolution':'Log an issue')+'</h3><p>This changes the local issue log only. Coverage requires verified archive evidence.</p>'+
  (!resolve?'<label>Municipality<select name="city" required>'+cityOptions(city,'Select a municipality')+'</select></label>':'')+
  '<input name="resolve" type="hidden" value="'+resolve+'"><input name="entity" type="hidden" value="'+entity+'"><input name="ref" type="hidden" value="'+ref+'">'+
  '<label>'+(resolve?'What resolved the issue?':'What is missing or broken?')+'<textarea name="message" minlength="3" maxlength="1600" required rows="5"></textarea></label><p id="noteError" role="alert"></p><button class="primary">'+(resolve?'Mark resolved':'Save issue')+'</button></form>'
}
function explain(){
 openDialog('Collection guide','<h2>Reading this desk</h2><p>The archive count comes directly from the database. The four cards follow the checkpoint register queue and later monitored files. They overlap.</p>'+
 '<h3>Downloaded</h3><p>Distinct file hashes, including deliveries awaiting format checks. Links to the same bytes count once.</p><h3>Processed</h3><p>Files with extraction packets or searchable archive text. Extraction can still require OCR and review.</p>'+
 '<h3>Verified</h3><p>A passed import receipt from the historical register queue or a completed source and text review in the new workflow. It does not certify every page.</p>'+
 '<h3>Stored in DB</h3><p>Matching originals with an archive ID. Legacy originals may lack searchable text. New additions must pass a database readback first.</p>'+
 '<h3>Coverage</h3><p>Minutes, budgets and signed statements use the later 194 municipalities. Planning and work programmes cover all 224. Blank years mean that evidence has not been confirmed.</p>'+
 '<h3>Controls</h3><p>Choose Collect to configure, preview or stop work. Opening the desk never starts collection. Use the review workflow for independent source and text checks. Only verified items can be stored.</p>')
}
function go(view,filter='',city){
 if(state.view==='simple'){
  location.assign(view==='runs'?'/#collect':view==='documents'?'/'+(Object.keys(docFilters).find(k=>docFilters[k]===filter)||'#review'):'/?full')
  return
 }
 const cities=view==='documents'&&state.view==='documents'&&city===undefined?state.cities:undefined
 city??=state.city
 clearTimeout(queryTimer)
 documentSelection.clear()
 if(drawer.open)drawer.close()
 history.replaceState(null,'',location.pathname+(view==='runs'?'#collect':view==='registry'?(city?'?city='+encodeURIComponent(city):'')+'#registry':'?full'))
 state={view,city,filter,q:'',year:'',family:'',offset:0}
 if(cities)state.cities=cities
 window.scrollTo(0,0);show()
}
document.addEventListener('click',async e=>{
 if(e.target.closest('a.readingLink,[data-verify],[data-classification],[data-select-review]'))return
 const b=e.target.closest('[data-detail],[data-view],button')
 if(!b)return
 const d=b.dataset
 try{
  if(d.view)go(d.view,d.filter,d.city)
  else if(d.detail||b.closest('[data-detail]')){const row=b.closest('[data-detail]').dataset;await details(row.detail,row.id)}
  else if(b.id==='retryOpen')await openDesk()
  else if(b.id==='refresh')await (state.view==='runs'&&$('#runForm')?refreshRuns():show())
  else if(b.id==='help'||b.id==='explain')explain()
  else if(b.id==='close')drawer.close()
  else if(b.id==='clear')go(state.view,'','')
  else if(b.id==='newNote'||d.note!==undefined)openDialog('Local issue log',noteForm(d.note||state.city,'',d.entity,d.ref))
  else if(d.page){
   state.offset+=Number(d.page)
   await showList()
   if(state.view==='documents')$('#results')?.scrollIntoView()
   else window.scrollTo(0,0)
  }
 }catch(err){report(err)}
})
document.addEventListener('change',e=>{
 const k=e.target.id
 if(k==='city')go(state.view,state.filter,e.target.value)
 else if(['filter','year','family'].includes(k)){state[k]=e.target.value;state.offset=0;showList()}
})
document.addEventListener('input',e=>{
 if(e.target.id==='search'){clearTimeout(queryTimer);state.q=e.target.value;state.offset=0;queryTimer=setTimeout(showList,230)}
})
document.addEventListener('submit',async e=>{
 if(e.target.id!=='noteForm')return
 e.preventDefault()
 try{await api('note',{},Object.fromEntries(new FormData(e.target)));drawer.close();go('issues')}
 catch(err){$('#noteError').textContent=err.message}
})
// Direct links should also work when the desk is already open in this tab.
window.addEventListener('hashchange',()=>{
 if(state.view==='simple')return
 const filter=docFilters[location.hash]
 if(filter)go('documents',filter,'')
 else if(location.hash==='#registry')go('registry')
 else if(location.hash==='#collect')go('runs','','')
 else if(!location.hash)go('overview','','')
})
$('#pin').innerHTML=icon('pin');$('#refresh').innerHTML=icon('refresh')
async function openDesk(){
 await show()
 if(!data||$('#retryOpen'))return
 const work=new URLSearchParams(location.search).get('work')
 if(state.view==='runs'&&work&&/^\d+$/.test(work)){
  const card=$('[data-work="'+work+'"]')
  if(card){
   collectionView('work')
   card.scrollIntoView({block:'center'})
  }else if(runsData.runs.some(j=>j.batch===Number(work))){
   $('#historyBatch').value=work
   $('#historyFilter').value=$('#historyStatus').value=''
   filterHistory()
   collectionView('results')
  }
 }
 const doc=new URLSearchParams(location.search).get('archive')
 if(doc)return details('archive',doc)
 const proposal=new URLSearchParams(location.search).get('proposal')
 if(proposal&&/^\d+$/.test(proposal))return openProposal(Number(proposal))
}
// Keep existing full-desk deep links and give the default view a distinct URL.
if(!location.search&&!location.hash)history.replaceState(null,'','/?simple')
if(new URLSearchParams(location.search).has('simple'))openSimpleDesk()
else openDesk().catch(report)
setInterval(()=>{
 if(!document.hidden&&!drawer.open&&state.view==='overview'){
  if($('#overviewTrigger details[open]'))refreshOverviewSchedule()
  else show()
 }
},60000)

// A second entry point to the same local controller. Keep its selection, consent
// and polling separate from full-desk drafts, saved keys and scheduled work.
function openSimpleDesk(){
 state.view='simple'
 document.body.classList.add('simpleMode')
 document.title='Simple collection desk'
 $('#deskSwitch').textContent='Full desk ↗'
 screenEl.replaceChildren($('#simpleTemplate').content.cloneNode(true))
 screenEl.removeAttribute('aria-live')
 const form=$('#simpleForm'), fields=form.elements, picked=new Set()
 const draftKey='collection.simple.scope', sol='gpt-6.2-sol'
 const years=Array.from({length:currentYear-2018},(_,i)=>currentYear+1-i)
 const yearOptions=value=>years.map(y=>'<option'+(value===y?' selected':'')+'>'+y+'</option>').join('')
 fields.start.innerHTML=yearOptions(2023)
 fields.end.innerHTML=yearOptions(currentYear)
 const batchId=()=>Number(new URLSearchParams(location.search).get('batch'))||0
 const current=()=>batches.get(batchId())
 const live=j=>activeRuns.includes(j.status)
 const period=s=>s.start===s.end?String(s.start):s.start+'–'+s.end
 const pendingCount=j=>j.fieldCounts?.approval??j.waitingMerge??0
 const awaitingStorage=j=>j.fieldCounts?.storage??j.awaitingStorage??0
 const heldCount=j=>j.fieldCounts?.held??j.heldReviews??0
 const coverageGap=j=>finishedBuild(j)&&(j.status==='incomplete'||unassessed(j))
 const filters={active:live,pending:pendingCount,held:heldCount,storage:awaitingStorage,
  reviewFailed:j=>j.fieldCounts?.failed,uncertain:j=>j.fieldCounts?.uncertain,coverage:coverageGap,attention:j=>runIssue(j)}
 const runIssue=j=>['failed','incomplete'].includes(j.status)||j.resumeBlocked||j.failures
 const matches=(c,q)=>[c.city,c.he,c.code].some(t=>String(t??'').toLowerCase().includes(q))
 const error=e=>{report(e);$('#error').scrollIntoView({block:'nearest'})}
 let selectedOnly=false, batches=new Map(), shown=5, visibleJobs=25, busy=false, loading=false, generation=0
 let towns=[],matchesShown=[],blocked='Connecting to the Desk…'
 const previewButton=$('#simplePreview')
 function updateForm(){
  const n=picked.size
  $('#simplePicked').textContent=selectedOnly?'Show all':fmt(n)+' selected'
  $('#simplePicked').disabled=!n
  $('#simplePicked').setAttribute('aria-pressed',String(selectedOnly))
  $('#simpleClear').disabled=!n
  $('#simpleAll').disabled=!matchesShown.some(c=>!picked.has(c.city))
  fields.end.setCustomValidity(+fields.start.value>+fields.end.value?'Choose an end year on or after the start year.':'')
  const all=fields.documents.value==='all'
  $('#simplePublisherOption').hidden=!all||!runsData?.publisherNetwork
  $('#simpleHint').textContent=all?'Searches official sites for new links. No document or credit cap. Only verified years qualify.':
   'Checks known municipal sources once, skips saved URLs and requires a verified year.'
  previewButton.disabled=!!blocked||!n||busy||!connection.hidden
  previewButton.innerHTML=busy?'Checking '+cityCount(n)+'…':'Preview collection '+icon('arrow')
 }
 function saveDraft(){
  try{sessionStorage.setItem(draftKey,JSON.stringify({cities:[...picked],start:+fields.start.value,end:+fields.end.value,limit:fields.documents.value}))}catch{}
  updateForm()
 }
 function cities(){
  const q=$('#simpleFind').value.trim().toLowerCase()
  matchesShown=towns.filter(c=>(!selectedOnly||picked.has(c.city))&&matches(c,q))
  $('#simpleAll').textContent=q?'Select matches ('+matchesShown.length+')':'Select all '+towns.length
  $('#simpleAll').hidden=selectedOnly
  $('#simpleCities').innerHTML=matchesShown.map(c=>`<label><input type="checkbox" value="${esc(c.city)}" ${picked.has(c.city)?'checked':''}>
   <span>${esc(c.city)}</span><bdi>${esc(c.he)}</bdi></label>`).join('')||'<p>No municipalities match this search.</p>'
  $('#simpleCities').scrollTop=0
  updateForm()
 }
 $('#simpleFind').oninput=cities
 $('#simpleFind').onkeydown=e=>{
  if(e.key!=='Enter')return
  e.preventDefault()
  if(matchesShown.length===1)$('#simpleCities input').click()
 }
 $('#simpleCities').onchange=e=>{
  const box=e.target
  if(box.checked)picked.add(box.value)
  else picked.delete(box.value)
  if(selectedOnly){selectedOnly=!!picked.size;cities()}
 }
 $('#simplePicked').onclick=()=>{selectedOnly=!selectedOnly;$('#simpleFind').value='';cities()}
 $('#simpleAll').onclick=()=>{for(const c of matchesShown)picked.add(c.city);cities();saveDraft()}
 $('#simpleClear').onclick=()=>{picked.clear();selectedOnly=false;cities();saveDraft()}
 // Search isn't part of the scope. Replacing button text on search blur
 // between pointerdown and pointerup can swallow the first click in WebKit.
 form.onchange=e=>{if(e.target.id!=='simpleFind')saveDraft()}

 function scope(all=fields.documents.value==='all',start=+fields.start.value,end=+fields.end.value){
  return {start,end,mode:'new',lanes:stageSets.all,
   ...(all&&runsData?.publisherNetwork&&fields.publisherNetwork.checked?{publisherNetwork:true}:{}),
   ...(all?{workflow:'complete',provider:'codex',model:sol,effort:'low',broad:true}:
    {workflow:'quick',documents:Number(fields.documents.value)}),
   undated:true,requireYear:true,fieldReview:true,agentReview:true,reviewBeforeMerge:true,
   sectional:true,completeArchive:true,classModel:'codex:'+sol,classEffort:'low',catalogueModel:sol,
   ...(runsData.agentOcr&&runsData.localOcr?{scanOcr:true,ocrMode:'local'}:{}),archiveMode:'manual'}
 }
 function preview(r,s,followup=0){
  const ready=r.rows.filter(t=>!t.skip).map(t=>t.city),skipped=r.rows.filter(t=>t.skip)
  const reasons=new Map()
  for(const t of skipped)reasons.set(t.skip,(reasons.get(t.skip)||0)+1)
  const summary=[...reasons].map(([reason,n])=>esc(reason)+(reasons.size>1?' ('+fmt(n)+')':'')).join(' · ')
  const count=ready.length
  const total=s.workflow==='quick'?'Up to '+fmt(s.documents*count)+(s.documents*count===1?' document':' documents')+(count>1?' · '+fmt(s.documents)+' per municipality':''):
   'All available documents · no limit'
  const names=count===1?esc(ready[0]):cityCount(count)
  openDialog('Collection preview',`<div id="simplePlan">
   ${followup?'<p>Coverage follow-up for collection #'+followup+' · New official links only</p>':''}
   <h2>${count?names:'Nothing to start'}</h2>
   ${count>1?'<details><summary>See included municipalities</summary>'+ready.map(esc).join(' · ')+'</details>':''}
   ${skipped.length?`<details class="simpleNotice" ${!count&&skipped.length<=3?'open':''}><summary>${fmt(skipped.length)} skipped · ${summary}</summary>
    ${skipped.map(t=>'<p><b>'+esc(t.city)+'</b> · '+esc(t.skip)+'</p>'+(t.exclusions?exclusionDetails(t):'')).join('')}</details>`:''}
   ${count?`<div class="simpleReceipt">
    <strong>${esc(total)}</strong><p>${period(s)} · New documents only</p>
    <p>${r.counts.register||r.counts.file?
     fmt(r.counts.register)+(r.counts.register===1?' index':' indexes')+' and '+fmt(r.counts.file)+(r.counts.file===1?' file link':' file links')+' ready now. New links may appear during collection.':
     'No known links are ready. Searching official sites can use credits even if it finds no new documents.'}</p>
    ${s.model?'<p>Includes search planning and up to '+fmt(r.discoveryRounds)+' additional searches per municipality.</p>':''}
    ${s.publisherNetwork?'<p><b>Other publishing bodies</b> · '+publisherTerms+'</p>':''}
   </div>
   <h3>Signed-in Codex</h3>
   <p>OpenAI receives public originals and extracted text for two independent readings. This uses your account allowance and may spend credits. There is no credit cap.</p>
   <p>No API key, paid web search or paid OCR. Only documents with a verified year in range qualify.</p>
   <label class="simpleConsent"><input type="checkbox" id="simpleArchive"><span>Automatically archive eligible results with extra checks<small>Includes verified and context-only records. Context stays out of decision extraction. Signed-in Codex checks disputed PDFs and audits about 5% of automatically archived PDFs at high reasoning, using up to one extra turn per selected PDF. Leave unchecked for manual approval.</small></span></label>
   <p id="simpleAccess" role="status">Checking Codex sign-in…</p>`:''}
   <div class="flex"><button class="secondary" id="simpleEdit">Edit selection</button>
    ${count?'<button class="primary" id="simpleStart" disabled>Start with Codex</button>':''}</div></div>`)
  $('#simpleEdit').onclick=()=>drawer.close()
  if(!count)return
  const start=$('#simpleStart'),access=$('#simpleAccess')
  postRun({action:'models'}).then(d=>{
   if(!d.models.some(m=>m.name===sol&&m.efforts.includes('low')))throw Error('Sol Low is unavailable on this Codex account. Check access in the full desk.')
   access.textContent='Signed in · Sol Low · Astra Low for critical PDF conflicts'
   start.disabled=false
  }).catch(e=>{access.textContent=e.message;access.setAttribute('role','alert')})
  start.onclick=async()=>{
   if(busy||start.disabled||!drawer.open)return
   const archive=$('#simpleArchive').checked
   const request={action:'start',cities:ready,spec:{...s,archiveMode:archive?'eligible':'manual'},
    ...(s.publisherNetwork?{allowPublishers:true}:{}),
    ...(archive?{authorizeArchive:'eligible',checkPending:true,sampleArchive:true}:{}),shareOriginals:true,allowStore:false,allowCodex:true}
   busy=true
   updateForm()
   $('#close').disabled=true
   for(const el of $('#simplePlan').querySelectorAll('button,input'))el.disabled=true
   start.textContent='Starting…'
   try{
    if(followup){
     const fresh=await api('runs')
     const eligible=coveragePlan(followup,fresh).targets
     if(fresh.paused||ready.some(city=>!eligible.some(j=>j.city===city&&j.spec.start===s.start&&j.spec.end===s.end)))
      throw Error('Coverage changed. Review the latest work before starting another search.')
    }
    const result=await postRun(request)
    drawer.close()
    if(!followup){picked.clear();selectedOnly=false;$('#simpleFind').value='';cities();saveDraft()}
    showBatch(result.batch)
   }catch(e){
    // A lost response is ambiguous. Invalidate the preview and reconcile on GET.
    drawer.close()
    error(e)
   }finally{
    $('#close').disabled=false
    busy=false
    updateForm()
    refresh(true)
   }
  }
 }
 form.onsubmit=async e=>{
  e.preventDefault()
  if(previewButton.disabled||!form.reportValidity())return
  const spec=scope(),chosen=[...picked]
  $('#error').hidden=true
  busy=true
  $('#simpleScope').disabled=true
  updateForm()
  try{
   const result=await postRun({action:'preview',spec,cities:chosen})
   if(!batchId())preview(result,spec)
  }catch(e){error(e)}
  finally{busy=false;$('#simpleScope').disabled=false;updateForm()}
 }

 function indexBatches(d){
  batches=new Map()
  for(const j of d.runs){
   const id=j.batch||j.id
   if(!batches.has(id))batches.set(id,{id,jobs:[],active:0,paused:0,finished:0,failed:0,incomplete:0,stopped:0,
    downloaded:0,stored:0,pending:0})
   const b=batches.get(id),f=j.fieldCounts
   b.jobs.push(j)
   if(live(j))b.active++
   else if(Object.hasOwn(b,j.status))b[j.status]++
   b.downloaded+=j.results.deliveries
   b.stored+=f?.stored??j.results.imports
   b.pending+=pendingCount(j)
  }
  for(const b of batches.values()){
   const j=b.jobs[0]
   b.title=b.jobs.length===1?j.city:cityCount(b.jobs.length)
   b.subtitle='#'+b.id+' · '+date(j.created)+' · '+period(j.spec)
   const group=d.groups.find(g=>g.batch===b.id)
   b.partial=group?.total>b.jobs.length
   b.extraCosts=group?.extraCosts||[]
   const states=new Map()
   for(const job of b.jobs)states.set(job.status,(states.get(job.status)||0)+1)
   b.status=[...states].map(([k,n])=>fmt(n)+' '+k).join(' · ')
   b.working=b.jobs.reduce((n,j)=>n+(j.fieldCounts?.working||0),0)
   b.jobs.sort((a,z)=>Number(live(z))-Number(live(a))||a.city.localeCompare(z.city))
  }
 }
 function progress(b){
  const ended=b.finished+b.incomplete+b.failed+b.stopped
  return `<div class="simpleProgress"><span>${esc(b.status)}</span>
   ${b.working?'<small>'+fmt(b.working)+(b.working===1?' document':' documents')+' being classified</small>':''}
   ${b.jobs.length>1&&(b.active||b.paused)?`<progress aria-label="Municipalities that finished or stopped" value="${ended}" max="${b.jobs.length}"></progress>`:''}
   ${b.partial?'<small>Counts cover visible runs only.'+(b.extraCosts.length?' Usage includes hidden runs.':'')+'</small>':''}</div>`
 }
 function historyRows(){
  const ordered=[...batches.values()].sort((a,b)=>Number(!!b.active)-Number(!!a.active)||b.id-a.id)
  $('#simpleActive').textContent=runsData.active?'· '+cityCount(runsData.active)+' active':''
  $('#simpleReview').hidden=!runsData.mergeCount
  $('#simpleReview').textContent='Review all pending ('+fmt(runsData.mergeCount)+')'
  $('#simpleStorage').hidden=!runsData.storageCount
  $('#simpleStorage').textContent=fmt(runsData.storageCount)+' awaiting storage'
  const markup=ordered.slice(0,shown).map(b=>`<a class="simpleRow" href="/?simple&amp;batch=${b.id}" data-batch-link="${b.id}">
   <div><strong>${esc(b.title)}</strong><small>${esc(b.subtitle)}</small></div>
   ${progress(b)}
   <div class="simpleTotals"><strong>${fmt(b.stored)} stored</strong>
    <small>${b.pending?fmt(b.pending)+' pending review':b.jobs[0].spec.history?'From saved files':fmt(b.downloaded)+' downloaded'}</small></div>
    ${icon('right')}</a>`).join('')
  $('#simpleList').innerHTML=markup||'<p class="empty">Your collections will appear here.</p>'
  $('#simpleMore').hidden=shown>=ordered.length
 }
 function showBatch(id){
  history.pushState(null,'',id?'/?simple&batch='+id:'/?simple#collections')
  changeView()
 }
 function changeView(){
  visibleJobs=25
  $('#simpleLookup').value=''
  $('#simpleState').value=''
  $('#simpleHome').hidden=!!batchId()
  $('#simpleBatch').hidden=!batchId()
  $('#deskSwitch').href=batchId()?'/?work='+batchId()+'#collect':'/#collect'
  if(batchId())renderBatch()
  else if(runsData)historyRows()
  if(!batchId()&&location.hash==='#collections')$('#collections').scrollIntoView()
  else window.scrollTo(0,0)
  if(batchId())$('#simpleTitle').focus({preventScroll:true})
 }
 $('#simpleList').onclick=e=>{
  const link=e.target.closest('[data-batch-link]')
  if(!link||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return
  e.preventDefault()
  showBatch(Number(link.dataset.batchLink))
 }
 $('#simpleBack').onclick=e=>{
  if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return
  e.preventDefault()
  showBatch(0)
 }
 window.addEventListener('popstate',changeView)
 $('#simpleMore').onclick=()=>{shown+=10;historyRows()}
 $('#simpleReview').onclick=()=>openMergeList().catch(error)
 $('#simpleStorage').onclick=()=>openMergeList(0,'storage').catch(error)

 function showJobs(){
  const b=current()
  if(!b)return
  const q=$('#simpleLookup').value.trim().toLowerCase(),status=$('#simpleState').value
  const jobs=b.jobs.filter(j=>(!q||matches(towns.find(c=>c.city===j.city)||j,q))&&
   (!status||(filters[status]?filters[status](j):j.status===status)))
  const markup=jobs.slice(0,visibleJobs).map(j=>{
   const f=j.fieldCounts,pending=pendingCount(j),held=heldCount(j),storage=awaitingStorage(j)
   const counts=[[j.results.deliveries,'downloaded'],[f?.stored??j.results.imports,'stored'],[pending,'pending review'],
    [held,'held'],[f?.uncertain,'unconfirmed'],[f?.failed,'failed reviews'],[storage,'awaiting storage'],[j.failures,'step errors']]
    .filter(([n])=>n).map(([n,k])=>fmt(n)+' '+(n===1?k.replace(/s$/,''):k))
   const warning=f?.uncertain?'Unconfirmed submission '+(f.unconfirmedItems||[]).map(i=>'#'+i).join(', ')+'. Check activity before retrying. No automatic retry.':
    j.status==='paused'?'Paused · '+(j.resumeBlocked||j.message||'Check the full desk before resuming.'):''
   const activity=status==='attention'||status==='reviewFailed'||status==='uncertain'||status==='failed'||
    (f?.uncertain&&!['held','pending','storage'].includes(status))
   const tone=live(j)?'blue':j.status==='failed'?'fail':j.status==='paused'||j.status==='incomplete'?'warn':j.status==='stopped'?'neutral':''
   return `<article class="simpleJob">
    <div><strong>${esc(j.city)}</strong> ${pill(human(j.status),tone)}
     <small>${counts.join(' · ')||'No new files yet'}</small></div>
    <div class="simpleMessage" dir="auto">${esc(warning||j.resumeBlocked||j.message||'')}
     ${unassessed(j)?'<small>Coverage unassessed</small>':''}
     ${j.due>0&&live(j)?'<small>Next check · '+esc(date(j.due))+'</small>':''}</div>
    <div class="simpleTools">
     ${activity?`<button class="link" data-activity="${j.id}">Activity</button>`:
       pending&&!['held','storage'].includes(status)?`<button class="link" data-pending="${j.id}">Review (${fmt(pending)})</button>`:
       storage&&status!=='held'?`<button class="link" data-storage="${j.id}">Storage (${fmt(storage)})</button>`:
       held?`<button class="link" data-held="${j.id}">Held (${fmt(held)})</button>`:
       runIssue(j)||f?.failed?`<button class="link" data-activity="${j.id}">Activity</button>`:''}
     ${j.spec.publisherNetwork?'<button class="link" data-publishers="'+j.id+'">Publishing bodies</button>':''}
     <button class="secondary" data-files="${j.id}">Documents</button>
    </div></article>`
  }).join('')
  $('#simpleJobs').innerHTML=markup||'<p class="empty">No matching municipalities.</p>'
  $('#simpleNext').hidden=jobs.length<=visibleJobs
 }
 $('#simpleLookup').oninput=$('#simpleState').onchange=()=>{visibleJobs=25;showJobs()}
 $('#simpleNext').onclick=()=>{visibleJobs+=25;showJobs()}
 async function reviewJob(j){
  if(pendingCount(j)!==1)return openMergeList(j.id)
  // For one proposal, go straight to its evidence and the usual approval checks.
  openDialog('Review before merge','<p id="simpleOpening" role="status">Loading proposal…</p>')
  const panel=$('#simpleOpening'),mounted=()=>panel.isConnected&&drawer.open
  try{
   const {rows}=await api('merge',{run:j.id,status:'pending',progress:1})
   if(!mounted())return
   if(rows.length===1&&!rows[0].pdfCheck&&!rows[0].comparison)await openProposal(rows[0].item,j.id,'','',mounted)
   else await openMergeList(j.id)
  }catch(e){if(mounted())panel.textContent=e.message}
 }
 $('#simpleJobs').onclick=e=>{
  const el=e.target.closest('button')
  if(!el)return
  if(el.dataset.publishers)return publisherReport(el.dataset.publishers)
  const j=current()?.jobs.find(j=>j.id===Number(el.dataset.pending||el.dataset.held||el.dataset.storage||el.dataset.files||el.dataset.activity))
  if(!j)return
  if(el.dataset.activity)return showConsole(j.id)
  if(el.dataset.files)finalResults(j).catch(error)
  else if(el.dataset.pending)reviewJob(j).catch(error)
  else openMergeList(j.id,el.dataset.storage?'storage':'held').catch(error)
 }

 // Other providers, schedules and interrupted paid requests retain the full
 // desk's confirmation and recovery controls.
 function canResume(j){
  const s=j.spec
  return s.agentReview&&s.classModel==='codex:'+sol&&!usesAPI(s)&&!s.webProvider&&
   ['quick','complete'].includes(s.workflow)&&s.mode==='new'&&s.requireYear&&s.lanes.includes('file')&&
   !s.history&&!s.finishSaved&&!s.codexFallback&&!j.needsKey&&
   !j.retryDiscovery&&!j.resumeBlocked&&!j.fieldCounts?.uncertain&&j.reviewRemaining!==0&&
   !j.classificationRecovery?.retry&&!j.classificationRecovery?.citation
 }
 // A previous gap is historical evidence, not permission to repeat newer work.
 function coveragePlan(id,d){
  const group=d.groups.find(g=>g.batch===id)
  const jobs=d.runs.filter(j=>j.batch===id)
  const gaps=jobs.filter(coverageGap)
  // An older run updated recently may be visible without the newer collection
  // that superseded it. Only suggest a follow-up with sufficient history.
  const ended=d.runs.filter(j=>!live(j)&&j.status!=='paused')
  const cutoff=ended.length>=500?Math.min(...ended.map(j=>j.updated)):0
  function exclusion(j){
   const s=j.spec,first=jobs[0].spec
   const other=d.runs.filter(x=>x.city===j.city&&x.id!==j.id)
   if(other.some(x=>x.id>j.id&&x.spec.lanes.includes('file')&&x.spec.end>=s.start&&x.spec.start<=s.end))
    return 'with newer searches'
   if(other.some(x=>live(x)||x.status==='paused'))return 'with active or paused work'
   if(j.created<cutoff||group?.total>jobs.length||d.deletedResults?.some(x=>x.city===j.city&&x.id>j.id))
    return 'with incomplete history'
   if(s.start!==first.start||s.end!==first.end||s.outsideWeb||s.webProvider||s.seed||s.gap||s.onlySeed||
      s.fresh||s.articles||s.topics?.length||s.types?.length||s.families?.length||s.exclude?.length)
    return 'with custom settings'
  }
  const reasons=new Map()
  const targets=gaps.filter(j=>{
   const reason=exclusion(j)
   if(reason)reasons.set(reason,(reasons.get(reason)||0)+1)
   return !reason
  })
  const summary=[fmt(targets.length)+' eligible for another official search',
   ...[...reasons].map(([why,n])=>fmt(n)+' '+why)].join(' · ')
  return {gaps,targets,summary}
 }
 async function previewCoverage(id){
  if(busy||blocked||!connection.hidden)return
  busy=true
  $('#error').hidden=true
  $('#simpleFollow').disabled=true
  $('#simpleFollow').textContent='Checking coverage…'
  try{
   const {targets}=coveragePlan(id,await api('runs'))
   if(!targets.length)throw Error('No remaining eligible municipalities. Refresh to see newer work.')
   const {start,end}=targets[0].spec
   const spec=scope(true,start,end)
   if(targets.every(j=>j.spec.publisherNetwork)&&runsData?.publisherNetwork)spec.publisherNetwork=true
   else delete spec.publisherNetwork
   const result=await postRun({action:'preview',cities:targets.map(j=>j.city),spec})
   if(batchId()===id&&!drawer.open)preview(result,spec,id)
  }catch(e){error(e)}
  finally{busy=false;updateForm();if(batchId())renderBatch()}
 }
 function renderBatch(){
  const b=current()
  $('#simpleFilter').hidden=!b||b.jobs.length===1
  if(!b){
   $('#simpleTitle').textContent=runsData&&!busy?'Collection unavailable':'Loading collection…'
   $('#simpleDescription').textContent=runsData&&!busy?'Check older or hidden results in the full desk.':''
   for(const id of ['Actions','Jobs','Summary'])$('#simple'+id).replaceChildren()
   $('#simpleNext').hidden=true
   return
  }
  $('#simpleTitle').textContent=b.title
  $('#simpleDescription').textContent=b.subtitle
  const paused=b.jobs.filter(j=>j.status==='paused')
  const resumable=paused.length&&paused.every(canResume)&&!blocked&&!b.partial
  const active=b.jobs.some(j=>live(j)&&!['pausing','stopping'].includes(j.status))
  const buttons=[active&&!b.partial?'<button class="secondary" data-do="pause">Pause</button>':'',
   resumable?'<button class="primary" data-do="resume">Resume</button>':'',
   (paused.length&&!resumable)||b.partial?'<a class="secondary" href="/?work='+b.id+'#collect">Manage in full desk ↗</a>':'',
   (active||paused.length)&&!b.partial?'<button class="secondary" data-do="stop">Stop</button>':'']
  $('#simpleActions').innerHTML=buttons.join('')
  for(const el of document.querySelectorAll('#simpleActions button'))el.disabled=busy||!connection.hidden
  const sum=k=>b.jobs.reduce((n,j)=>n+(filters[k](j)||0),0)
  const counts=[[b.downloaded,'Downloaded'],[b.stored,'Stored'],[b.pending,'Pending review','pending'],
   [sum('held'),'Held','held'],[sum('reviewFailed'),'Failed reviews','reviewFailed'],[sum('uncertain'),'Unconfirmed','uncertain']]
  if(sum('storage'))counts.push([sum('storage'),'Awaiting storage','storage'])
  const {gaps,targets,summary}=coveragePlan(b.id,runsData)
  const coverage=gaps.length?`<div class="simpleCoverage">
    <div><strong>Coverage incomplete or unassessed · ${cityCount(gaps.length)}</strong>
    <small>${esc(summary)}</small></div>
    ${targets.length?'<button class="secondary" id="simpleFollow">Preview follow-up ('+fmt(targets.length)+')</button>':''}
    <a href="/?coverageBatch=${b.id}#collect">Inspect in full desk ↗</a></div>`:''
  // Keep the API equivalent out of the amount spent. It remains in Breakdown.
  const usage=[...b.jobs,...b.extraCosts],total={},reserved=usage.reduce((acc,j)=>acc+(j.charges?.reserved||0),0)
  for(const job of usage)for(const [key,value] of Object.entries(job.charges?.total||{})){
   if(key!=='equivalent')total[key]=(total[key]||0)+value
  }
  $('#simpleSummary').innerHTML=progress(b)+'<div class="simpleNumbers">'+counts.map(([v,k,filter])=>{
   const content=`<strong>${fmt(v)}</strong><small>${k}</small>`
   return filter&&v&&b.jobs.length>1?'<button data-status="'+filter+'">'+content+'</button>':'<div>'+content+'</div>'
  }).join('')+'</div><small class="costSoFar"><b>Estimated usage</b> · '+(usage.some(j=>!j.charges)?'On request':esc(costParts(total,reserved)))+' <button class="link" id="simpleCosts">Breakdown</button></small>'+coverage
  const follow=$('#simpleFollow')
  if(follow){
   follow.disabled=busy||!!blocked||!connection.hidden
   follow.onclick=()=>previewCoverage(b.id)
  }
  for(const el of document.querySelectorAll('#simpleSummary [data-status]'))el.onclick=()=>{
   $('#simpleLookup').value=''
   $('#simpleState').value=el.dataset.status
   $('#simpleState').onchange()
   $('#simpleFilter').scrollIntoView({block:'nearest'})
  }
  $('#simpleCosts').onclick=()=>showCosts(usage)
  showJobs()
 }
 $('#simpleActions').onclick=async e=>{
  const action=e.target.closest('button')?.dataset.do,b=current()
  if(!action||!b||busy||!connection.hidden||b.partial)return
  const target=b.jobs[0].batch?{batch:b.id}:{id:b.id,city:b.jobs[0].city}
  const paused=b.jobs.filter(j=>j.status==='paused')
  if(action==='resume'&&(!paused.length||!paused.every(canResume)||blocked))return
  const signature=action==='resume'&&resumeScope(target,runsData).signature
  const warning=action==='resume'?cityCount(paused.length)+' will continue. OpenAI receives public originals and text. Signed-in Codex has no credit cap. '+
   (paused.some(j=>j.spec.archiveMode!=='manual')?('Automatic archiving is enabled.'+(paused.some(j=>j.spec._checkPending)?' Additional signed-in PDF checks may use credits.':'')):'Results wait for your review.'):
   (action==='stop'?'This cannot be resumed. ':'')+'Saved work is kept. Requests already sent may still use credits.'
  if(!confirm(human(action)+' collection #'+b.id+' · '+b.title+'? '+warning))return
  $('#error').hidden=true
  busy=true
  renderBatch()
  try{
   if(action==='resume'){
    const fresh=resumeScope(target,await api('runs'))
    if(signature!==fresh.signature||fresh.blocked.length||!fresh.jobs.every(canResume))
     throw Error('The paused work changed. Check the updated collection before resuming.')
   }
   const result=await postRun({action,...target})
   if(result.skipped?.length)error(Error(result.skipped.map(x=>x.city+' · '+x.reason).join(' / ')))
  }catch(e){error(e)}
  finally{busy=false;refresh(true)}
 }

 function loadTowns(){
  towns=data.cities
  try{
   const v=JSON.parse(sessionStorage.getItem(draftKey))
   if(v){
    for(const c of towns)if(v.cities.includes(c.city))picked.add(c.city)
    if(years.includes(v.start)&&years.includes(v.end)){fields.start.value=v.start;fields.end.value=v.end}
    if([...fields.documents.options].some(o=>o.value===v.limit))fields.documents.value=v.limit
   }
  }catch{}
  cities()
 }
 async function refresh(force=false){
  if(!force&&(loading||busy||document.hidden||drawer.open))return
  const n=++generation
  loading=true
  $('#simpleRefresh').disabled=true
  try{
   if(!data){
    const d=await api('overview')
    if(n!==generation)return
    data=d
    loadTowns()
   }
   const d=await api('runs',runsData?{}:{catalog:1})
   if(n!==generation)return
   runsData=d
   if(d.classOptions)classificationRates=d.classOptions
   connection.hidden=true
   $('#status').textContent=d.paused?'Paused':'Connected'
   $('#status').className='badge'+(d.paused?' warn':'')
   $('#simpleTime').textContent='Updated '+new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'})
   blocked=d.paused?'Collection is paused for everyone. Open the full desk to check the pause.':
    !d.supervisedAgent||!d.agentCodex||d.sourceAgentPolicy!=='source-agent-5'||d.catalogueModel!==sol||!(d.catalogueReviewFormat>=10)?
    'This server needs Source Agent 5 with signed-in Codex. Use Open Simple Collection Desk.command when the existing Desk is stopped.':
    d.free<d.reserve?'Low disk space. Collection needs '+fmt(d.reserve)+' GB free.':''
   $('#simpleBlock').hidden=!blocked
   $('#simpleBlock').textContent=blocked
   renderOpinions(d.opinionBatch)
   if(d.opinionBatch&&!d.opinionBatch.finishedAt&&d.opinionBatch.activeCount==null){
    // Older running servers expose individual review jobs but no aggregate.
    api('verification').then(({jobs,opinionBatch})=>{
     if(n!==generation||opinionBatch?.batch!==d.opinionBatch.batch)return
     const rows=jobs.filter(j=>j.batch===opinionBatch.batch&&j.comparison!=null)
     if(rows.length===opinionBatch.total)
      renderOpinions({...opinionBatch,activeCount:rows.filter(j=>j.status==='working').length})
    }).catch(()=>{}) // Keep the last confirmed batch summary.
   }
   indexBatches(d)
   const focused=document.activeElement
   const selector=focused.closest('#simpleList,#simpleActions,#simpleJobs,#simpleSummary')&&['batch-link','do','files','pending','held','storage','activity','status'].find(k=>focused.hasAttribute('data-'+k))
   if(batchId())renderBatch()
   else historyRows()
   if(selector)$('[data-'+selector+'="'+focused.getAttribute('data-'+selector)+'"]')?.focus({preventScroll:true})
  }catch(e){
   if(n!==generation)return
   connection.hidden=false
   $('#lastContact').textContent=runsData?'Showing the last known status.':'Could not load collections.'
   $('#status').textContent='Offline'
   $('#status').className='badge warn'
   if(!runsData)$('#simpleList').innerHTML='<p class="empty">Could not load collections. Use Refresh to try again.</p>'
   for(const el of document.querySelectorAll('#simpleActions button,#simpleFollow'))el.disabled=true
  }finally{
   if(n===generation){
    loading=false
    $('#simpleRefresh').disabled=false
    updateForm()
   }
  }
 }
 $('#simpleRefresh').onclick=()=>refresh(true)
 drawer.addEventListener('cancel',e=>{if(busy)e.preventDefault()})
 drawer.addEventListener('close',()=>{if(!busy)refresh()})
 document.addEventListener('visibilitychange',()=>refresh())
 changeView()
 refresh()
 // The full history includes itemized usage. Never overlap requests, and leave
 // the queue alone when the tab is hidden or the operator is reading a dialog.
 setInterval(()=>refresh(),15000)
}

