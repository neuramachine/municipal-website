'use strict'
let verifyTimer
function classLink(id,archive=false){
 return '<button type="button" class="link classLink" data-classification="'+esc(id)+'" data-archive="'+archive+'">Classification</button>'
}
function fieldNames(fields){
 return fields.map(k=>({role:'document type',date:'date',title:'title',topics:'topics',text:'searchable text',classification:'classification'})[k]||k).join(', ')
}
// A delayed response must never reopen a closed drawer or replace a newer
// document, consent form or proposal. Poll only while this view is mounted.
function watchDrawer(anchor,refresh){
 const current=()=>drawer.open&&anchor.isConnected
 async function tick(){
  if(!current())return
  if(!document.hidden){
   try{
    const keep=await refresh(current)
    if(current())anchor.querySelector('.refreshError')?.remove()
    if(keep===false)return
   }catch(e){
    if(current()&&!anchor.querySelector('.refreshError')){
     const warning=document.createElement('small')
     warning.className='refreshError'
     warning.setAttribute('role','status')
     warning.textContent='Could not update. Retrying…'
     anchor.prepend(warning)
    }
   }
  }
  if(current())setTimeout(tick,2000)
 }
 setTimeout(tick,2000)
}
function stageText(step){
 return String(step||'').replace(/\bcited\b/,'· PDF passages ·').replace(/\bvisual\b/,'· Scanned pages ·')
  .replace(/\bdiagnosis\b/,'· Checking why the readings differ').replace(/\brecovery\b/,'· Stronger review ·')
  .replace(/\binitial\b/,'Classifying').replace(/\bindependent\b/,'Independent review')
  .replace(/\badjudicate\b/,'Checking differences').replace(/\bproof\b/,'Verifying text').replace(/\btopics (\d+-\d+)/,'Pages $1')
}
function pausedReview(job){
 return job?.status==='interrupted'&&job.runStatus==='paused'
}
function reviewProgress(job){
 if(!job)return ''
 if(pausedReview(job)&&job.attempts!=null)return 'Paused · '+job.message
 if(pausedReview(job))return 'Paused · '+(job.saved?fmt(job.saved)+' saved '+(job.saved===1?'reply':'replies'):'No saved reply')+' · Run #'+job.run
 if(job.status==='failed')return 'Operational failure · '+job.message
 if(job.status==='uncertain')return job.message
 if(job.status==='outside')return 'Skipped · '+job.message
 if(job.status==='working')return stageText(job.message)
 if(['queued','interrupted','needs review','held'].includes(job.status))return human(job.status)+' · '+(job.message==='unable_to_judge'?'Unable to confirm':job.message)
 return ''
}
function resumeReview(job){
 return '<button class="link classLink" data-resume-review="'+job.run+'">Continue processing #'+job.run+'…</button>'
}
function heldEvidence(job,rows,itemId){
 if(!['held','needs review'].includes(job?.status))return ''
 // Only the last decision on this job can explain its current hold.
 // Older disagreements may have been resolved by a later source check.
 const last=rows?.filter(r=>r.job===job.id).sort((a,b)=>b.callId-a.callId)[0]
 // Earlier versions paused on an empty scan transcript. The original
 // receipt still describes the failure even after the run moves on.
 const empty=last?.result==='Failed'&&last.emptyTranscript
 if(!empty&&(job.status!=='held'||!['Unresolved','Unconfirmed','Failed'].includes(last?.result)||!last.reason))return ''
 const reason=empty?'The reviewer returned no page transcriptions. Use Reclassify to retry this scan.':last.reason
 const notes=last.pageNotes||[]
 return '<div class="heldEvidence"><b>Why this file is held</b>'+
  '<p dir="auto">'+esc(reason)+'</p><small>No changes were imported from this review.</small>'+
  (job.diagnoseTarget?'<button class="primary" data-diagnose="'+job.id+'" data-run="'+job.run+
   '" data-document="'+Number(itemId)+'">Diagnose pages '+esc(job.diagnoseTarget.span)+'…</button>':'')+
  (notes.length?'<details><summary>Reviewer observations · '+fmt(notes.length)+' pages</summary>'+
    notes.map(n=>'<p>'+pageLink(itemId,n.page)+'<small dir="auto">'+esc(n.observation)+'</small></p>').join('')+'</details>':'')+
  '</div>'
}
function diagnosisSummary(rows,itemId,job){
 const latest=rows?.filter(r=>r.job===(job?.id??rows[0]?.job)&&r.diagnosis).sort((a,b)=>b.callId-a.callId)[0]
 if(!latest)return ''
 const d=latest.diagnosis
 const span=latest.step.split(' ')[1]
 const followup=rows.some(r=>r.job===latest.job&&r.callId>latest.callId&&r.step.startsWith('topics '+span+' recovery '))
 const flagged={initial:'First reading flagged',independent:'Independent reading flagged',both:'Both readings flagged',none:'No reading singled out'}
 const action=job?.outputLimit&&followup?'The diagnosis was saved. See reviewer history for the last completed check.':
  d.retry?(followup?'Stronger review requested. See the result in reviewer history.':'A stronger reading is eligible within the budget.'):
  'No retry. This review needs clearer source evidence.'
 return '<section class="reviewProgress diagnosisSummary"><b>Diagnosis · '+esc(d.cause)+'</b>'+
  '<small>AI assessment · '+esc(latest.model)+' · '+esc(latest.effort)+' · '+esc(flagged[d.fault])+'</small><p dir="auto">'+esc(d.reason)+'</p>'+
  '<div class="flex">'+d.pages.map(n=>pageLink(itemId,n)).join(' ')+'</div>'+
  '<details><summary>Source observations</summary><small dir="auto">'+esc(d.evidence)+'</small></details>'+
  '<small>'+action+'</small></section>'
}
function reviewerHistory(rows,itemId){
 if(!rows?.length)return ''
 const roles={initial:'First reading',independent:'Independent review',proof:'Text verification',adjudicate:'Adjudication',comparison:'Second opinion',diagnosis:'Source diagnosis'}
 const automatic=rows.filter(r=>r.automatic).length
 const title=automatic?'Automatic reviewer used · '+fmt(automatic)+' '+(automatic===1?'check':'checks'):'Reviewer history'
 const latest=[...rows].sort((a,b)=>b.callId-a.callId)
 const reported=rows.filter(r=>r.inputs!=null&&r.outputs!=null)
 const total=reported.reduce((sum,r)=>sum+r.inputs+r.outputs,0)
 const priced=reported.filter(r=>r.cost!=null)
 const usage=fmt(total)+' recorded tokens across all attempts'+
  (priced.length?' · ≈ $'+priced.reduce((sum,r)=>sum+r.cost,0).toFixed(4)+' API'+(priced.length<reported.length?' (partial)':''):'')+(reported.length<rows.length?' · '+fmt(rows.length-reported.length)+' awaiting usage or unreported':'')
 return '<details class="reviewerHistory"><summary>'+title+'</summary><small>'+usage+'</small><small>Latest activity first</small>'+latest.map(r=>{
  const span=r.step.match(/\b\d+-\d+\b/)?.[0]
  const original=span&&itemId&&r.step.startsWith('topics ')?pageLink(itemId,Number(span.split('-')[0])):''
  const role=(r.step.includes(' recovery ')?'Stronger review · ':r.step.includes(' visual ')?'Scan recheck · ':'')+(roles[r.phase]||human(r.phase))
  return '<section class="reviewProgress" data-review-index="'+Number(r.callId)+'"><b>'+esc((r.automatic?'Automatic reviewer · ':'')+role+(span?' · Pages '+span:'')+(r.step.includes(' cited ')?' · PDF passages':''))+'</b>'+
   '<small>'+esc((r.run?'Run #'+r.run:'Job #'+r.job)+' · '+date(r.at)+' · '+r.model+' · '+r.effort+' · '+r.result)+'</small>'+
   (r.inputs!=null&&r.outputs!=null?'<small>'+fmt(r.inputs+r.outputs)+' tokens · '+fmt(r.inputs)+' input · '+fmt(r.outputs)+' output'+(r.cost!=null?' · ≈ $'+r.cost.toFixed(4):'')+'</small>':'')+
   (r.extended?'<small>Output tokens · '+(r.outputs==null?'Limit 64,000':fmt(r.outputs)+' of 64,000')+'</small>':'')+
   (r.cause?'<p>Reason for review · '+esc(r.cause)+'</p>':'')+
   (r.reason?'<small dir="auto">'+esc(r.reason)+'</small>':'')+
   (r.evidence?'<small dir="auto">'+esc(r.evidence)+'</small>':'')+original+'</section>'
 }).join('')+'</details>'
}
function pageLink(item,page){
 if(!Number.isInteger(Number(item))||!Number.isInteger(page)||page<1)return ''
 return '<a target="_blank" rel="noopener" class="readingLink" href="/api/reading-original?item='+Number(item)+'#page='+page+'">Original page '+page+' ↗</a>'
}
function topicEvidence(parts,id){
 if(!Array.isArray(parts)||!parts.some(p=>p?.citationSource==='original_pdf'))return ''
 // A passage repeated on several pages can be only a running header
 // above a scanned table. Give the operator the physical page as well.
 const counts=new Map()
 for(const part of parts)for(const t of part.topics||[]){
  if(!counts.has(t.quote))counts.set(t.quote,new Set())
  counts.get(t.quote).add(t.page)
 }
 const repeated=t=>counts.get(t.quote).size>1
 return '<details class="topicEvidence"><summary>Check topic citations · '+parts.length+' sections</summary>'+
  parts.map(part=>{
   const topics=part.topics||[]
   return '<details><summary>'+(part.inspected?'Selected original pages':'Pages '+esc(part.pages))+' · '+topics.length+' topics'+(topics.some(repeated)?' · Repeated text':'')+'</summary>'+
    topics.map(t=>'<section class="reviewProgress"><b>'+esc(t.label)+'</b>'+
     (repeated(t)?'<small>This text appears on several pages. Check the original for the full table or image.</small>':'')+
     '<p dir="auto">'+esc(t.quote)+'</p>'+pageLink(id,t.page)+'</section>').join('')+'</details>'
  }).join('')+'</details>'
}
function retryClassification(id,revision,run=0){
 return '<button type="button" class="secondary" data-reclassify data-file-review="'+Number(id)+'" data-run="'+Number(run)+'" data-revision="'+Number(revision)+'">Reclassify…</button>'
}
function sourceNotice(proof){
 return proof?'<p class="destination" style="overflow-wrap:anywhere">Verified municipal source · '+esc(proof.municipality)+
  '<br>'+safeUrl(proof.listing||proof.file)+'</p>':''
}
function replacementDiff(before,after){
 if(!before)return ''
 const print=v=>Array.isArray(v)?v.map(x=>x&&typeof x==='object'?JSON.stringify(x):x).join(', '):v&&typeof v==='object'?JSON.stringify(v):v||'—'
 const fields=['title','role','dates','topics','publisher','relationship','model','effort','reason']
 return '<section><h3>Reclassification</h3><small>Previous result · '+esc(before.status)+'</small>'+
  '<div class="diffGrid"><b>Previous</b><b>Proposed</b>'+fields.filter(k=>print(before[k])!==print(after[k])).map(k=>
   '<strong>'+esc(human(k))+'</strong><span dir="auto">'+esc(print(before[k]))+'</span><span dir="auto">'+esc(print(after[k]))+'</span>').join('')+
  '</div></section>'
}
function proposalLink(x){
 return x.step==='merge'?'<a class="readingLink" href="/?proposal='+Number(x.id)+'#collect" target="_blank" rel="noopener">'+(x.doc?'Review update':'Review proposal')+' ↗</a>':''
}
function documentLinks(x,run=0){
 const original=x.reading?'<a class="readingLink" target="_blank" rel="noopener" href="/api/reading-original?item='+x.id+'">Original ↗</a>':''
 const targets=run&&x.reviewFields?.length&&!['working','queued'].includes(x.classificationJob?.status)
 const single=pausedReview(x.classificationJob)?resumeReview(x.classificationJob):targets?`<button type="button" class="link classLink" data-file-review="${x.id}" data-revision="${x.revision}" data-run="${run}">Classify and review…</button>`:''
 const repeat=x.reclassifiable&&!['working','queued'].includes(x.classificationJob?.status)&&!single
 return '<div class="documentLinks">'+original+textLinks(x)+classLink(x.id)+proposalLink(x)+single+(repeat?retryClassification(x.id,x.revision,run):'')+'</div>'
}
const classificationCost=n=>'$'+(n/1e9).toFixed(6)
function subjectEvidence(f){
 if(!f.agent_policy)return ''
 return f.verified_topics.map(topic=>{
  const claim=f.claims['topic/'+topic]
  if(!claim)return ''
  const refs=Object.entries(claim.evidence||{})
  const stages=Array.isArray(claim.verified_by)?claim.verified_by:[]
  const single=stages.includes('adjudicate')&&(stages.includes('initial')!==stages.includes('independent'))
  const support=single?'one reader and final reviewer':'supporting evidence'
  return '<details class="subjectEvidence"><summary>'+esc(topic)+' · '+support+'</summary>'+
   '<p dir="auto">'+esc(claim.reason)+'</p>'+refs.map(([ref,loc])=>
    '<div>'+pageLink(f.item,loc.page)+' <small>'+esc(ref)+'</small></div>'+
    (loc.text?'<blockquote dir="auto">'+esc(loc.text)+'</blockquote>':'')).join('')+'</details>'
 }).join('')+f.withheld_topics.map(topic=>line('Withheld · '+topic,
  f.withheld_reasons?.[topic]||'Insufficient independent support')).join('')
}
const archiveName=k=>({context_only:'Context only',verified:'Verified',held:'Held'})[k]||''
function informationDates(groups){
 if(!groups?.length)return ''
 const ordered=[...groups.filter(g=>g.kind==='event'),...groups.filter(g=>g.kind!=='event')]
 return '<details><summary>Information dates</summary>'+ordered.map(g=>
  '<p dir="auto"><b>'+esc(g.subject)+'</b></p>'+
  line(human(g.scope)+' · '+human(g.kind),g.dates.map((d,i)=>g.kind==='term'&&i===1?d.printed:d.value).join(g.kind==='period'?' – ':', '))+
  line('Source',g.refs.join(', '))).join('')+'</details>'
}
function agentDetails(f){
 const held=f.storage==='review_failed'
 const phase=held?'Held':f.storage==='merge'?archiveName(f.archive_class)+' · awaiting approval':
  f.storage==='done'?'Approved and archived · '+archiveName(f.archive_class):archiveName(f.archive_class)
 return line('Archive status',phase)+
  (f.approved_by?line('Approved by',f.approved_by==='automatic'?'Run policy':'Operator'):'')+
  (f.can_reassess?line('Eligible after local reassessment',archiveName(f.archive_class)):'')+
  (held&&f.hold_reason?line(f.can_reassess?'Original hold':'Why held',f.hold_reason):'')+
  (held&&!f.can_reassess&&!f.hold_reason?line('Further review','Saved evidence cannot establish safe archive eligibility. No automatic retry.'):'')+
  (f.reassessment?line('Reassessment','Saved readings checked locally. No new model calls.'):'')+
  line('Municipality',f.classification.municipality)+
  informationDates(f.information_dates)+
  (f.context_year?line('Document year',f.context_year+' · Document dateline only. Governing date unverified. Excluded from decisions.'):'')+
  (f.classification.relationship==='hosted_only'?line('Attribution','Municipal hosting verified. The author and affiliation are unknown.'):'')+
  (f.source_limits||[]).map(reason=>line('Source limitation',reason)).join('')+
  (f.unresolved?.length?line('Unresolved',f.unresolved.map(k=>k==='date'?'Governing date':human(k)).join(', ')):'')+
  (f.issues?.length?line('Storage blocked',f.issues.join(' · ')):'')+
  (f.date_notes?.length?'<details><summary>Date evidence and uncertainty</summary>'+f.date_notes.map(n=>
   '<p><b>'+esc(human(n.stage)+' · '+human(n.status))+'</b> '+esc([n.value,n.printed,n.refs.join(', ')].filter(Boolean).join(' · '))+'<br>'+esc(n.reason)+'</p>'+
   (n.observations||[]).map(o=>'<p dir="auto">'+esc([human(o.function),o.printed,o.weekday==='none'?'':o.weekday,
      o.refs.join(', '),o.error||o.reason].filter(Boolean).join(' · '))+'</p>').join('')).join('')+'</details>':'')+
  (f.checks?.length?'<details><summary>Automatic investigation</summary>'+f.checks.map(c=>
    '<p><b>'+esc(human(c.stage))+'</b> · '+c.turns+' turns · '+c.corrections+' corrections</p>'+
    c.cautions.map(x=>'<p>'+esc(human(x.field)+' — '+x.reason)+'</p>').join('')).join('')+'</details>':'')
}
function documentCharge(id){
 if(typeof runsData==='undefined')return ''
 for(const j of runsData?.runs||[]){
  const entry=j.charges?.documents?.find(x=>x.item===Number(id))
  if(entry)return 'Signed-in Codex allowance · Estimated '+costParts(entry,entry.reserved)
 }
 return ''
}
function fieldEvidence(f){
 const d=f.governing_date,location=p=>p?'Page '+p.page+' · '+p.start+'–'+p.end:'Location unavailable'
 const host=f.claims?.publisher?.verified_by?.includes('provenance')
 const government=host&&f.claims.publisher.evidence?.publisher?.publisher_host
 const withheld=Object.entries(f.withheld).sort(([a],[b])=>a.localeCompare(b,'en',{numeric:true}))
 return '<section class="fieldReview" aria-label="Classification evidence">'+
  (f.agent_policy?agentDetails(f)+line('Workflow',f.agent_policy.replace('source-agent-','Source Agent ')+' · Supervised'):'')+
  (host?line(government?'Authenticated government host':'Authenticated municipal host',f.classification.publisher):'')+
  line('Document type',human(f.classification.role)||'Unresolved')+line('Issuer',f.classification.issuer||'Unknown')+
  line('Subtype',human(f.classification.subtype)||'Unresolved')+line('Purpose',f.classification.purpose||'Unresolved')+
  line('Model',f.model+' · '+f.effort)+line('Approval',human(f.approval))+
  line('Storage',({review_failed:'Held · no archive or search release',merge:'Waiting for approval',rejected:'Rejected',approved_storage:'Awaiting storage',done:'Stored'})[f.storage])+
  (codexClass(f.model)?line('Classification usage',documentCharge(f.item)||'Signed-in Codex allowance'):
    f.cost!=null?line('Classification cost',classificationCost(f.cost)):'')+
  (f.agent_policy?line('Archive text',f.searchable.length?
   (f.storage==='done'?'Indexed passages':'Verified passages for import')+' · '+f.searchable.length:
   'Original only · no searchable transcription'):'')+
  (host?line('Decision Desk',f.storage==='review_failed'?'Blocked while held':
   f.blocked_decisions?'Archive only. Decision extraction is blocked.':
   (f.decision_status||'Source review follows storage')+'. Extraction requires independent source review, verified English and a governing date.'):'')+
  line('Verified topics',f.verified_topics.join(', ')||'None')+
  subjectEvidence(f)+
  (!f.agent_policy&&f.topic_coverage==='partial'?line('Partial topic coverage · withheld',
    f.withheld_topics.join(', ')||'Additional evidence unresolved'):'')+
  line('Proposed topics · excluded',f.proposed_topics.join(', ')||'None')+
  (d?.date?line('Governing date',human(d.role)+' · '+d.date+' · Page '+d.page)+
   (d.quote?'<blockquote dir="auto">'+esc(d.quote)+'</blockquote>':line('Original view',d.source))+
   '<small>'+esc(d.reason)+'</small> '+pageLink(f.item,d.page):
   f.classification.dates.reporting?line('Reporting period',f.classification.dates.reporting):
   line('Governing date','Unresolved'))+
  (f.remaining.optional.length?line('Remaining issues',f.remaining.optional.join(' · ')):'')+
  (f.observations?.length?'<details class="fieldNotes"><summary>Preserved observations ('+
   f.observations.length+')</summary>'+f.observations.map(v=>'<p dir="auto">'+esc(v.warning.reason)+
   '</p><small>'+esc(v.sources.join(', ')+' · '+human(v.warning.impact))+'</small>').join('')+'</details>':'')+
  sub('Source evidence by field',f.claims)+(f.agent_policy?'':sub('Other date observations',f.date_notes))+
  line('Text coverage',human(f.remaining.text))+
  '<details><summary>Searchable passages ('+f.searchable.length+')</summary>'+
  f.searchable.map(p=>'<small>'+esc(location(p))+(p.transcription==='corrected'?' · Corrected transcription':'')+
   '</small><pre dir="auto">'+esc(p.text)+'</pre>').join('')+'</details>'+
  '<details><summary>Withheld from search ('+withheld.length+')</summary>'+
  withheld.map(([key,v])=>sub(location(f.coordinates[key])+' · '+human(v.reason||v.status),v)).join('')+'</details></section>'
}
async function showClassification(button,anchor=null,previous=''){
 const back=button.closest('.docRow')
 const id=button.dataset.classification||button.dataset.result,archived=button.dataset.archive==='true'
 const current=()=>anchor?anchor.isConnected&&drawer.open:button.isConnected&&(!back||drawer.open)
 const item=await api('detail',{entity:archived?'archive':'item',id,run:back?.dataset.run||0})
 if(!current())return
 if(!archived&&['merge','rejected'].includes(item.step))return openProposal(item.id,0,'','',current)
 const last=item.classificationJob
 const paused=pausedReview(last),busy=['queued','working'].includes(last?.status)
 const single=!paused&&!busy&&back?.querySelector('[data-file-review]')
 const rec=archived?item:item.doc&&(!item.reviewed||!item.reviewed.topics?.length)?await api('detail',{entity:'archive',id:item.doc}):null
 if(!current())return
 const x=item.reviewed||rec
 const topics=rec?.topics||x?.topics
 let html='<h2>'+esc(item.city)+' · '+esc(id)+'</h2>'+(button.dataset.result?inspectOriginal(id,item.revision):'')
 if(!archived&&item.step==='done'&&item.media==='application/pdf'&&item.archive&&item.archive.retrieval_status!=='sealed_not_opened')
  html+=scanPanel({doc:item.doc})
 const held=heldEvidence(last,item.reviewHistory,id)
 if(!archived&&reviewProgress(last)){
  html+='<div role="status" class="reviewProgress"><b>'+esc(held?'Held for review':reviewProgress(last))+'</b>'+
   (last.model?'<small>'+esc(last.model)+' · '+esc(last.effort)+'</small>':'')+
   (last.attempts!=null&&codexClass(last.model)&&documentCharge(id)?line('Classification usage',documentCharge(id)):'')+
   (last.cost!=null?line('Classification cost',classificationCost(last.cost)+
    (last.reserved?' · '+classificationCost(last.reserved)+' reserved':'')):'')+
   held+
   (paused?'<p>'+esc(last.message)+'<br>Continue to check saved replies and finish the remaining steps.</p>'+
    (state.view==='runs'?resumeReview(last):'<button class="link" data-view="runs">Open collection work</button>'):'')+'</div>'
 }
 html+=diagnosisSummary(item.reviewHistory,archived?item.reviewItem:id,last)+reviewerHistory(item.reviewHistory,archived?item.reviewItem:id)
 if(item.accessProblem)html+=line('Evidence unavailable for release',item.accessProblem)
 if(item.canRecover)html+='<section class="resumePlan"><b>Continue from saved inspections.</b><p>Keep the '+fmt(last.attempts)+' saved calls. Queue one focused recovery for run #'+last.run+'. It uses '+(codexClass(last.model)?'Codex allowance':'the API budget')+' only after you continue that run. Any eligible result waits for approval.</p><button type="button" class="primary" id="recoverAgent">Queue recovery</button><p role="status" id="recoveryStatus"></p></section>'
 if(item.fields||item.storage){
  const f=item.fields,s=item.storage
  html+='<h3 dir="auto">'+esc(f?.classification.title||item.title)+'</h3>'+
   (f?fieldEvidence(f):'')+
   '<a class="readingLink" target="_blank" rel="noopener" href="/api/reading-original?item='+(f?.item||s.item)+'">Original ↗</a>'+
   (s?'<h3>Approved · Awaiting storage</h3><p id="storageProblem" role="alert">'+
    esc(f?.remaining.storage||s.problem||'The archive write has not been confirmed.')+'</p>'+
    (!s.signature?'<p>Check the saved approval evidence before retrying.</p>':s.linked?'<button class="primary" id="retryStorage">Retry storage</button>':'<p>Reconnect the classification worker to resume storage.</p>'):'')
 }else if(x&&!x.sealed){
  const model=item.classificationModel
  html+='<h3 dir="auto">'+esc(x.title||item.title)+'</h3>'+
   line('Document type',human(x.role||'Unclassified'))+
   line('Status',rec?'Existing archive record':item.doc?'Classified and imported':'Checked · Import pending')+
   line('Topics',topics?.length?[topics].flat().join(', '):busy?'Review in progress':paused?'Review paused':'No topics recorded')+
   (rec?.archiveReview?line('Archive review',rec.archiveReview.model+' · '+rec.archiveReview.effort)+sub('Classification and text evidence by page',rec.archiveReview.sections):rec?.topicReview?line('Topic review',rec.topicReview.model+' · '+rec.topicReview.effort)+sub('Topic evidence by page',rec.topicReview.sections):'')+
   line(x.year_field?'Source date · '+human(x.year_field):x.catalogDate?'Catalogue date':'Catalogue year',
        x.year_field?x.dates[x.year_field]:x.catalogDate||x.years||'—')+informationDates(rec?.informationDates)
  if(item.reviewed){
   html+=line('Publisher',x.publisher)+line('Relationship',x.relationship)+
    (model?.model?line('Model',model.model+' · '+model.effort):'')+
    line('Selected judgment',human(item.classificationSource))+
    '<h3>Why this classification</h3><p dir="auto">'+esc(x.reason)+'</p><p dir="auto">'+esc(x.evidence)+'</p>'+
    sub('Dates and coverage',{dates:x.dates,coverage:x.coverage})+
    sub('Checked text by section',item.checkedText)+sub('Source checks',item.textEvidence)
  }else{
   if(rec.catalogDate)html+=line('Date validation',human(rec.dateStatus||'Unknown'))
   html+=line('Classification basis',human(rec.roleEvidence?.basis||rec.roleStatus||rec.metadata_status||'Unknown'))
   if(rec.roleEvidence)html+=sub('Recorded source evidence',rec.roleEvidence)
  }
  if(!archived&&rec&&(!rec.topics?.length||!rec.role||!rec.text_pages||!rec.catalogDate)){
   if(!rec.archiveEligibility?.archive_class&&!single&&!paused&&!busy&&!held&&last?.status!=='held'&&!last?.outputLimit)html+='<p>In Results, open this run’s Details and choose Start processing saved files.</p>'
  }
  if(!archived)html+=textLinks(item)
  else if(rec.text_pages)html+=readingLink(id,'archive',true)
 }else{
  if(item.title)html+='<h3 dir="auto">'+esc(item.title)+'</h3>'
  if(!busy&&(item.step!=='review_failed'||!last))html+=line(paused?'Pending step':'Status',item.step==='process'?'Waiting for text extraction':human(labels[item.step]||item.stage||'Unavailable'))+
   '<p>'+esc(item.holdReasons?.proof||item.holdReasons?.adjudicate||item.holdReasons?.initial||item.detail||'No confirmed classification available.')+'</p>'
  if(item.step==='process'&&!busy)html+='<p>Classification needs text first. Choose Start processing saved files in Results to extract and classify these documents.</p>'
  if(!single&&item.verifiable&&!busy&&!paused)html+='<p>Collect and classify documents includes classification after each download. For an earlier extraction, you can run classification here.</p>'+verifyButton(item)
  if(item.reading)html+=textLinks(item)
 }
 if(item.fields?.can_reassess)html+='<p>Recheck the original and saved evidence under the current archive policy. No model use or storage approval.</p><button id="reassessAgent" class="primary">Reassess for archive review</button><p id="reassessError" role="alert"></p>'
 if(item.textRecheck)html+=sub('Text discrepancies by section',item.textEvidence)+'<p>Reclassify will extract the text again from the saved PDF and check it against the original. A passing result waits for approval.</p>'
 if(item.holdReasons)html+=sub('Why the original was held',item.holdReasons)
 if(item.reclassifiable&&!paused&&!busy)html+='<p>'+retryClassification(item.reviewItem||item.id,item.revision,back?.dataset.run)+'</p>'
 else if(!item.storage&&single&&(item.revision==null||Number(single.dataset.revision)===item.revision))html+='<p>'+single.outerHTML+'</p>'
 if(button.reviewBack)html='<button class="link" id="backToReview">← Back to review</button>'+html
 if(back)html+='<p><button class="secondary" id="backToDocs">Back to run documents</button></p>'
 if(html===previous)return
 const restore=back?returnToFiles:null
 const historyOpen=anchor?.querySelector('.reviewerHistory')?.open
 const scroll=drawer.scrollTop
 const entries=historyOpen&&scroll>0?[...anchor.querySelectorAll('[data-review-index]')]:[]
 const first=entries.find(el=>el.getBoundingClientRect().bottom>0)
 const top=first?.getBoundingClientRect().top
 openDialog('Classification','<section id="liveClassification">'+html+'</section>')
 const recover=$('#recoverAgent')
 if(recover)recover.onclick=async()=>{
  if(!confirm('Queue a focused recovery of #'+item.id+' when you continue run #'+last.run+'? The run stays paused.'))return
  recover.disabled=true
  $('#recoveryStatus').textContent='Checking the original and saved responses. Large documents may take several minutes.'
  try{
   await postRun({action:'recoverAgent',item:item.id,revision:item.revision,run:last.run,confirm:true})
   if(recover.isConnected)$('#recoveryStatus').textContent='Queued. Continue run #'+last.run+' from Current work.'
   if(state.view==='runs')refreshRuns().catch(report)
  }catch(e){if(recover.isConnected){$('#recoveryStatus').textContent=e.message;recover.disabled=false}}
 }
 const reassess=$('#reassessAgent')
 if(reassess)reassess.onclick=async()=>{
  if(!confirm('Reassess this held document locally and send it to Pending if eligible? You will still need to approve storage.'))return
  reassess.disabled=true
  try{
   await postRun({action:'reassessAgent',item:item.id,revision:item.revision,confirm:true})
   if(state.view==='runs')refreshRuns().catch(report)
   if(reassess.isConnected)await openProposal(item.id,0,'','',()=>drawer.open)
  }catch(e){if(reassess.isConnected){$('#reassessError').textContent=e.message;reassess.disabled=false}}
 }
 const retry=$('#retryStorage')
 if(retry)retry.onclick=async()=>{
  const {item:id,revision,signature}=item.storage
  retry.disabled=true
  try{
   await postRun({action:'retryStorage',item:id,revision,signature})
   if(state.view==='runs')refreshRuns().catch(report)
   if(retry.isConnected&&drawer.open)await openMergeList(0,'approved','','#'+id+' stored.')
  }catch(e){
   if(retry.isConnected){$('#storageProblem').textContent=e.message;retry.disabled=false}
  }
 }
 if(historyOpen&&$('#liveClassification .reviewerHistory'))$('#liveClassification .reviewerHistory').open=true
 const same=first&&$('#liveClassification [data-review-index="'+first.dataset.reviewIndex+'"]')
 if(anchor)drawer.scrollTop=same?same.getBoundingClientRect().top-top:scroll
 if(button.reviewBack)$('#backToReview').onclick=button.reviewBack
 if(restore)$('#backToDocs').onclick=restore
 if(!archived&&(busy||paused||item.verifiable||item.step==='process'||single)){
  const panel=$('#liveClassification')
  watchDrawer(panel,()=>showClassification(button,panel,html))
 }
}
let returnToFiles
function verifyButton(x){
 if(!x.verifiable||['working','queued'].includes(x.classificationJob?.status)||pausedReview(x.classificationJob))return ''
 const action=x.step==='initial'?'Classify':'Continue classification'
 return '<button type="button" class="link reviewOne" data-verify="'+x.id+'" data-revision="'+x.revision+'" aria-label="'+action+' document '+x.id+'">'+action+'…</button>'
}
const documentSelection=new Set()
let documentScope=''
function setupReview({items,groups,eligible,archived=[]},selectDocuments=false){
 // Selection belongs to one filter set, independent of the current page.
 const scope=JSON.stringify([state.city,state.cities,state.filter,state.family,state.year,state.q,state.docType])
 if(scope!==documentScope)documentSelection.clear()
 documentScope=scope
 groups??=items.map(x=>({city:x.city,role:x.documentType||'Unclassified',ids:[x.id]}))
 eligible??=items.filter(x=>x.verifiable)
 const ids=new Set(groups.flatMap(g=>g.ids))
 for(const id of documentSelection)if(!ids.has(id))documentSelection.delete(id)
 if(selectDocuments)for(const id of ids)documentSelection.add(id)
 clearInterval(verifyTimer)
 const panel=document.createElement('section')
 panel.className='panel reviewPanel'
 panel.innerHTML='<div class="row"><b>Classification</b>'+
  '<div class="flex"><button class="link" id="openMergeList">Review queue</button></div></div>'+
  '<div id="typeScope"></div><details id="docSummary"><summary></summary><p>Counts use the recorded document type. Discovery clues are separate. Choose a row to filter the list.</p>'+
  '<div class="docTotals"></div></details><details id="reviewActivity" hidden><summary>Classification history</summary><div id="reviewProgress"></div></details>'
 panel.querySelector('#openMergeList').onclick=()=>openMergeList().catch(report)
 if(state.filter!=='advanced'){
  const queue=document.createElement('button')
  queue.className='link'
  queue.textContent='Show classification queue →'
  queue.onclick=()=>go('documents','advanced')
  panel.querySelector('.flex').prepend(queue)
 }
 if(state.filter!=='classified'){
  const done=document.createElement('button')
  done.className='link'
  done.textContent='Classified & imported →'
  done.onclick=()=>go('documents','classified')
  panel.querySelector('.flex').prepend(done)
 }
 $('#results').before(panel)
 for(const p of document.querySelectorAll('.reviewPanel'))if(p!==panel)p.remove()
 const tools=document.createElement('div')
 tools.className='flex docTools'
 tools.innerHTML='<label><input type="checkbox" id="selectPage"> Select page ('+items.length+')</label>'+
  '<button class="link" id="reviewAll"></button><button class="link" id="clearDocuments">Clear selection</button>'+
  '<span id="selectionCount" role="status"></span><button class="primary" id="reviewSelected" disabled>Classify selected</button><button class="primary" id="retrySelected" hidden>Reclassify selected</button>'
 $('#results .listHead').after(tools)
 const pageBox=tools.querySelector('#selectPage')
 const picked=documentSelection
 const boxes=[]
 for(const item of items){
  const cell=$('#results tr[data-id="'+item.id+'"] td')
  if(!cell)continue
  const box=document.createElement('input')
  box.type='checkbox'
  box.dataset.selectReview=item.id
  box.setAttribute('aria-label','Select document '+item.id)
  box.onchange=()=>{
   if(box.checked)picked.add(item.id)
   else picked.delete(item.id)
   update()
  }
  boxes.push(box)
  cell.prepend(box)
 }
 const summary=$('#docSummary')
 const retries=()=>archived.filter(x=>picked.has(x.id))
 const ready=()=>eligible.filter(x=>picked.has(x.id))
 function drill(key,value){
  state[key]=value
  state.offset=0
  $('#city').value=state.city
  if(key==='city'){state.cities=undefined;documentCities()}
  showList()
 }
 if(state.docType){
  const reset=document.createElement('button')
  reset.className='link'
  reset.textContent=human(state.docType)+' ×'
  reset.setAttribute('aria-label','Clear document type filter')
  reset.onclick=()=>drill('docType','')
  $('#typeScope').append(reset)
 }
 const lists=['city','role'].map((key,i)=>{
  const title=i?'Document type':'Municipality'
  const block=document.createElement('section')
  block.innerHTML='<h3>'+title+'</h3><input type="search" aria-label="Find '+title.toLowerCase()+'" placeholder="Find '+title.toLowerCase()+'…"><div class="docCounts"></div>'
  summary.querySelector('.docTotals').append(block)
  const input=block.querySelector('input'),list=block.querySelector('.docCounts')
  let counts=[]
  function draw(){
   const term=input.value.trim().toLowerCase()
   list.innerHTML=counts.map(([name,n],index)=>human(name).toLowerCase().includes(term)?
    '<button data-count="'+index+'"><span>'+esc(i?human(name):name)+'</span><b>'+fmt(n)+'</b></button>':'').join('')||'<small>No matches</small>'
  }
  input.oninput=draw
  list.onclick=e=>{
   const b=e.target.closest('button')
   if(b)drill(i?'docType':'city',counts[b.dataset.count][0])
  }
  return totals=>{
   counts=[...totals].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]))
   if(summary.open)draw()
  }
 })
 function totals(){
  const cities=new Map(),types=new Map()
  for(const g of groups){
   const n=picked.size?g.ids.reduce((s,id)=>s+Number(picked.has(id)),0):g.ids.length
   if(!n)continue
   cities.set(g.city,(cities.get(g.city)||0)+n)
   types.set(g.role,(types.get(g.role)||0)+n)
  }
  summary.querySelector('summary').textContent='Breakdown · '+fmt(cities.size)+' municipalities · '+fmt(types.size)+' document types'+(picked.size?' · Selected only':'')
  lists[0](cities)
  lists[1](types)
 }
 summary.ontoggle=()=>{if(summary.open)totals()}
 function update(){
  for(const box of boxes)box.checked=picked.has(Number(box.dataset.selectReview))
  const onPage=boxes.filter(b=>b.checked).length
  pageBox.disabled=!boxes.length
  pageBox.checked=!!onPage&&onPage===boxes.length
  pageBox.indeterminate=!!onPage&&onPage<boxes.length
  const n=ready().length
  $('#selectionCount').textContent=picked.size?fmt(picked.size)+' selected · '+fmt(n)+' ready for classification':''
  const repeat=retries().length
  const retry=$('#retrySelected')
  retry.hidden=!repeat
  retry.textContent=repeat>500?'Reclassify first 500 of '+fmt(repeat):'Reclassify selected ('+fmt(repeat)+')'
  $('#reviewSelected').hidden=!picked.size||!!repeat&&!n
  if(repeat)$('#selectionCount').textContent=fmt(picked.size)+' selected · '+fmt(repeat)+' archived'+(n?' · '+fmt(n)+' ready for first classification':'')+(picked.size>repeat+n?' · '+fmt(picked.size-repeat-n)+' need another step':'')
  $('#reviewSelected').disabled=!n
  $('#reviewSelected').textContent=n>25?'Classify first 25 of '+fmt(n):'Classify selected ('+fmt(n)+')'
  $('#reviewAll').disabled=picked.size===ids.size
  $('#reviewAll').textContent='Select all matches ('+fmt(ids.size)+')'
  $('#clearDocuments').hidden=!picked.size
  totals()
 }
 pageBox.onchange=()=>{
  for(const {id} of items){
   if(pageBox.checked)picked.add(id)
   else picked.delete(id)
  }
  update()
 }
 $('#reviewAll').onclick=()=>{for(const id of ids)picked.add(id);update()}
 $('#clearDocuments').onclick=()=>{picked.clear();update()}
 // Keep the existing per-request consent, cost preview and revision checks.
 $('#retrySelected').onclick=async e=>{
  const button=e.currentTarget
  button.disabled=true
  button.textContent='Checking originals…'
  try{
   const preview=await postRun({action:'archivePreview',items:retries().slice(0,500)})
   if(!button.isConnected)return
   if(!preview.items.length){openDialog('Reclassification','<h2>No available originals</h2>'+skippedArchive(preview));return}
   await previewVerification(preview.items,false,0,'',null,preview)
  }catch(error){report(error)}finally{button.disabled=false;if(button.isConnected)update()}
 }
 $('#reviewSelected').onclick=()=>previewVerification(ready().slice(0,25)).catch(report)
 update()
 const active=j=>['queued','working'].includes(j.status)
 let wasBusy=false,busy=false
 async function refresh(){
  if(busy||document.hidden||!panel.isConnected)return
  busy=true
  try{
   const result=await api('verification')
   if(!panel.isConnected)return
   const jobs=result.jobs,working=jobs.some(active)
   if(wasBusy&&!working&&!drawer.open&&state.view==='documents'){await showList();return}
   wasBusy=working||(wasBusy&&drawer.open)
   const status=panel.querySelector('#reviewProgress')
   const activity=panel.querySelector('#reviewActivity')
   activity.hidden=!jobs.length
   if(working&&!activity.dataset.active)activity.open=true
   activity.dataset.active=working?'1':''
   activity.querySelector('summary').textContent=working?'Classification in progress':'Classification history'
   const stamp=JSON.stringify(jobs)
   if(status.snapshot===stamp)return
   status.snapshot=stamp
   const expanded=new Set([...status.querySelectorAll('details[open]')].map(x=>x.dataset.batch))
   status.innerHTML=[...new Set(jobs.map(j=>j.batch))].map(id=>{
    const list=jobs.filter(j=>j.batch===id)
    const sum=k=>list.reduce((v,j)=>v+(j[k]||0),0)
    const cost=list.reduce((total,j)=>{
     if(codexClass(j.model))return total
     const rate=result.options[j.model]
     return total+(j.cost??((j.inputs*rate.input+j.outputs*rate.output)/1e6))
    },0)
    const models=[...new Set(list.flatMap(j=>j.models||[j.model]))].join(' + ')
    const current=list.find(j=>j.status==='working')
    const head=(list[0].retry?'Reclassification #'+id:list[0].comparison?'Independent review #'+id:list[0].run?'Classification · Run #'+list[0].run:'Classification #'+id)+' · '+esc(models)+' · '+esc(list[0].effort)+' · '+(list[0].comparison?list.filter(j=>['agreement','differences','uncertain'].includes(j.status)).length+'/'+list.length+' compared · ':list.filter(j=>['stored','enriched'].includes(j.status)).length+'/'+list.length+' merged · '+list.filter(j=>j.status==='staged').length+' awaiting review · ')+
     fmt(sum('inputs')+sum('outputs'))+' tokens · '+(codexClass(list[0].model)?'Codex allowance':'~$'+cost.toFixed(4))+(sum('pending')?' · '+sum('pending')+' calls without usage':'')
    return '<details data-batch="'+id+'"'+(expanded.has(String(id))?' open':'')+'><summary>'+head+'</summary>'+list.map(j=>'<p><button class="link" data-detail="item" data-id="'+j.item+'">'+esc(j.city)+' #'+j.item+'</button> · '+esc(j.status)+' · '+esc(j.message)+'</p>').join('')+'</details>'+
     (list.some(active)?'<div class="row">'+(current?'Checking '+esc(current.city)+' #'+current.item+' · '+esc(current.message):'Queued')+(list[0].run?'<small>Pause or stop from Collect</small>':'<button class="link" id="stopReview">Stop classification</button>')+'</div>':'')
   }).join('')
   if($('#stopReview'))$('#stopReview').onclick=async()=>{
    if(confirm('Stop classification? Already sent calls may incur charges. Saved reviews and imports are kept.')){
     try{await postRun({action:'stopVerification'})}catch(e){report(e)}
    }
   }
  }catch(e){report(e)}finally{busy=false}
 }
 refresh()
 const timer=setInterval(()=>{if(!panel.isConnected)clearInterval(timer);else refresh()},3000)
 verifyTimer=timer
}
function skippedArchive(preview){
 return preview.skipped.length?'<details><summary>'+preview.skipped.length+' excluded · Show reasons</summary>'+
  preview.skipped.map(x=>'<p>#'+x.id+' · '+esc(x.reason)+'</p>').join('')+'</details>':''
}
async function previewVerification(items,compare=false,run=0,query='',file=null,retry=null,backToReview=null){
 const manual=!file&&!compare
 const selection=manual?items.map(({id,revision})=>({id,revision})):null
 const setup=await api('verification',manual&&!retry?{selection:JSON.stringify(selection)}:{})
 if(retry)setup.reviewUnits=retry.reviewUnits
 const units=manual?setup.reviewUnits.reduce((n,count)=>n+count,0):0
 const preview=compare?await postRun({action:'comparisonPreview',items}):null
 const full=preview?.regular>0
 const calls=file?file.units*4:compare?preview.calls:units*4
 const pref=compare?'desk.second.':'desk.review.'
 if(file&&(!file.button.isConnected||!drawer.open))return
 const count=items.length
 const preferred=localStorage.getItem(pref+'providerModel')
 const lowAvailable=full&&preview.astraLow&&preview.regular===count
 const level=lowAvailable?'low':compare?'high':localStorage.getItem(pref+'effort')
 const model=full?'codex:gpt-6.3-astra':Object.hasOwn(setup.options,preferred)||codexClass(preferred)?preferred:'codex'
 const effort=(full||setup.efforts.includes(level))?level:setup.effort
 let cents=0
 const saved=creditDetails(),ref=keyRef()
 const same=ref&&ref===saved.ref
 const amount=same&&saved.day===new Date().toDateString()?saved.balance:''
 const until=(same&&saved.until)||(file&&$('#grantUntil')?.value)||''
 const back=file?.run?returnToFiles:()=>drawer.close()
 openDialog(file?'Document #'+file.id+' · '+file.city:compare?'Independent model review':'Document classification',
  (file?'<h2>'+(file.reclassify?'Reclassify':'Classify and review')+'</h2><p dir="auto">'+esc(file.name)+'</p>'+
    (file.reclassify?(sourceNotice(file.attribution)||'<p>Municipal source unconfirmed. The file must establish the municipality.</p>')+'<label>Focus for the first reading (optional)<textarea id="reviewFocus" maxlength="600" dir="auto"></textarea></label><small>The independent reader won’t see your note or previous results.</small>':line('Missing',fieldNames(file.fields)))+
    '<p class="destination">Only this file. Passing results wait in Review for your approval. The original collection stays unchanged.</p>':
    '<h2>'+(retry?'Reclassify ':compare?'Review ':'Classify ')+count+' document'+(count===1?'':'s')+'</h2>')+
  (retry?'<p class="destination">Existing classifications stay in the archive. Compare each proposal in Review → Pending and approve it to replace the original classification.</p>'+skippedArchive(retry):'')+
  (full?'<p>'+fmt(preview.regular)+' collection documents go through regular processing with the selected model. The two independent readers can inspect more evidence and request adjudication. '+(preview.regular<items.length?fmt(items.length-preview.regular)+' other proposals receive a section comparison. ':'')+'Follow progress in Review.</p>':compare?'<p>'+fmt(calls)+' review sections · You can close the panel after starting and follow progress in Review.</p>':'')+
  (manual?'<p id="manualScope">'+(retry&&count>10?'<details><summary>Show '+count+' document IDs</summary>'+items.map(x=>'#'+x.id).join(', ')+'</details>':'Document IDs · '+items.map(x=>'#'+x.id).join(', '))+
   (units>count?'<br><b>'+units+' review sections</b> · Long PDFs are checked in sections before merging.':'')+'</p>':'')+
  '<div class="runGrid"><label>'+(compare?'Reviewer':'Classification')+' model<select id="reviewModel">'+classifierOptions(full?{}:setup.options,model)+'</select></label>'+
  '<label>Reasoning<select id="reviewEffort">'+options(Object.fromEntries((full?(lowAvailable?['low','high']:['high']):setup.efforts).map(k=>[k,human(k)])),effort)+'</select></label></div>'+
  (file||full?'':compare?'<p>The reviewer checks the original documents independently, one at a time. OpenAI receives the public documents and municipality names. Uncertain results and unresolved differences stay in Review.</p>':
  '<p>The desk checks each original against a separate reading and checks the retained text. Only passing results can enter the archive.</p>')+
  '<button class="link" id="reviewAccess" type="button">Load Codex models</button>'+
  '<p id="reviewAgent">'+(full?'Uses your signed-in Codex allowance for multiple turns per document.':compare?'A fresh Codex agent checks the original without seeing the classification. Uses your signed-in allowance. No API key fallback.':codexNote)+'</p>'+
  '<div id="reviewRates"><div class="reviewCost">'+(file?'Required budget ':'Reserve ')+'<b id="reviewReserve"></b> · '+(file?'Up to '+calls+' regular calls':'Up to '+calls+' paid call'+(calls===1?'':'s'))+
  '<small>'+(file?'This is a separate limit for one file. ':'Separate from collection spending. ')+'Actual charges depend on tokens used. Purchased credits may be used.</small></div>'+
  '<details class="reviewScope"><summary>API details · <span id="reviewRate"></span></summary>'+
  (manual?'':'<p>Document IDs · '+items.map(j=>'#'+j.id).join(', ')+'</p>')+'<p id="tokenPrices"></p>'+
  (file?'<small>Up to four regular calls per section and one replacement for each failed check. Verified public source links accompany the original. No database merge without approval.</small>':compare?'<small>One call per section. The reviewer checks classification without seeing the initial labels. This does not verify every transcribed character.</small>':
  '<small>Original pages, workbook values and extracted text may go to OpenAI for classification, independent reading, adjudication and text checks. Large PDFs are split automatically. Oversized Office files, missing formula results and unsupported originals need separate review.</small>')+'</details>'+
  (compare?'':'<small>Original pages and extracted content go to OpenAI. Each failed check can receive one automatic review within the limit.</small>')+
  '</div><form id="verifyForm"><div id="reviewAccount"><div class="runGrid"><label>Available credit (USD)<input type="number" id="reviewCredit" required step="0.01" min="'+(cents/100).toFixed(2)+'" value="'+esc(amount||'')+'"></label>'+
  '<label>Grant cutoff date<input id="reviewUntil" type="date" required value="'+esc(until||'')+'"></label></div>'+
  '<label>'+(ref?'Saved project key · optional override':'Project API key')+'<input id="reviewKey" type="password" autocomplete="off" '+(ref?'':'required')+'></label>'+
  '</div><label class="choice"><input type="checkbox" id="manualHold" '+(localStorage.getItem('desk.merge.hold')!=='0'?'checked':'')+'> Review before merge</label>'+
  (compare?'<label class="choice" id="archiveChoice"><input type="checkbox" id="archiveConfirmed" checked> '+(full?'Automatically archive documents that pass regular collection checks':'Automatically archive evidence-confirmed PDFs')+'</label>':'')+
  '<small id="manualMode"></small>'+
  '<label><input type="checkbox" id="reviewConsent" required> <span id="reviewTerms">I checked the balance and authorize this paid request.</span></label>'+
  '<p id="verifyError" role="alert"></p><button class="primary">'+(file?'Start for this file':compare?'Start independent review':retry?'Start reclassification':'Start classification')+'</button></form>'+
  (file?'<p><button class="secondary" id="cancelFileReview">'+(file.run?'Back to run documents':'Cancel')+'</button></p>':compare?'<button class="link" id="cancelCompare">Back to review queue</button>':''))
 if(file)$('#cancelFileReview').onclick=back
 if(compare)$('#cancelCompare').onclick=()=> (backToReview?backToReview():openMergeList(run,false,query)).catch(report)
 const hold=$('#manualHold')
 if(compare||file||retry){hold.checked=true;hold.closest('label').style.display='none'}
 function mode(){
  $('#reviewConsent').checked=false
  $('#manualMode').textContent=file?'':full?(!canArchive()?'':$('#archiveConfirmed').checked?'Passing results enter the archive within the original collection scope.':'Results wait in Review for your approval.'):compare?($('#archiveConfirmed').checked&& !$('#archiveConfirmed').disabled?'High reasoning checks the original and its citations. Only verified matches within the original scope can be archived.':'Compare only. Results stay in Review.'):hold.checked?'Passing results go to Review. You approve them before they enter the archive.':'Passing results enter the archive automatically.'
 }
 hold.onchange=()=>{localStorage.setItem('desk.merge.hold',hold.checked?'1':'0');mode()}
 const picker=$('#reviewModel'),reasoning=$('#reviewEffort')
 mode()
 agentPicker($('#reviewAccess'),picker,full?{}:setup.options)
 function canArchive(){
  return reasoning.value==='high'||(lowAvailable&&picker.value==='codex:gpt-6.3-astra'&&reasoning.value==='low')
 }
 function updatePricing(){
  const signed=codexClass(picker.value)
  classReasoning(picker,reasoning)
  if(full){
   const low=reasoning.querySelector('option[value="low"]')
   if(low)low.disabled=low.disabled||picker.value!=='codex:gpt-6.3-astra'
   if(low?.disabled&&reasoning.value==='low')reasoning.value=reasoning.querySelector('option[value="high"]').disabled?'':'high'
   reasoning.disabled=!lowAvailable
  }
  if(compare){
   $('#archiveConfirmed').disabled=$('#archiveChoice').hidden=!canArchive()
   $('#archiveConfirmed').onchange=mode
   mode()
  }
  $('#reviewRates').hidden=$('#reviewAccount').hidden=!!signed
  $('#reviewAgent').hidden=!signed
  $('#reviewAccount').querySelectorAll('input').forEach(el=>{el.disabled=!!signed})
  $('#reviewConsent').checked=false
  $('#reviewTerms').textContent=signed?'I authorize sending public document content to Codex and using my account allowance for this request.':'I checked the balance and authorize this paid request.'
  $('#verifyError').textContent=file?.blocked||''
  if(full){
   $('#verifyForm button').disabled=!canArchive()
   if(!canArchive())$('#verifyError').textContent='Choose a model that supports this review.'
  }
  if(file)$('#verifyForm button').disabled=!!file.blocked
  if(signed){cents=0;return}
  const rate=setup.options[picker.value]
  cents=calls*rate.cents/4
  $('#reviewCredit').min=(cents/100).toFixed(2)
  $('#reviewConsent').checked=false
  $('#reviewReserve').textContent='$'+(cents/100).toFixed(2)+(file?' for '+file.units+(file.units===1?' section':' sections'):calls>1?' total ($'+(rate.cents/400).toFixed(2)+' per call)':'')
  $('#reviewRate').textContent=picker.value+' · '+reasoning.value
  $('#tokenPrices').textContent='$'+rate.input.toFixed(2)+' input / $'+rate.output.toFixed(2)+' output per million tokens. Reasoning affects token use. The reservation stays the same for each reasoning level.'
  $('#verifyError').textContent=file?.blocked||''
  if(file)$('#verifyForm button').disabled=!!file.blocked
 }
 picker.onchange=reasoning.onchange=()=>{
  updatePricing()
  localStorage.setItem(pref+'providerModel',picker.value)
  localStorage.setItem(pref+'effort',reasoning.value)
 }
 updatePricing()
 $('#verifyForm').onsubmit=async e=>{
  e.preventDefault()
  const button=e.target.querySelector('button'),err=$('#verifyError')
  const balance=Math.round($('#reviewCredit').valueAsNumber*100)
  if(button.disabled)return
  const signed=codexClass(picker.value)
  const access=signed?{allowCodex:true,shareOriginals:true}:{allowAPI:true,shareOriginals:true,availableCents:balance,tabRef:ref,apiKey:$('#reviewKey').value.trim()}
  const grantUntil=signed?'':$('#reviewUntil').value
  const archiveConfirmed=compare&&canArchive()&&$('#archiveConfirmed').checked
  const args=file?{...access,action:'start',allowStore:false,spec:{
   reviewFile:{id:file.id,run:file.run,revision:file.revision,signature:file.signature,...(file.reclassify?{reclassify:true,focus:$('#reviewFocus').value}:{})},
   classModel:picker.value,classEffort:reasoning.value,budgetCents:cents,grantUntil,reviewBeforeMerge:true}}:
   {...access,action:'verify',compare,...(full?{regularReview:true}:{}),...(retry?{archiveSignature:retry.archiveSignature}:{}),items:compare?items:selection,...(manual?{reviewUnits:setup.reviewUnits}:{}),allowStore:archiveConfirmed||!hold.checked,...(archiveConfirmed?{archiveConfirmed:true}:{}),
    reviewBeforeMerge:hold.checked,model:picker.value,effort:reasoning.value,limitCents:cents,grantUntil}
  $('#reviewKey').value=''
  picker.disabled=reasoning.disabled=button.disabled=true
  if(compare)$('#cancelCompare').disabled=true
  if(file)$('#cancelFileReview').disabled=true
  try{
   const result=await postRun(args)
   if(!signed&&same&&!args.apiKey)deductCredit(cents,balance,ref)
   if(file){
    // This is a separate, bounded job. Never resubmit if refreshing its status fails.
    if(!button.isConnected||!drawer.open)return
    drawer.close()
    if(state.view!=='runs'){go('runs');return}
    collectionView('work')
    $('#historyFilter').value=$('#historyStatus').value=''
    refreshRuns().then(()=>{
     if(!$('#historyBatch'))return
     $('#historyBatch').value=String(result.batch)
     filterHistory()
     if(!batchRows(result.batch).some(openJob))collectionView('results')
    }).catch(report)
    return
   }
   if(compare){
    if(state.view==='runs')refreshRuns().catch(report)
    try{await openMergeList(run,false,query)}catch(error){err.textContent='Review queued. Reopen Review to see progress. '+error.message;$('#cancelCompare').disabled=false}
    return
   }
   drawer.close()
   go('documents','advanced',state.view==='documents'?undefined:'')
  }catch(error){
   err.textContent=error.message
   picker.disabled=reasoning.disabled=button.disabled=false
   if(compare&&$('#cancelCompare'))$('#cancelCompare').disabled=false
   if(file&&$('#cancelFileReview'))$('#cancelFileReview').disabled=false
  }
 }
}
document.addEventListener('click',e=>{
 const diagnose=e.target.closest('[data-diagnose]')
 if(diagnose){
  diagnose.disabled=true
  const id=Number(diagnose.dataset.run),doc=Number(diagnose.dataset.document)
  Promise.all([refreshRuns(),api('detail',{entity:'item',id:doc,run:id})]).then(([,item])=>{
   if(!diagnose.isConnected||!drawer.open)return
   const job=runsData.runs.find(j=>j.id===id),target=item.classificationJob?.diagnoseTarget
   if(!job||job.resumeBlocked||!target||target.id!==Number(diagnose.dataset.diagnose)||
      (job.classificationRecovery&&job.classificationRecovery.id!==target.id))
    throw Error(job?.resumeBlocked||'The review changed or another document is interrupted. Check Work before continuing.')
   confirmContinue({action:'resume',id,city:job.city,diagnoseJob:target.id,diagnoseTarget:target})
  }).catch(error=>{
   if(diagnose.isConnected){
    diagnose.disabled=false
    const warning=document.createElement('small')
    warning.textContent=error.message
    diagnose.after(warning)
   }
  })
  return
 }
 const resume=e.target.closest('[data-resume-review]')
 if(resume){
  resume.disabled=true
  refreshRuns().then(()=>{
   if(!resume.isConnected||!drawer.open)return
   const id=Number(resume.dataset.resumeReview),job=runsData.runs.find(j=>j.id===id)
   if(!job?.classificationRecovery||job.resumeBlocked)throw Error(job?.resumeBlocked||'Work has changed. Reopen the document.')
   confirmContinue({action:'resume',id,city:job.city})
  }).catch(error=>{
   if(resume.isConnected){
    resume.disabled=false
    const warning=document.createElement('small')
    warning.textContent=error.message
    resume.after(warning)
   }
  })
  return
 }
 const button=e.target.closest('[data-file-review]')
 if(button){
  const file={run:Number(button.dataset.run),id:Number(button.dataset.fileReview),revision:Number(button.dataset.revision)}
  if(button.hasAttribute('data-reclassify'))file.reclassify=true
  const name=button.closest('.docRow')?.querySelector('bdi')?.textContent||$('#detail h3')?.textContent||''
  button.disabled=true
  postRun({action:'filePreview',file}).then(plan=>{
   if(button.isConnected&&drawer.open)return previewVerification([file],false,0,'',{...plan,name,button})
  }).catch(error=>{
   if(!button.isConnected)return
   const message=button.closest('section,p')?.querySelector('.reviewProblem')||document.createElement('small')
   message.className='reviewProblem'
   message.setAttribute('role','alert')
   message.textContent=error.message
   button.after(message)
  }).finally(()=>{button.disabled=false})
  return
 }
 const link=e.target.closest('[data-classification]')
 if(link){showClassification(link).catch(report);return}
 const b=e.target.closest('[data-verify]')
 if(b)previewVerification([{id:Number(b.dataset.verify),revision:Number(b.dataset.revision)}]).catch(report)
})

