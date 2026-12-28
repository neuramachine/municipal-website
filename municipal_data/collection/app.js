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
 const status=!body&&path==='runs'&&!params.catalog
 if(body&&!connection.hidden)throw Error('Live updates are disconnected. Wait for the current status before trying again.')
 let r,d
 try{
  r=await fetch('/api/'+path+'?'+new URLSearchParams(params),body?{method:'POST',headers:{'Content-Type':'application/json','X-Desk-Token':data.token},body:JSON.stringify(body)}:
   status?{signal:AbortSignal.timeout(15000)}:(['review-page','scan'].includes(path)||params.stored)?{headers:{'X-Desk-Token':data.token}}:{})
  d=await r.json()
 }catch(e){
  // A lost reply does not tell us whether a command ran. Never resend it.
  if(body)throw Error('No confirmation from the desk. Check the current status before trying again.')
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
  if(v==='runs'){await renderRuns(n);stamp()}
  else if(v==='overview'){screenEl.innerHTML=overview();setupOverviewTrigger();stamp()}
  else if(v==='registry'){await renderRegistry(n);stamp()}
  else{screenEl.innerHTML=(v==='sources'?registryTabs(false):'')+toolbar();await showList()}
 }catch(e){report(e)}
}

function openDialog(title,html){
 if(!connection.hidden)drawer.prepend(connection)
 $('#category').textContent=title;$('#detail').innerHTML=html
 if(!drawer.open)drawer.showModal()
 drawer.scrollTop=0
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
 const cities=view==='documents'&&state.view==='documents'&&city===undefined?state.cities:undefined
 city??=state.city
 clearTimeout(queryTimer)
 documentSelection.clear()
 if(drawer.open)drawer.close()
 history.replaceState(null,'',location.pathname+(view==='runs'?'#collect':view==='registry'?(city?'?city='+encodeURIComponent(city):'')+'#registry':''))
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
 const filter=docFilters[location.hash]
 if(filter)go('documents',filter,'')
 else if(location.hash==='#registry')go('registry')
 else if(location.hash==='#collect')go('runs','','')
 else if(!location.hash)go('overview','','')
})
$('#pin').innerHTML=icon('pin');$('#refresh').innerHTML=icon('refresh')
show().then(()=>{
 const doc=new URLSearchParams(location.search).get('archive')
 if(doc)return details('archive',doc)
 const proposal=new URLSearchParams(location.search).get('proposal')
 if(proposal&&/^\d+$/.test(proposal))return openProposal(Number(proposal))
}).catch(report)
setInterval(()=>{
 if(!document.hidden&&!drawer.open&&state.view==='overview'){
  if($('#overviewTrigger details[open]'))refreshOverviewSchedule()
  else show()
 }
},60000)