// Only an explicit decision on the displayed revision can publish a proposal.
function reviewEntry(x){
 return {id:x.item,revision:x.revision,signature:x.signature}
}
function comparing(x){return ['queued','working'].includes(x.comparison?.status)}
function opinionWarning(x){return !!x.comparison&&x.comparison.status!=='agreement'}
function unsentOpinion(x){return x.comparison?.status==='interrupted'&&x.comparison.calls===0}
function renderOpinions(batch,el=$('#liveOpinions')){
 if(!el)return
 el.hidden=!batch||(el.id==='liveOpinions'&&!!batch.finishedAt)
 if(el.hidden)return
 const {total,returned,queued,item,step,failed,creditUnits,usd,unknown,finishedAt,estimatedFinish}=batch
 el.classList.toggle('finished',!!finishedAt)
 const when=finishedAt?(failed?'Ended with gaps':'Finished')+' · '+date(finishedAt):
  !estimatedFinish?'Estimating finish…':estimatedFinish*1000<=Date.now()?'Updating finish estimate…':
  'Est. finish '+new Date(estimatedFinish*1000).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'})
 const amount=creditUnits!=null?'≈ '+(creditUnits/1e8).toFixed(creditUnits<500000?5:2)+' Codex credits used':
  usd!=null?'≈ $'+(usd/1e9).toFixed(4)+' API cost':unknown?(batch.awaiting?'Cost appears after the first reply':'Usage unavailable'):'No calls yet'
 const missing=unknown-(batch.awaitingCount??(batch.awaiting?1:0))
 const suffix=missing?' · Usage incomplete':''
 const detail=[batch.activeCount>1&&batch.activeCount+' documents reviewing',item&&'Document #'+item,item&&step.replace(/^comparison /,'Section '),
  queued&&queued+' queued',batch.archived&&batch.archived+' automatically archived',
  failed&&failed+' without a result',batch.model?.replace(/^codex:/,'')].filter(Boolean)
 const sections=!batch.regular&&batch.sections>total
 const elapsed=Math.max(0,Math.floor(Date.now()/1000-batch.stepStarted))
 const activity=[batch.regular&&batch.sectionsSaved+' model replies saved',sections&&batch.sectionsSaved+' of '+batch.sections+' section replies saved',
  batch.awaiting&&(batch.awaitingCount>1?batch.awaitingCount+' review requests sent':'Review request sent'),batch.stepStarted&&Math.floor(elapsed/60)+'m '+elapsed%60+'s on this step'].filter(Boolean)
 const html='<div><strong>AI review #'+batch.batch+' · '+returned+' of '+total+' returned</strong><b>'+esc(when)+'</b></div>'+
  (finishedAt?'':'<progress aria-label="'+(sections?'Section replies saved':'Additional opinions returned')+'" value="'+(sections?batch.sectionsSaved:returned)+'" max="'+(sections?batch.sections:total)+'"></progress>')+
  (!finishedAt&&activity.length?'<div aria-live="off">'+esc(activity.join(' · '))+'</div>':'')+
  '<div><span>'+esc(detail.join(' · '))+'</span><strong>'+esc(amount)+
  (creditUnits!=null||usd!=null?suffix:'')+'</strong></div>'
 if(el.snapshot!==html){
  el.innerHTML=html
  el.snapshot=html
 }
}
function opinionProgress(rows,latestOpinions){
 const opinions=rows.filter(x=>!x.reviewedOpinion||x.reviewedOpinion!==x.comparison?.id).map(x=>x.comparison).filter(Boolean)
 if(!opinions.length)return ''
 const count=s=>opinions.filter(c=>c.status===s).length
 const active=rows.find(x=>x.comparison?.status==='working')
 const complete=count('agreement')+count('differences')+count('uncertain')
 const unsent=rows.filter(unsentOpinion).length
 const summary=latestOpinions?['Pending proposals',count('agreement')&&count('agreement')+' in agreement']:
  ['Additional opinions',complete+' of '+opinions.length+' returned',
   active&&'#'+active.item+' · '+active.comparison.message,count('queued')&&count('queued')+' queued']
 const details=[count('differences')&&count('differences')+' with differences',
  count('uncertain')&&count('uncertain')+' uncertain',count('needs review')&&count('needs review')+' failed',
  unsent&&unsent+' never sent',count('interrupted')>unsent&&(count('interrupted')-unsent)+' interrupted after submission'
 ].filter(Boolean)
 if(latestOpinions&&!details.length&&!count('agreement'))return ''
 return [...summary,...details].filter(Boolean).join(' · ')
}
function checkTime(at){
 return at?new Date(at*1000).toLocaleString('en-GB',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):''
}
function pdfStatus(x){
 const effort=x.checkEffort&&human(x.checkEffort)+' reasoning'
 const parts=x.pdfCheck==='queued'?['Queued',checkTime(x.queuedAt)]
  :x.pdfCheck==='reviewing'?['Reviewing now',effort,checkTime(x.checkAt)]
  :x.checkEvent==='pending_result'?['Reviewed · Still pending',effort,checkTime(x.checkAt),x.checkReason]
  :x.checkEvent==='pending_check'?['Review unconfirmed',effort,checkTime(x.checkAt),
   x.checkReason==='Already checked or interrupted'?'No reply saved. Usage unknown. No repeat request sent.':x.checkReason]
  :x.pdfCheck?['Automatic approval blocked',x.checkReason||x.pdfCheck]
  :x.reassessed?['Previously reassessed',checkTime(x.created)]
  :[]
 return parts.filter(Boolean).join(' · ')
}
function reviewSummary(c,update){
 if(!c)return 'No additional opinion'
 if(c.previousRevision)return 'Earlier opinion · View only'
 if(c.excludes)return 'Additional opinion recommends exclusion · '+c.model
 if(update?.length===1&&update[0]==='topics'&&c.status==='differences')return 'Opinions differ · Only topics can change'
 if(c.scope==='topics')return (c.changes?.some(d=>d.field==='topics')?'Different topics':'Same topics')+' · '+c.model
 return human(c.status)+' · '+c.model+' · '+c.message
}
function opinionValue(v,field,other){
 if(Array.isArray(v)){
  if(field==='topics')return v.map(t=>'<div'+(Array.isArray(other)&&!other.includes(t)?' class="uniqueTopic"':'')+'>'+esc(t)+'</div>').join('')||'—'
  return v.map((part,i)=>'<div class="readingPart">'+(v.length>1?'Reading '+(i+1)+'<br>':'')+opinionValue(part,field)+'</div>').join('')||'—'
 }
 if(v&&typeof v==='object')return Object.entries(v).map(([k,value])=>
  '<div><small>'+esc(human(k))+'</small>'+opinionValue(value,k)+'</div>').join('')||'—'
 return '<bdi>'+esc(['role','relationship','decision'].includes(field)?human(v):v||'—')+'</bdi>'
}
function opinionChoice(panel,c){
 return panel.querySelector('[name=saveReading]:checked')?.value==='additional'?
  {choice:'additional',opinionDigest:c.digest,checkedOriginal:true}:{}
}
function choiceText(choice){
 return choice?.choice==='additional'?'Additional opinion':'Original'
}
function contextOnly(x){
 return (x.archiveClass||x.fields?.archive_class)==='context_only'
}
function archiveAction(x){
 const fields=x.changes||x.proposal?.changes||[]
 if(!x.doc)return contextOnly(x)?'New context-only record':'New archive record'
 return fields.length===1&&fields[0]==='topics'?'Update topics only':fields.length?'Update '+fieldNames(fields):'Update existing record'
}
function reviewBadges(x,rejected=false){
 const label=x.doc?'Already archived · '+archiveAction(x):'New document'+(rejected?'':' · Awaiting approval')
 return '<div class="recordBadges">'+pill(label,x.doc?'':'blue')+
  (contextOnly(x)?pill('Context only · No decision extraction','warn'):'')+'</div>'
}
function archiveImpact(x,choice){
 const diff=x.archiveComparison,c=x.comparison
 const additional=!!c?.digest&&choice?.opinionDigest===c.digest
 const intro='<div class="recordHeader">'+reviewBadges(x,x.step==='rejected')+archiveLink(x.doc)+'</div>'
 if(diff?.stale)return intro+'<p role="alert" class="flagged">The archive record changed or is unavailable. Recheck it before approving this update.</p>'
 const message=x.step==='rejected'?'Rejected. The archive is unchanged. Return this proposal to review to reconsider it.':
  x.doc?'Approval updates the existing record. Rejecting leaves it unchanged.':
  contextOnly(x)?'Approval stores this document for reference only. Rejecting keeps it out of the archive.':
  'Approval adds this file to the archive. Decision extraction requires separate source, English and date checks.'
 const value=(key,v)=>{
  if(key==='text')return fmt(v)+' pages with text'
  if(!v||Array.isArray(v)&&!v.length)return '<small>'+(key==='topics'?'No topics stored':'Not recorded')+'</small>'
  if(key==='topics'&&Array.isArray(v))return '<div class="topicTags">'+v.map(t=>'<bdi>'+esc(subjectNames([t]))+'</bdi>').join('')+'</div>'
  return opinionValue(v,key)
 }
 const grid=!diff?'':'<div class="archiveGrid" aria-live="polite"><b>In the archive now</b><b>'+
  (x.step==='rejected'?'Rejected proposal':'After approval · '+(additional?'Additional opinion':'Original proposal'))+'</b>'+
  Object.keys(diff.proposed).map(key=>{
   const reviewer=additional&&key==='topics'?c.changes?.find(d=>d.field===key)?.reviewer:null
   return '<strong>'+esc(human(fieldNames([key])))+'</strong><div>'+value(key,diff.current[key])+'</div><div>'+value(key,reviewer??diff.proposed[key])+'</div>'
  }).join('')+'</div>'
 return intro+'<small>'+message+'</small>'+grid
}
function reviewDiff(c,choice,fields){
 if(!c)return ''
 const useReview=choice?.opinionDigest===c.digest&&!!c.digest
 const topicChoice=c.scope==='topics'
 const dates=c.dateContext
 const matching=Object.entries(dates?.matched||{}).map(([key,value])=>esc(human(key))+' '+esc(value)).join(' · ')
 const extra=Object.keys(dates?.additional||{}).length
 const side=(field,values,other)=>{
  if(field==='dates'&&values&&typeof values==='object'&&!Object.keys(values).length)return '<small>No governing date recorded</small>'
  if(!topicChoice||field!=='topics'||!Array.isArray(values)||!Array.isArray(other))return opinionValue(values,field,other)
  const unique=values.filter(t=>!other.includes(t))
  return unique.length?'<div class="topicTags">'+unique.map(t=>'<bdi class="uniqueTopic" title="'+esc(t)+'">'+esc(subjectNames([t]))+'</bdi>').join('')+'</div>':'<small>None</small>'
 }
 const grid=(changes,label)=>!changes?.length?'':'<div class="diffGrid"><b>'+label+'</b><b>Additional opinion</b>'+
  changes.map(d=>'<strong>'+esc(d.field==='role'?'Document type':d.field==='year_field'?'Date used for the year':human(d.field))+
   (d.field==='topics'?(topicChoice?' · Only differences shown':' · Highlighted topics appear on one side only'):'')+'</strong>'+
   '<div>'+side(d.field,d.original,d.reviewer)+
   (d.field==='dates'&&changes!==c.initialChanges?informationDates(fields?.information_dates):'')+
   '</div><div>'+side(d.field,d.reviewer,d.original)+'</div>').join('')+'</div>'
 const differences=c.changes||[]
 const selectable=c.scope==='topics'?['topics']:c.scope==='classification'?['title','role','topics']:null
 const active=selectable?differences.filter(d=>selectable.includes(d.field)):differences
 const other=differences.filter(d=>!active.includes(d))
 const excluded=c.evidence?.some(e=>e.decision==='exclude')
 return '<section class="comparison"><h3>Additional opinion</h3><small>'+esc(reviewSummary(c))+' · '+esc(c.effort)+'</small>'+
  (c.scope?'<fieldset class="readingChoice"><legend>Save on approval</legend>'+
   '<label><input type="radio" name="saveReading" value="original" '+(!useReview?'checked':'')+'> Original</label>'+
   '<label><input type="radio" name="saveReading" value="additional" '+(useReview?'checked':'')+'> Additional opinion</label></fieldset>'+
   '<small>'+(c.scope==='topics'?'Your choice applies to topics only.':'The chosen reading supplies the title, document type and topics. Verified dates, source and eligibility stay unchanged.')+'</small>':
   c.previousRevision?'<p>This opinion belongs to an earlier revision. Request a new opinion if you want to save an alternative.</p>':
   excluded?'<p class="flagged">Approving saves the original proposal. Reject it to keep the archive unchanged.</p>':
   c.status==='uncertain'?'<p>This opinion is incomplete or uncertain. It cannot replace the proposal.</p>':
   c.changes?.length?'<p>This opinion cannot be saved as one complete classification. Only the original can be approved.</p>':'')+
  (matching?'<p class="matchingDates">Matching dates · '+matching+'</p>':'')+
  (extra?'<details class="additionalDates"><summary>Additional dates from the reviewer ('+extra+')</summary>'+
   opinionValue(dates.additional,'dates')+'<small>These dates do not change the date used for this document.</small></details>':'')+
  grid(active,'Original proposal')+
  (other.length?'<details><summary>Other differences ('+other.length+') · Your choice won’t affect these fields</summary>'+grid(other,'Original proposal')+'</details>':'')+
  (c.initialChanges?.length?'<details><summary>Differences from the first reading</summary>'+grid(c.initialChanges,'First reading')+'</details>':'')+
  (c.issues||[]).map(x=>'<p class="flagged">Section '+esc(x.section)+' · '+esc(x.problem)+'</p>'+
   (x.reason?'<p>Reviewer’s explanation (unverified)</p><p dir="auto">'+esc(x.reason)+'</p>':'')).join('')+
  (c.evidence||[]).map(x=>'<details><summary>Section '+esc(x.section)+' · '+esc(human(x.decision))+' · Evidence</summary>'+
   [x.reason,x.evidence,x.uncertainty].filter(Boolean).map(text=>'<p dir="auto">'+esc(text)+'</p>').join('')+'</details>').join('')+
  '<small>Wording differences can trigger a flag. Agreement alone does not establish correctness.</small></section>'
}
function meetingContext(m){
 return m?'<p><a class="readingLink" target="_blank" rel="noopener" href="/api/reading-original?doc='+encodeURIComponent(m.parent)+'#page='+Number(m.page)+'">Related meeting '+esc(m.number)+' · '+esc(m.date)+' · page '+Number(m.page)+' ↗</a><small>This date belongs to the meeting.</small></p>':''
}
function inspectOriginal(item,revision){
 return `<div class="inspection"><button type="button" class="link" data-inspect="${Number(item)}" data-revision="${Number(revision)}" aria-expanded="false">Inspect original</button></div>`
}
document.addEventListener('click',event=>{
 const button=event.target.closest('[data-inspect]')
 if(!button)return
 const box=button.parentElement,open=button.getAttribute('aria-expanded')==='true'
 button.setAttribute('aria-expanded',String(!open))
 button.textContent=open?'Inspect original':'Close original'
 if(open){box.lastElementChild.remove();return}
 const view=document.createElement('div')
 box.append(view)
 const item=button.dataset.inspect,revision=button.dataset.revision
 let zoom=false
 async function render(page){
  view.innerHTML='<small role="status">Checking the original and loading page '+page+'…</small>'
  try{
   const value=await api('review-page',{item,revision,page})
   if(!view.isConnected)return
   if(value.attachment){
    view.innerHTML=`<a class="readingLink" href="/api/reading-original?item=${item}">Download original file ↗</a>`
    return
   }
   const bitmap=await createImageBitmap(new Blob([Uint8Array.from(atob(value.image),c=>c.charCodeAt(0))],{type:'image/jpeg'}))
   view.innerHTML=`<div class="pageControls"><button type="button" ${page===1?'disabled':''}>Previous</button><small>Page ${page} of ${value.pages}</small><button type="button" ${page===value.pages?'disabled':''}>Next</button><button type="button"></button></div><div class="paper" tabindex="0"><canvas aria-label="Original document ${item}, page ${page}"></canvas></div>`
   const canvas=view.querySelector('canvas')
   canvas.width=bitmap.width
   canvas.height=bitmap.height
   canvas.getContext('2d').drawImage(bitmap,0,0)
   bitmap.close()
   const [prev,next,size]=view.querySelectorAll('button')
   prev.onclick=()=>render(page-1)
   next.onclick=()=>render(page+1)
   function resize(){canvas.style.width=zoom?'200%':'100%';size.textContent=zoom?'Fit page':'Zoom in'}
   size.onclick=()=>{zoom=!zoom;resize()}
   resize()
  }catch(err){
   view.innerHTML='<small role="alert"></small>'
   view.firstChild.textContent=err.message
  }
 }
 render(1)
})
async function openMergeList(run=0,status='pending',query='',notice='',resultFilter='',saved=null){
 if(typeof status==='boolean')status=status?'rejected':'pending'
 const names={pending:'Pending',held:'Held',skipped:'Skipped',rejected:'Rejected',storage:'Awaiting storage',approved:'Approved'}
 const pending=status==='pending',history=['held','skipped','approved','storage'].includes(status)
 const fetchRows=async()=>{
  const result=await api('merge',{run,status,...(pending?{progress:1}:{})})
  return Array.isArray(result)?{rows:result}:result
 }
 let {rows,opinionBatch}=await fetchRows()
 const picked=new Set()
 openDialog('Review before merge','<h2>'+names[status]+' ('+fmt(rows.length)+')</h2>'+
  (run?'<p>Run #'+run+' · <button class="link" id="allProposals">All runs</button></p>':'')+
  (notice?'<p role="status">'+esc(notice)+'</p>':'')+
  (pending?'<section class="opinionBatch" id="reviewBatch" role="status" hidden></section><p role="status" id="reviewNotice"></p>':'')+'<div class="deskViews" id="reviewStates" style="flex-wrap:wrap" role="group" aria-label="Review status">'+
  Object.entries(names).map(([key,label])=>'<button data-review-state="'+key+'" aria-pressed="'+(key===status)+'">'+label+'</button>').join('')+'</div>'+
  '<p><small>'+({pending:'Open a proposal to see what approval will save. Rejecting keeps existing records and local files unchanged.',skipped:'A year was outside the selection, a required year was missing, or both readers excluded an unrelated government document.',held:'Open a file to check the evidence or reclassify it. Other files can continue.',rejected:'Open a rejected proposal to reconsider it.',storage:'Already approved. Open a file to retry storage without another model call.',approved:'Stored after manual approval or an authorized run policy.'})[status]+'</small></p>'+
  (pending&&runsData?.workerErrors&&Object.keys(runsData.workerErrors).length?sub('Worker results blocked before review',runsData.workerErrors):'')+
  '<div class="reviewFilters"><label class="proposalSearch">Find a result<input type="search" id="proposalQuery" dir="auto" placeholder="Municipality, run, ID, type or title"></label>'+
  (pending?'<label>Additional opinion<select id="compareFilter"><option value="">All results</option><option value="flags">Differences or uncertain</option><option value="agreement">Agreement</option><option value="none">No additional opinion</option></select></label></div><div class="flex reviewTools"><label id="bulkReading" hidden>Save on approval<select id="pickedReading"><option value="original">Original</option><option value="additional">Additional opinion</option><option value="mixed" disabled>Mixed choices</option></select></label><button class="primary" id="approvePicked" disabled>Approve selected</button><button class="link" id="comparePicked" disabled>Review selected with AI</button><button class="link" id="pickAll">Select all</button><button class="link" id="pickUnreviewed"></button><button class="link" id="removePicked" disabled>Reject selected</button><button class="link" id="stopCompare" hidden>Stop review</button></div><small id="bulkNotice" role="status"></small><small id="opinionTerms" hidden>AI review uses Codex allowance or API credits. Only eligible results can be archived automatically.</small>':'</div>')+
  (pending?'<p class="flagged" role="status" id="approvalWarning" hidden></p><section id="opinionViewer" tabindex="-1" hidden></section>':'')+
  '<small id="proposalCount"></small><div id="proposalRows"></div>')
 const input=$('#proposalQuery'),list=$('#proposalRows')
 if(pending)renderOpinions(opinionBatch,$('#reviewBatch'))
 input.value=query
 let unreviewed=[],eligible=[],removing=false
 const viewer=$('#opinionViewer'),bulk=$('#pickedReading')
 const choices=saved?.choices||new Map()
 const hasOpinion=x=>['agreement','differences','uncertain'].includes(x.comparison?.status)
 const selectedOpinions=()=>eligible.filter(x=>picked.has(x.item)&&hasOpinion(x))
 const sameOpinion=(a,b)=>a.item===b.item&&a.signature===b.signature&&a.revision===b.revision&&a.comparison?.id===b.comparison?.id&&a.comparison?.status===b.comparison?.status
 if(saved)for(const x of rows){
  const prev=saved.selected.get(x.item)
  if(prev&&sameOpinion(x,prev))picked.add(x.item)
 }
 function closeViewer(){
  viewer.hidden=true
  viewer.replaceChildren()
  viewer.current=null
 }
 async function viewOpinion(items,index,trigger){
  const x=items[index]
  viewer.current=x
  viewer.hidden=false
  viewer.innerHTML='<div class="flex"><b>'+(index+1)+' of '+items.length+'</b>'+
   (items.length>1?'<button class="link" id="prevOpinion">Previous</button><button class="link" id="nextOpinion">Next</button>':'')+
   '<button class="link" id="closeOpinion">Close comparison</button></div>'+
   '<h3>'+esc(x.city)+' · #'+esc(x.item)+'</h3><div dir="auto">'+esc(x.title)+'</div><div class="opinionBody">Loading comparison…</div>'
  const body=viewer.querySelector('.opinionBody')
  $('#closeOpinion').onclick=()=>{closeViewer();trigger.focus()}
  if(items.length>1){
   $('#prevOpinion').disabled=index===0
   $('#nextOpinion').disabled=index===items.length-1
   $('#prevOpinion').onclick=()=>viewOpinion(items,index-1,trigger)
   $('#nextOpinion').onclick=()=>viewOpinion(items,index+1,trigger)
  }
  viewer.focus({preventScroll:true})
  viewer.scrollIntoView({block:'start'})
  try{
   const fresh=await api('merge',{item:x.item})
   if(!body.isConnected)return
   if(!sameOpinion(x,fresh)){body.textContent='The opinion changed. Close this comparison and reopen it.';return}
   const c=fresh.comparison
   body.innerHTML='<div class="archiveImpact">'+archiveImpact(fresh,choices.get(c.id))+'</div>'+meetingContext(fresh.meeting)+reviewDiff(c,choices.get(c.id),fresh.fields)+inspectOriginal(x.item,x.revision)
   body.onchange=e=>{
    if(!e.target.matches('[name=saveReading]'))return
    const choice=opinionChoice(body,c)
    body.querySelector('.archiveImpact').innerHTML=archiveImpact(fresh,choice)
    if(choice.choice){
     choices.set(c.id,choice)
     picked.add(x.item)
    }else choices.delete(c.id)
    paint();update()
   }
  }catch(error){body.textContent='Could not load this comparison. '+error.message}
 }
 if(pending)$('#compareFilter').value=resultFilter
 if(run)$('#allProposals').onclick=()=>openMergeList(0,status,input.value).catch(report)
 $('#reviewStates').onclick=e=>{
  const next=e.target.dataset.reviewState
  if(next&&next!==status)openMergeList(run,next,input.value).catch(report)
 }
 function paint(){
  $('#detail h2').textContent=names[status]+' ('+fmt(rows.length)+')'
  if(pending)$('#reviewNotice').textContent=opinionProgress(rows,opinionBatch)
  for(const el of [input.closest('label'),$('#compareFilter')?.closest('label'),$('#detail .reviewTools'),$('#proposalCount')]){
   if(el)el.hidden=!rows.length
  }
  const q=input.value.trim().toLowerCase(),filter=$('#compareFilter')?.value
  const filtered=rows.filter(x=>!filter||(filter==='none'?!x.comparison||unsentOpinion(x):filter==='flags'?x.comparison&&!comparing(x)&&x.comparison.status!=='agreement':x.comparison?.status===filter)).filter(x=>[x.city,x.title,x.role,human(x.role),'#'+x.item,'run #'+x.run].join(' ').toLowerCase().includes(q))
  eligible=filtered.filter(x=>!comparing(x))
  const available=new Set(eligible.map(x=>x.item))
  for(const id of picked)if(!available.has(id))picked.delete(id)
  unreviewed=filtered.filter(x=>!x.comparison||unsentOpinion(x))
  $('#proposalCount').textContent=fmt(filtered.length)+' of '+fmt(rows.length)+' results'
  list.innerHTML=filtered.map(x=>history?
   '<article class="proposal"><small>'+esc(x.city)+' · #'+x.item+(x.run?' · Run #'+x.run:'')+'</small><button class="link" data-result="'+x.item+'" dir="auto">'+esc(x.title||'Document #'+x.item)+'</button><small>'+esc([archiveName(x.archiveClass),x.reason||human(x.detail||x.role||status)].filter(Boolean).join(' · '))+'</small>'+inspectOriginal(x.item,x.revision)+
   (x.returnSignature?meetingContext(x.meeting)+'<button class="secondary" data-return-meeting="'+x.item+'">Return to Pending</button>':'')+'</article>':
   '<article class="proposal pendingCard">'+
    '<div class="recordHeader"><label>'+(pending&&!comparing(x)?'<input type="checkbox" aria-label="Select document '+x.item+'" data-pick="'+x.item+'" '+(picked.has(x.item)?'checked':'')+'>':'')+
    esc(x.city)+' · #'+x.item+(x.run?' · Run #'+x.run:'')+'</label>'+reviewBadges(x,!pending)+'</div>'+
    '<button class="link proposalTitle" data-proposal="'+x.item+'" dir="auto">'+esc(x.title||'Document #'+x.item)+'</button>'+
    '<small>'+esc(human(x.role))+'</small>'+
    (pending&&!x.comparison&&pdfStatus(x)?'<small>'+esc(pdfStatus(x))+'</small>':'')+
    (x.comparison&&!(pending&&x.pdfCheck&&x.reviewedOpinion===x.comparison.id)?'<small class="'+(!comparing(x)&&x.comparison.status!=='agreement'?'flagged':'')+'">'+
     esc([!comparing(x)&&'AI review',checkTime(x.comparison.updated),x.comparison.effort&&human(x.comparison.effort)+' reasoning',reviewSummary(x.comparison,x.changes)].filter(Boolean).join(' · '))+'</small>':'')+
    '<div class="cardActions"><button class="secondary" data-open-proposal="'+x.item+'">'+(!pending?'Review rejection':x.doc?'Review update':'Review proposal')+'</button>'+
    (pending&&hasOpinion(x)?'<button class="link" data-opinion="'+x.item+'">'+(x.comparison.status==='agreement'?'View opinion':'View differences')+'</button>'+
     (choices.has(x.comparison.id)?'<b>Additional opinion selected</b>':''):'')+
    archiveLink(x.doc)+inspectOriginal(x.item,x.revision)+'</div></article>').join('')||
    '<p>'+(q||filter?'No matching results.':pending?'No results waiting for review.':'No '+names[status].toLowerCase()+' results.')+'</p>'
 }
 function update(keepNotice=false){
  if(!pending)return
  const count=selectedOpinions().length
  $('#viewPicked').hidden=!count
  $('#viewPicked').textContent='Compare selected ('+count+')'
  if(viewer.current&&!eligible.some(x=>sameOpinion(viewer.current,x)))closeViewer()
  $('#pickUnreviewed').textContent='Select without an opinion ('+unreviewed.length+')'
  $('#pickUnreviewed').disabled=!picked.size&&!unreviewed.length
  $('#pickAll').disabled=!eligible.length
  $('#pickAll').textContent=picked.size?'Clear selection':'Select all ('+eligible.length+')'
  $('#pickUnreviewed').hidden=!!picked.size||!unreviewed.length
  for(const id of ['#approvePicked','#removePicked'])$(id).hidden=!picked.size
  $('#opinionTerms').hidden=!picked.size
  $('#approvePicked').disabled=!picked.size||removing
  const warnings=eligible.filter(x=>picked.has(x.item)&&opinionWarning(x)).length
  $('#approvalWarning').hidden=!warnings
  const edited=selectedOpinions().filter(x=>choices.has(x.comparison.id)).length
  if(!keepNotice)$('#bulkNotice').textContent=''
  $('#bulkReading').hidden=!count
  bulk.value=!edited?'original':edited===picked.size?'additional':'mixed'
  $('#approvalWarning').textContent=warnings?warnings+' of '+picked.size+' selected proposals have review warnings. '+(edited?edited+' will use the additional opinion.':'Original proposals selected.'):''
  $('#approvePicked').textContent='Approve selected ('+picked.size+')'
  $('#removePicked').disabled=!picked.size||removing
  $('#removePicked').textContent='Reject selected ('+picked.size+')'
  $('#comparePicked').disabled=!picked.size||removing||rows.some(comparing)
  $('#comparePicked').textContent='Review selected with AI ('+picked.size+')'
  $('#stopCompare').hidden=!rows.some(comparing)
 }
 if(pending){
  $('#approvePicked').insertAdjacentHTML('beforebegin','<button class="secondary" id="viewPicked" hidden></button>')
  bulk.onchange=async()=>{
   closeViewer()
   const selected=eligible.filter(x=>picked.has(x.item))
   const notice=$('#bulkNotice'),panel=$('#detail')
   notice.textContent=''
   if(bulk.value==='original'){
    for(const x of selected)choices.delete(x.comparison?.id)
    paint();update()
    return
   }
   const saved=new Map(),opinions=selectedOpinions()
   removing=true
   panel.inert=true
   try{
    for(const [i,x] of opinions.entries()){
     if(!bulk.isConnected||!drawer.open)return
     notice.textContent='Checking saved opinion '+(i+1)+' of '+opinions.length+'…'
     const fresh=await api('merge',{item:x.item})
     if(!sameOpinion(x,fresh))throw Error('The review changed. Reopen the queue.')
     const c=fresh.comparison
     if(c.scope&&c.digest)saved.set(c.id,{choice:'additional',opinionDigest:c.digest,checkedOriginal:true})
    }
    if(!bulk.isConnected)return
    for(const x of selected){
     const id=x.comparison?.id
     if(saved.has(id))choices.set(id,saved.get(id))
     else picked.delete(x.item)
    }
    const skipped=selected.length-saved.size
    notice.textContent=saved.size+' saved opinions selected.'+(skipped?' '+skipped+' without a usable opinion left unselected and pending.':'')
    paint()
   }catch(e){
    notice.textContent='No choices changed. '+e.message
   }finally{
    panel.inert=false
    removing=false
    if(bulk.isConnected)update(true)
   }
  }
  $('#viewPicked').onclick=e=>viewOpinion(selectedOpinions(),0,e.currentTarget)
  $('#compareFilter').onchange=()=>{closeViewer();picked.clear();paint();update()}
  $('#pickAll').onclick=()=>{
   closeViewer()
   if(picked.size)picked.clear()
   else for(const x of eligible)picked.add(x.item)
   paint();update()
  }
  $('#approvePicked').onclick=async()=>{
   const selected=eligible.filter(x=>picked.has(x.item))
   if(removing||!selected.length)return
   const flagged=selected.filter(x=>opinionWarning(x)||choices.has(x.comparison?.id))
   if(flagged.length&&!confirm('Review choices and warnings for '+flagged.length+' of '+selected.length+' selected proposals.\n\n'+
     flagged.map(x=>'#'+x.item+' · '+human(x.comparison.status)+' · '+choiceText(choices.get(x.comparison.id))).join('\n')+
     '\n\n'+(flagged.some(x=>choices.has(x.comparison.id))?'Have you checked the additional opinions against the originals?':'Keep the original proposals despite these warnings?')+' Cancel to inspect them. Nothing has been stored yet.'))return
   const updates=selected.filter(x=>x.doc).length,context=selected.filter(contextOnly).length
   if(!confirm('Approve '+selected.length+' selected proposal(s) for archive storage?\n'+updates+' existing records to update · '+(selected.length-updates)+' new records · '+context+' context only.\nNo model calls. No decisions will be extracted.\n\n'+
       selected.map(x=>'#'+x.item+' · '+x.city+' · '+choiceText(choices.get(x.comparison?.id))+' · '+archiveAction(x)).join('\n')))return
   const panel=$('#detail .reviewTools'),messages=[]
   removing=true
   $('#detail').inert=true
   try{
    for(const [n,x] of selected.entries()){
     if(!panel.isConnected||!drawer.open)break
     panel.querySelector('#approvePicked').textContent='Approving '+(n+1)+' of '+selected.length
     try{
      const result=await postRun({action:'mergeDecision',decision:'merge',item:x.item,signature:x.signature,
        revision:x.revision,comparison:x.comparison?.id,acknowledge:opinionWarning(x),allowStore:true,...choices.get(x.comparison?.id)})
      messages.push('#'+x.item+(result.awaitingStorage?' approved, awaiting storage.':' stored.'))
     }catch(e){messages.push('#'+x.item+' Check status. '+e.message)}
    }
   }finally{
    removing=false
    $('#detail').inert=false
    if(state.view==='runs')refreshRuns().catch(report)
    if(panel.isConnected&&drawer.open)openMergeList(run,status,input.value,messages.join(' '),$('#compareFilter').value).catch(report)
   }
  }
  $('#removePicked').onclick=async()=>{
   const selected=eligible.filter(x=>picked.has(x.item))
   if(removing||!selected.length)return
   if(!confirm('Move '+selected.length+' pending proposal(s) to Rejected? This records a review issue for each. Original documents and archive records stay unchanged. You can reopen proposals. Existing additional opinions will become view-only.'))return
   removing=true
   const panel=$('#detail .reviewTools')
   panel.inert=true
   list.inert=true
   let done=0,error=''
   try{
    for(const x of selected){
     panel.querySelector('#removePicked').textContent='Rejecting '+(done+1)+' of '+selected.length
     await postRun({action:'mergeDecision',decision:'reject',item:x.item,signature:x.signature,
      revision:x.revision,comparison:x.comparison?.id,reason:'Removed from Pending by operator.',allowStore:false})
     done++
    }
   }catch(e){error=' Stopped. '+e.message}
   finally{removing=false;panel.inert=false;list.inert=false}
   if(state.view==='runs')refreshRuns().catch(report)
   if(panel.isConnected&&drawer.open)openMergeList(run,status,input.value,'Moved '+done+' of '+selected.length+' to Rejected.'+error,$('#compareFilter').value).catch(report)
  }
  $('#pickUnreviewed').onclick=()=>{
   for(const x of unreviewed)picked.add(x.item)
   paint();update()
  }
  $('#comparePicked').onclick=()=>{
   const selected=eligible.filter(x=>picked.has(x.item))
   const filter=$('#compareFilter').value
   const back=()=>openMergeList(run,'pending',input.value,'',filter,{choices,selected:new Map(selected.map(x=>[x.item,x]))})
   previewVerification(selected.map(reviewEntry),true,run,input.value,null,null,back).catch(report)
  }
  $('#stopCompare').onclick=()=>{if(confirm('Stop this review batch? Calls already sent can still incur charges.'))postRun({action:'stopVerification'}).catch(report)}
  list.onchange=e=>{
   if(!e.target.dataset.pick)return
   closeViewer()
   const id=Number(e.target.dataset.pick)
   if(e.target.checked)picked.add(id);else picked.delete(id)
   update()
  }
 }
 paint();update()
 watchDrawer(list,async current=>{
  const {rows:fresh,opinionBatch:batch}=await fetchRows()
  if(removing||!current())return
  opinionBatch=batch
  if(pending)renderOpinions(batch,$('#reviewBatch'))
  if(JSON.stringify(rows)===JSON.stringify(fresh))return
  const old=new Map(rows.map(x=>[x.item,x]))
  rows=fresh
  for(const id of picked){
   const next=rows.find(x=>x.item===id),prior=old.get(id)
   if(!next||next.signature!==prior.signature||next.revision!==prior.revision||next.comparison?.id!==prior.comparison?.id||comparing(next))picked.delete(id)
  }
  paint();update()
 })
 input.oninput=()=>{if(pending)closeViewer();picked.clear();paint();update()}
 list.onclick=e=>{
  const restore=e.target.closest('[data-return-meeting]')
  if(restore){
   const x=rows.find(v=>v.item===Number(restore.dataset.returnMeeting))
   restore.disabled=true
   postRun({action:'returnMeeting',item:x.item,signature:x.returnSignature})
    .then(()=>openMergeList(run,'pending','','#'+x.item+' returned to Pending.'))
    .catch(err=>{restore.disabled=false;report(err)})
   return
  }
  const opinion=e.target.closest('[data-opinion]')
  if(opinion){
   const items=eligible.filter(hasOpinion)
   return viewOpinion(items,items.findIndex(x=>x.item===Number(opinion.dataset.opinion)),opinion)
  }
  const result=e.target.closest('[data-result]')
  if(result){
   result.reviewBack=()=>openMergeList(run,status,input.value).catch(report)
   showClassification(result).catch(report)
   return
  }
  const b=e.target.closest('[data-proposal],[data-open-proposal]')
  if(b)openProposal(Number(b.dataset.proposal||b.dataset.openProposal),run,input.value,$('#compareFilter')?.value||'',()=>list.isConnected,
   {choices,selected:new Map(eligible.filter(x=>picked.has(x.item)).map(x=>[x.item,x]))}).catch(report)
 }
}
async function openProposal(id,run=0,query='',resultFilter='',current=()=>true,saved=null){
 const choices=saved?.choices
 const x=await api('merge',{item:id}),p=x.proposal,rejected=x.step==='rejected'
 if(!current())return
 const dates=typeof p.dates==='object'&&p.dates?Object.entries(p.dates).map(([k,v])=>human(k)+' · '+v).join(' / '):p.dates
 const sections=Object.entries(p.text||{})
 const savedChoice=choices?.get(x.comparison?.id)
 const approveLabel=x.doc?(archiveAction(x)==='Update topics only'?'Approve topic update':'Approve update'):contextOnly(x)?'Approve as context':'Approve and merge'
 openDialog('Review before merge','<button class="link" id="proposalBack">← Review queue</button>'+
  '<h2>'+esc(x.city)+' · #'+x.item+'</h2><h3 dir="auto">'+esc(p.title)+'</h3>'+
  '<div class="archiveImpact" id="archivePreview">'+archiveImpact(x,savedChoice)+'</div>'+
  meetingContext(x.meeting)+inspectOriginal(x.item,x.revision)+
  '<div id="proposalComparison">'+reviewDiff(x.comparison,savedChoice,x.fields)+'</div>'+
  (x.scanPdf&&!rejected?scanPanel({item:x.item,revision:x.revision}):'')+
  diagnosisSummary(x.reviewHistory,x.item)+reviewerHistory(x.reviewHistory,x.item)+
  '<h3>Original proposal &amp; evidence</h3>'+
  replacementDiff(x.previous,p)+sourceNotice(x.attribution)+
  (x.fields?fieldEvidence(x.fields):line('Document type',human(p.role))+line('Topics',(p.topics||[]).join(', ')||'No topics')+line('Dates',dates||'No date')+
  (p.model?line('Model',p.model+' · '+p.effort):''))+
  (p.publisher?line('Publisher',p.publisher)+line('Relationship',p.relationship):'')+
  '<div class="flex"><a target="_blank" rel="noopener" class="readingLink" href="/api/reading-original?item='+x.item+'">Original ↗</a>'+
  (!x.doc||!p.changes?.includes('text')?'<a target="_blank" rel="noopener" class="readingLink" href="/reader?item='+x.item+'">'+(x.doc?'Current archive text':'Full extraction')+' ↗</a>':'')+'</div>'+
  (!rejected?'<button class="secondary" id="reviewProposal">Review with AI</button>':'')+
  (x.fields?'':retryClassification(x.item,x.revision))+
  (p.reason?'<p dir="auto">'+esc(p.reason)+'</p>':'')+
  topicEvidence(p.evidence,x.item)+
  (x.fields?'':typeof p.evidence==='string'?'<p dir="auto">'+esc(p.evidence)+'</p>':sub('Source evidence by page',p.evidence))+
  (p.coverage?sub('Coverage claims',p.coverage):'')+
  (sections.length?'<h3>Text to merge · '+sections.length+' sections</h3>'+sections.map(([n,v])=>'<details><summary>Section '+esc(n)+'</summary><pre dir="auto">'+esc(v)+'</pre></details>').join(''):'')+
  (p.proof?sub('Text verification',p.proof):'')+
  '<div id="proposalActions"><p id="mergeError" role="alert"></p>'+
  (rejected?'<p>Rejection reason</p><p dir="auto">'+esc(x.message)+'</p><button class="secondary" id="reopenProposal">Return to review</button>':
   '<details><summary>Reject this result</summary>'+
   (x.comparison?.scope?'<p>The archive stays unchanged. If you reopen this proposal, the current additional opinion will be view-only.</p>':'')+
   '<label>Reason<textarea id="rejectReason" maxlength="1000"></textarea></label><button class="secondary" id="rejectProposal">Reject and record issue</button></details>'+
   (x.fields&&!x.workerLinked?'<p>Reconnect the classification worker to approve this file.</p>':x.archiveComparison?.stale?'<p>Archive changed. Review the latest record.</p>':
    '<span id="selectedReading"></span><button class="primary" id="approveProposal">'+approveLabel+'</button>'))+'</div>')
 const comparison=$('#proposalComparison')
 function previewSelection(){
  const choice=opinionChoice(comparison,x.comparison)
  $('#archivePreview').innerHTML=archiveImpact(x,choice)
  if($('#selectedReading'))$('#selectedReading').textContent=x.comparison?.scope?choiceText(choice):''
 }
 comparison.onchange=previewSelection
 previewSelection()
 $('#proposalBack').onclick=()=>{
  if(choices&&x.comparison){
   const choice=opinionChoice($('#proposalComparison'),x.comparison)
   if(choice.choice){
    choices.set(x.comparison.id,choice)
    saved.selected.set(x.item,x)
   }
   else choices.delete(x.comparison.id)
  }
  openMergeList(run,rejected,query,'',resultFilter,saved).catch(report)
 }
 if($('#reviewProposal'))$('#reviewProposal').onclick=()=>previewVerification([reviewEntry(x)],true,run,query).catch(report)
 if(comparing(x)){
  const panel=$('#proposalComparison')
  const controls=$('#detail').querySelectorAll('#approveProposal,#rejectProposal,#reviewProposal,#reopenProposal,[data-reclassify]')
  for(const b of controls)b.disabled=true
  watchDrawer(panel,async mounted=>{
   const fresh=await api('merge',{item:id})
   if(!mounted())return
   if(fresh.signature!==x.signature||fresh.revision!==x.revision){
    $('#mergeError').textContent='This proposal changed. Return to the queue to reopen it.'
    return false
   }
   x.comparison=fresh.comparison
   panel.innerHTML=reviewDiff(x.comparison,null,x.fields)
   previewSelection()
   if(!comparing(x)){
    for(const b of controls)b.disabled=false
    return false
   }
  })
 }
 async function decide(decision){
  const reason=$('#rejectReason')?.value.trim()
  if(decision==='reject'&&!reason){$('#mergeError').textContent='Enter a reason for rejecting this result.';return}
  const warning=opinionWarning(x)
  const choice=decision==='merge'?opinionChoice($('#proposalComparison'),x.comparison):{}
  if(decision==='merge'&&(warning||choice.choice)&&!confirm(choiceText(choice)+'\n\n'+(choice.choice?'Have you verified the additional opinion against the original?':'Keep the original proposal despite the review warning?')))return
  if(decision==='merge'&&!confirm(archiveAction(x)+' for '+x.city+' #'+x.item+'?\n'+(x.comparison?.scope?'Selected reading · '+choiceText(choice)+'\n':'')+(x.doc?'The original file stays in the archive.':contextOnly(x)?'This record is for reference only.':'This adds a new archive record.')))return
  const buttons=[...$('#detail').querySelectorAll('button')],err=$('#mergeError')
  buttons.forEach(b=>b.disabled=true)
  try{
   const outcome=await postRun({action:'mergeDecision',item:x.item,signature:x.signature,revision:x.revision,decision,reason,comparison:x.comparison?.id,acknowledge:warning,allowStore:decision==='merge',...choice})
   if(state.view==='runs')refreshRuns().catch(report)
   if(state.view==='documents')showList().catch(report)
   if(err.isConnected&&drawer.open){
    if(outcome.awaitingStorage)await openMergeList(run,'storage','','#'+x.item+' approved. '+outcome.problem)
    else await openMergeList(run,rejected,query,'#'+x.item+' '+({merge:'merged.',reject:'rejected.',reopen:'returned to review.'}[decision]),resultFilter)
   }
  }catch(e){err.textContent=e.message;buttons.forEach(b=>b.disabled=false)}
 }
 if(rejected)$('#reopenProposal').onclick=()=>decide('reopen')
 else{
  if($('#approveProposal'))$('#approveProposal').onclick=()=>decide('merge')
  $('#rejectProposal').onclick=()=>decide('reject')
 }
}
