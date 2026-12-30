'use strict';
const $ = id => document.getElementById(id);
const escapeText = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const text = value => '<bdi>'+escapeText(Array.isArray(value)?value.join(', '):value)+'</bdi>';
const link = (url,title) => '<a target="_blank" rel="noopener noreferrer" href="'+escapeText(url)+'">'+escapeText(title)+' ↗</a>';
const box = (title,body) => '<section class="box"><h2>'+escapeText(title)+'</h2>'+body+'</section>';
const metrics = values => '<div id="metrics">'+Object.entries(values).map(([k,v])=>'<div class="metric">'+escapeText(k)+'<strong>'+v+'</strong></div>').join('')+'</div>';
const group = (title,body) => '<details><summary>'+escapeText(title)+'</summary><div>'+body+'</div></details>';
const list = values => '<ul>'+values.map(v=>'<li>'+v+'</li>').join('')+'</ul>';
const fields = {catalog_title:'Catalogue title',publisher_title:'Publisher title',catalog_date:'Catalogue date',catalog_year_strings:'Search years',catalog_year_role:'Year role',catalog_date_role:'Date role',document_type:'Document role',source_topics:'Topics'};
let data, tab=0, timer, returnTo;
function unlock(){
  if(!/^#owner=[a-zA-Z0-9_-]{43}$/.test(location.hash))return;
  sessionStorage.setItem('owner',location.hash.slice(7));
  history.replaceState(null,'',location.pathname);
}
unlock();
function pair(x){
  const side = (heading,values)=>'<div><b>'+heading+'</b>'+Object.entries(values).sort(([a],[b])=>Object.keys(fields).indexOf(a)-Object.keys(fields).indexOf(b)).map(([key,v])=>'<p><small>'+escapeText(fields[key]||key)+'</small><br>'+text(v?.length?v:'—')+'</p>').join('')+'</div>';
  return '<div class="pair">'+side('Retained',x.before)+side('Proposed',x.after)+'</div>';
}
function evidence(x){
  const reader=data.readers.retained;
  const original=reader&&x.source&&x.state!=='restricted'?link(reader.origin+'/context-api/corpus-source/'+encodeURIComponent(x.source)+'#page=1','Retained original'):'';
  const local=x.original&&x.review?.inspection?'/original/'+x.doc+'/'+x.sha:'';
  const path=local||(reader&&x.exact&&x.state!=='restricted'?reader.origin+'/context-api/corpus-source/'+encodeURIComponent(x.doc):'');
  const proof=Object.entries(x.evidence||{}).map(([k,v])=>'<b>'+escapeText(k)+'</b> · '+(v.result?text(v.value)+' · '+text(v.result)+' ('+text(v.readers)+') · ':'')+escapeText(v.reason)+' '+(v.pages||[]).map(page=>path?link(path+'#page='+page,'Page '+page):'Page '+Number(page)).join(' '));
  const archive=local?link(local,'Inspect Collection PDF'):'';
  return original+' '+archive+(x.receipt?group('Collection review · AI evidence',list(proof)+'<div class="note">Item '+Number(x.item)+' · Merge receipt '+escapeText(x.receipt)+'</div>'):'');
}
function admission(x){
  const r=x.review;
  const related=[x.duplicates.length?'Identical or version alias · '+x.duplicates.join(', '):'',
    x.copies.length?'Registered publisher derivatives · '+x.copies.join(', '):'',
    x.revisions.length?'Publisher URL or version conflict · '+x.revisions.join(', '):'',
    x.replacement?'Approved replacement · '+x.replacement.document_id+' · '+x.replacement.sha256:''].filter(Boolean);
  const history=x.history.length?group('Local review history · '+x.history.length,list(x.history.map(v=>{
    const d=v.details||{};
    const meta=d.packet?.source;
    const scope=d.permissions?Object.keys(d.permissions).filter(k=>d.permissions[k]).join(', '):'';
    return '<b>'+text('Revision '+v.revision+' · '+v.action)+'</b> · '+text(v.at)+' · '+text(d.reviewer||'Prior local review')+
      '<br>'+text(d.reason)+' '+text(scope)+'<div class="note">'+text(d.method)+' · Scan '+Number(v.scan)+' · '+
      (v.binding===r?.binding?'Current evidence':'Earlier evidence')+(meta?'<br>'+text(meta.url)+'<br>'+text(d.packet.sha)+'<br>Review '+text(meta.review):'')+'</div>';
  }))):'';
  let html=(related.length?list(related.map(text)):'')+history;
  if(!r)return html;
  const included=r.stage==='proposed';
  const p=r.packet, source=p?.source, exposure=p?.exposure;
  const actions={'request review':'Queue for review',hold:'Hold',include:'Include in private proposal',approve:'Approve source',reject:'Reject',revoke:'Revoke approval',exclude:'Remove from proposal',reopen:'Reopen for review'};
  html+='<h3>Website admission · '+escapeText(r.stage)+'</h3><p>Website source approval · '+text(r.approval)+'<br>Private PDF inspection · '+(r.inspection?'Available':'Unavailable')+'</p>';
  if(source){
    html+='<p>'+text(source.subtype)+' · '+text(source.purpose)+'</p>';
    if(source.date_role==='meeting')html+='<p>A meeting date on an agenda or invitation is a scheduled date. It does not establish proceedings or a vote.</p>';
    if(source.date_role==='reporting')html+='<p>Reporting year only. No day assigned.</p>';
    html+=group('Reviewed metadata',list(Object.entries(r.metadata).map(([k,v])=>text(fields[k]||k)+' · '+text(v))));
    html+=group('Publisher and source version','<p>'+text(r.publisher)+'</p><div class="note">Katzrin · HTTP '+Number(source.version.http_status)+' · '+Number(source.version.bytes)+' bytes · '+Number(source.pages.length)+' pages · Original PDF<br>Captured '+text(r.capture)+'<br>'+text(source.method)+'<br>Review '+text(r.review)+'<br>Packet '+text(source.packet)+'</div>');
    if(exposure)html+=group('Visible content · '+(exposure.final==='hold'?'Held':'No visible flags'),'<p>Initial AI review · '+text(exposure.initial.reason)+'</p><p>Independent AI review · '+text(exposure.independent.reason)+'</p><div class="note">'+text(exposure.uncertainty)+'</div>');
    else html+='<p>Check every page for sensitive material and use restrictions. Hold unresolved cases for independent review.</p>';
    html+='<p>'+(included?'Listed · Original viewable · Metadata searchable':'Outside the proposed catalogue. Requested permissions cover listing, PDF display and reviewed metadata search.')+'<br>Text search, answer evidence, extraction and publication stay off.</p>';
  }
  if(included&&data.readers.candidate)html+=link(data.readers.candidate.origin+'/context-api/corpus-source/'+x.doc,'Proposed original');
  if(tab===1&&r.actions.length&&!data.error){
    const locked=!sessionStorage.getItem('owner');
    const permissions=r.actions.includes('approve')?'<fieldset><legend>For source approval only</legend>'+
      Object.entries({listing:'Private catalogue listing',original:'Original PDF display',metadata:'Reviewed metadata search',checked:'Evidence checked. No unresolved use or sensitivity concerns.'}).map(([key,label])=>'<label><input type="checkbox" name="'+key+'">'+label+'</label>').join('')+'</fieldset>':'';
    html+='<form class="reviewForm"><fieldset'+(locked?' disabled':'')+'><div class="fields"><label>Reviewer<input name="reviewer" maxlength="80" required></label><label>Reason for this decision<input name="reason" maxlength="600" required></label></div>'+permissions+
      '<div class="localActions">'+r.actions.map(k=>'<button type="button" data-action="'+k+'" data-doc="'+x.doc+'"'+(locked?' disabled':'')+'>'+actions[k]+'</button>').join('')+'</div></fieldset>'+
      '<div class="note">'+(locked?'Read-only. Use Open Website Updates.command on this Mac to enable owner actions.':'Each decision is saved on this Mac. Inclusion and removal rebuild the private Reader. Publication stays disabled.')+'</div></form>';
  }
  return html;
}
function item(x){
  const affected=Object.entries(x.impact).map(([k,rows])=>group(k+' · '+rows.length,list(rows.map(r=>text(r.title)+' <code>'+escapeText(r.id)+'</code>')))).join('');
  const details=tab===2?pair(x):'<p>'+escapeText(x.reason)+'</p>';
  return '<details id="'+escapeText(x.doc)+'"><summary>'+text(x.title)+'<span class="note">'+escapeText([x.doc,x.kind,x.state,x.history.at(-1)?.binding===x.review?.binding&&x.history.length?x.history.at(-1).action:''].filter(Boolean).join(' · '))+'</span></summary><div>'+details+
    (x.fields.length?'<p>Fields completed in Collection · '+text(x.fields)+'</p>':'')+
    (x.role?'<p>Role '+text(x.role)+' · Topics '+text(x.topics.length?x.topics:'—')+'</p>':'')+
    (tab===1?'<p>Decision source review · '+text(x.decision)+(x.records.length?' · Register IDs '+text(x.records):'')+'</p>':'')+
    '<div class="note">Original '+escapeText(x.sha||'missing')+'</div>'+evidence(x)+admission(x)+
    (affected?group('Potentially affected objects',affected):'<p>No confirmed website relationship.</p>')+'</div></details>';
}
function summary(rows){
  const count=k=>new Set(rows.flatMap(x=>(x.impact[k]||[]).map(r=>r.id))).size;
  const maps=new Set(rows.flatMap(x=>Object.keys(x.impact).filter(k=>k.startsWith('map ')).flatMap(k=>x.impact[k].map(r=>k+r.id))));
  return box('Potential impact', '<p>Direct citations reach '+count('decision')+' decisions, '+count('event')+' events, '+count('issue')+' issues and '+count('question')+' saved questions. Related objects include '+maps.size+' map references. Expand a document to inspect the links.</p><div class="note">These counts describe dependencies. Only Website differences shows changes to content.</div>');
}
function comparisons(r){
  const report=r.editorial.comparisons;
  if(!report)return '';
  const totals=c=>c.groups+' comparisons · '+c.chains+' chains · '+c.steps+' decisions · '+c.conflicts+' warnings';
  const labels={lead:'Introduction',note:'Note',members:'Ordered decisions',chains:'Chains',rows:'Rows',columns:'Columns',
    sha:'Document',external:'Additional source',date_role:'Date role',event_role:'Event date role',onlyPage:'Only this page'};
  function side(x,k,copy){
    const reader=data.readers[k];
    const open=reader?x.decisions.map(id=>{
      const key=encodeURIComponent(id);
      return '<p>'+text(id)+'<br>'+link(reader.origin+'/progress-timeline/?municipality=municipality-katzrin&view=records&record='+key,'Reader')+
        ' · '+link(reader.unified+'/?record='+key,'Unified')+'</p>';
    }).join(''):'';
    const source=([title,sha,...pages])=>{
      const url=reader?.origin+'/context-api/corpus-source/doc-'+sha.slice(0,20);
      const refs=reader?(pages.length?pages.map(p=>link(url+'#page='+p,'Page '+p)).join(' · '):link(url,'Original')):'';
      return '<p>'+text(title)+' · '+refs+'<br><small>'+text(sha)+'</small></p>';
    };
    const body=Object.entries(copy||{}).map(([key,value])=>{
      if(key==='sources')return value.map(source).join('');
      const lines=key==='rows'?value.map(row=>text(row.join(' · '))).join('<br>'):text(value);
      return '<p><small>'+escapeText(labels[key]||key)+'</small><br>'+lines+'</p>';
    }).join('');
    return '<div><b>'+(k==='retained'?'Retained':'Proposed')+'</b>'+(body||'<p>Withheld or absent</p>')+
      x.originals[k].map(source).join('')+open+'</div>';
  }
  return box('Decision comparisons · '+report.changes.length+' differences',
    '<p>Retained · '+totals(report.before)+'<br>Proposed · '+totals(report.after)+'</p>'+
    (report.changes.map(x=>'<details data-comparison="'+escapeText(x.id)+'"><summary>'+text(x.type+' · '+x.kind)+
      '<span class="note">'+escapeText(x.id)+'</span></summary><div><p>'+text(x.reason)+'</p><p>Comparisons · '+text(x.groups)+
      '<br>Chains · '+text(x.chains)+'</p><div class="pair">'+side(x,'retained',x.before)+side(x,'candidate',x.after)+
      '</div></div></details>').join('')||'<p>Comparison wording, decision chains, warnings and source references are unchanged.</p>'));
}

function briefs(r){
  const e=r.editorial;
  const wording={title:'Title',what:'Decision summary',who:'Who is affected',why:'Qualifications and context'};
  const side=(entry,k,copy)=>{
    const reader=data.readers[k];
    const heading=k==='retained'?'Retained':'Proposed';
    const decision=reader?.unified?link(reader.unified+'/?record='+encodeURIComponent(entry.id),'Open decision'):'';
    const source=reader&&copy?link(reader.unified+'/context-api/corpus-source/'+copy.doc+'#page='+copy.page,'Page '+copy.page):'';
    return '<div><b>'+heading+'</b><p>'+decision+'</p>'+(copy?
      Object.entries(wording).map(([key,label])=>'<p><small>'+label+'</small><br>'+text(copy[key])+'</p>').join('')+
      '<p>'+text(copy.doc)+' · '+source+'</p><div class="note">Review '+text(copy.review_status.replaceAll("_"," "))+' · Human review '+text(String(copy.human_review).replaceAll("_"," "))+'<br>Revision '+text(copy.revision)+'</div>':
      '<p>No brief displayed. The original decision remains available.</p>')+'</div>';
  };
  return box('Decision briefs · '+e.changes.length+' differences',
    '<p>All runs · '+e.before+' retained · '+e.after+' proposed</p>'+
    (e.changes.map(x=>'<details data-brief="'+escapeText(x.id)+'"><summary>'+text(x.type+' · '+x.kind)+'<span class="note">'+escapeText(x.id)+'</span></summary><div><p>'+text(x.reason)+' · '+text(x.validation)+'</p><div class="pair">'+side(x,'retained',x.before)+side(x,'candidate',x.after)+'</div></div></details>').join('')||
      '<p>All brief wording and source links are unchanged.</p>')+
    (e.inputs_changed?'<div class="note">The source inventory changed. Only differences in the displayed briefs are listed here.</div>':''));
}
function preview(r){
  return '<div class="grid">'+['retained','candidate'].map(k=>{
    const server=data.readers[k];
    const info=k==='retained'?r.baseline:r.candidate?.summary||r.baseline;
    return box(k==='retained'?'Retained Reader':'Proposed Reader',server&&info&&server.snapshot===info.snapshot?
      '<p>'+escapeText(info.release)+'</p><p>'+(info.document_register-info.web_copies)+' catalogue documents · '+info.web_copies+' web copies<br>'+info.indexed_documents+' indexed sources · '+info.passages+' passages</p><div class="primaryLink">'+link(server.unified+'/','Open Unified website')+'</div> '+link(server.origin+'/progress-timeline/','Open Reader')+'<p class="note">Edition '+escapeText(server.snapshot)+'</p><div class="note">Reader code '+escapeText(server.source)+'</div>':'<p>Preview unavailable</p>');
  }).join('')+'</div>'+box('Compare the archive',
    '<p>In either Reader open a decision, select the discovery panel and expand <bdi>ארכיון המסמכים</bdi>. Use the same search and catalogue date in both editions.</p>'+
    r.items.filter(x=>x.after.catalog_title).map(pair).join('')+
    '<p>Both previews use the same local Reader code. Account actions and answer generation are off. The retained preview pairs the pinned data with the verified private brief and comparison baseline. Live status is unverified. The Reader’s general date warning still applies to the wider archive.</p><button disabled>Publish</button>');
}
function decisionSection(r){
  if(r.decision_problem)return box('Decision review',text(r.decision_problem));
  if(!r.decisions?.length)return '';
  const proposed=r.decisions.filter(x=>x.active), site=data.readers.candidate;
  const synthetic=r.decisions[0].synthetic?'Synthetic verification · ':'';
  const heading=['Verified decisions','Decision review','Decision differences','Decision previews'][tab];
  const labels={approve:'Approve private use',include:'Include decision',withdraw:'Withdraw decision',revoke:'Revoke approval',hold:'Hold'};
  const show=copy=>copy?'<h3>'+text(copy.title)+'</h3><p>'+text(copy.summary)+'</p><p>Issue · '+text(copy.issue||'Awaiting assignment')+
    (copy.new_issue?' · New issue · '+text(copy.new_issue.title):'')+'</p><p>Conditions · '+text(copy.conditions.join(' · ')||'None recorded')+
    '<br>Qualifications · '+text([...copy.qualifications,...copy.uncertainty].join(' · ')||'None recorded')+'</p>':'<p>Outside the decision catalogue</p>';
  const cards=r.decisions.map(x=>{
    const key=escapeText(x.id), pages=x.identity.pages, issue=x.active?.issue;
    const preview=x.active&&site?.snapshot===r.candidate?.summary.snapshot?
      link(site.unified+'/?record='+encodeURIComponent(x.resident),'Open proposed decision')+' · '+
      link(site.origin+'/progress-timeline/?research=1&municipality=municipality-katzrin&view=records&record='+encodeURIComponent(x.resident),'Open in Reader'):'';
    const changes=x.active?(x.previous?'Revised private decision':'New private decision'):
      x.state==='withdrawn'||x.state==='revoked'?'Removed from proposal':'No proposed change';
    const title=(tab===2?changes:x.state)+' · '+(x.copy?.title||x.item.reference||x.id);
    const scope=x.match.citation;
    const source='<p>Original · '+text(x.identity.doc)+' · Physical pages '+text(pages)+'<br><small>'+text(x.identity.source)+
      '</small><br>Website citation · '+text(scope?scope.doc+' · Pages '+scope.pages.join(', '):'Unavailable')+
      '<br>Historical matches · '+text(Object.keys(x.match.matches).join(', ')||'None')+'</p>';
    const predecessor=x.predecessor?'<p data-predecessor><b>Previous processing</b><br>'+
      (x.predecessor.recovered?'The Desk retired a failed attempt. No outcome was admitted. The successor passed verification. Website approval is separate.':
      'Held for reconciliation. The Desk could not establish a single retired failure with no prior outcome.')+
      '<br><small>Prior binding · '+text(x.predecessor.binding)+'</small></p>':'';
    const values=predecessor+'<p>Register · '+text(x.item.authority)+' · '+text(x.item.reference)+' · '+text(x.item.outcome)+
      '<br>'+text(x.item.content)+'<br>Meeting · '+text(x.meeting.date)+' · Action · '+text(x.item.decision_day||'Undated')+
      ' · '+text(x.item.date_role)+'</p>';
    const details=group('Verification and source revisions','<p>Register revision · '+text(x.identity.revision)+
      '<br>Processing revision · '+text(x.identity.processing)+'<br>Editorial revision · '+text(x.editorial||'Pending')+
      '<br>Current Desk audit passed · '+text(x.review)+'<br>Website authorization · '+text(x.permission)+
      '<br>Body search, generated answers, notifications and publication remain disabled.</p>');
    const inspect=tab===1?pages.map(n=>'<button type="button" data-evidence="'+key+'" data-page="'+Number(n)+'">Inspect original · page '+Number(n)+'</button>').join(' ')+
      '<div class="decisionPage"></div>':'';
    const checks=x.actions.includes('approve')?'<fieldset><legend>Private permission for this revision only</legend>'+
      [...r.decision_rights,'Evidence, wording and placement checked'].map(v=>'<label><input type="checkbox">'+text(v)+'</label>').join('')+'</fieldset>':'';
    const controls=tab===1&&x.actions.length?'<form class="reviewForm"><div class="fields"><label>Reviewer<input required name="reviewer" maxlength="80"></label>'+
      '<label>Reason<input required name="reason" maxlength="600"></label></div>'+checks+'<div class="localActions">'+
      x.actions.map(k=>'<button type="button" data-decision="'+key+'" data-op="'+k+'">'+labels[k]+'</button>').join('')+'</div></form>':'';
    const matches=Object.entries(x.match.matches);
    const retained=matches.length?list(matches.map(([id,v])=>text(id)+' · '+text(v.title)+'<br>Issue · '+text(v.issue)+
      '<br>Milestone · '+text(v.event)+'<br>Evidence · '+text(v.doc)+' · '+text(v.pages)+
      (data.readers.retained?.unified?'<br>'+link(data.readers.retained.unified+'/?record='+encodeURIComponent(id),'Open retained decision'):''))):
      '<p>No existing decision, milestone or evidence permission for this action</p>';
    const comparison='<div class="pair"><div><b>Retained</b>'+retained+'</div>'+
      '<div><b>Proposed</b>'+show(x.active)+(issue?'<p>Milestone · '+text(issue+'#'+x.resident)+'<br>'+text(scope.doc)+' · '+text(scope.pages)+
      '<br>Authorized · '+text(r.decision_rights)+'</p>':'')+'</div></div>'+
      (x.previous?group('Earlier proposed wording',show(x.previous)):'');
    const impact='<p class="note">Potential impact · '+x.impact.length+' saved questions. No automatic changes to answers, comparisons, maps or relationships.</p>'+
      (x.impact.length?group('Questions to review',list(x.impact.map(text))):'');
    return '<details data-register="'+key+'"><summary>'+text(title)+'<span class="note">'+key+' · '+text(x.resident)+'</span></summary><div>'+
      (tab===2?comparison+values:values+show(x.copy)+(matches.length?group('Check historical decisions',retained):''))+source+details+inspect+impact+preview+controls+'</div></details>';
  });
  return box(synthetic+heading+' · '+(tab>1?proposed.length:r.decisions.length),
    '<p>'+r.decisions.length+' verified · '+proposed.length+' included · Private test and review only</p>'+cards.join(''));
}
async function decisionAction(button){
  const headers={'X-Updates':'local','X-Owner-Key':sessionStorage.getItem('owner')||''};
  if(button.dataset.evidence){
    const res=await fetch('/decision-evidence/'+button.dataset.evidence+'/'+button.dataset.page,{headers});
    const box=button.closest('details').querySelector('.decisionPage');
    if(!res.ok){box.textContent='Evidence unavailable. Check the source again.';return}
    const bitmap=await createImageBitmap(await res.blob());
    const image=document.createElement('canvas');
    image.width=bitmap.width;image.height=bitmap.height;
    image.setAttribute('aria-label','Original · page '+button.dataset.page);
    image.getContext('2d').drawImage(bitmap,0,0);
    bitmap.close();
    box.replaceChildren(image);
    return;
  }
  const row=data.result.decisions.find(x=>x.id===button.dataset.decision),action=button.dataset.op;
  const form=button.form;
  if(!row||!form.reportValidity())return;
  const req={action,id:row.id,token:row.token,reviewer:form.elements.reviewer.value.trim(),reason:form.elements.reason.value.trim()};
  if(action==='approve'){
    if([...form.querySelectorAll('input[type=checkbox]')].some(n=>!n.checked)){alert('Confirm each permission and the evidence check.');return}
    req.rights=data.result.decision_rights;req.checked=true;
  }
  if(!confirm(button.textContent+' · '+row.id+'?'))return;
  button.disabled=true;
  const response=await fetch('/decision',{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify(req)});
  if(!response.ok){button.disabled=false;$('problem').hidden=false;$('problem').textContent='Decision changed or unavailable. Check for updates.';return}
  poll();
}

function render(){
  if(data?.research) return renderResearch(data.research,tab);
  if(!data?.result)return;
  const r=data.result;
  $('filter').hidden=tab>=3;
  if(tab===4)return contentDesk.show();
  if(tab===5)return residentDesk.show();
  const inRun=x=>!$('run').value||String(x.run)===$('run').value;
  const q=$('find').value.trim().toLowerCase();
  const filter=$('state').value;
  const matches=x=>filter==='approval'?x.review?.actions.includes('approve'):filter==='duplicates'?x.duplicates.length:filter==='versions'?x.replacement:!filter||x.state===filter;
  const rows=r.items.filter(x=>inRun(x)&&matches(x)&&[x.title,x.doc,x.item,x.role,...x.topics,x.before.catalog_title,x.review?.metadata?.catalog_title].join(' ').toLowerCase().includes(q));
  const count=state=>rows.filter(x=>x.state===state).length;
  const completions=rows.filter(x=>x.completion);
  const patches=rows.filter(x=>x.state!=='proposed'&&Object.keys(x.after).length);
  const admissions=rows.filter(x=>x.state==='proposed');
  const candidates=rows.filter(x=>x.review);
  const overview=box('New catalogue entries · '+admissions.length,
    '<p>'+candidates.filter(x=>x.state==='eligible').length+' ready to include · '+candidates.filter(x=>x.review.actions.includes('approve')).length+' need owner approval · '+count('held')+' held · '+count('restricted')+' restricted · '+rows.filter(x=>x.duplicates.length).length+' duplicate or version aliases</p>'+
    '<div class="note">A Collection merge alone cannot admit a source. Inspect the PDF and review history in Processing.</div>');
  const holds=r.holds.filter(inRun);
  let html='';
  if(tab===0){
    html=metrics({'Originals added':rows.filter(x=>x.run&&!x.completion).length,'Completed records':completions.length,'Identical originals':completions.filter(x=>x.exact).length,'Catalogue updates':patches.length})+overview+summary(rows)+
    box('Document changes · '+rows.length,rows.map(item).join('')||'<p>No matching documents</p>')+
    box('Reconciled baseline', '<p>'+r.archive+' archive originals · '+r.catalogue+' website documents · '+r.totals.identical+' identical · '+r.totals.versions+' approved versions with different bytes · '+r.totals['website only']+' approved website-only sources · '+r.totals['archive only']+' archive-only sources</p><div class="note">The retained package contains '+r.additions+' approved additions and '+r.versions+' citation mappings. Neither missing archive rows nor reviewed replacements remove content.</div>');
  } else if(tab===1){
    const m=r.mapping;
    html=metrics({Eligible:count('eligible'),Pending:count('pending'),Restricted:count('restricted'),Unavailable:count('unavailable')})+
      overview+box('Website source approvals','<p>Inspect the original and field evidence. Approve a source to make it selectable, then include it to rebuild the private Reader. Revocation removes the entry. The historical register below stays read-only.</p><div class="note">'+text(r.approval_file)+'<br>'+text(r.approval_id||'Approval file missing')+'</div>')+
      box('Decision Desk · '+m.imports,'<p>'+text(m.collection)+' · '+m.code+' · '+text(m.desk)+' · '+text(m.reader)+'</p><p>'+m.active+' active documents · '+m.records+' register rows. '+rows.filter(x=>x.decision==='eligible').length+' originals are eligible for source review. Eligibility does not authorize extraction or publication. Hebrew candidates cannot enter this edition.</p>')+
      box('Document processing · '+rows.length,'<p>Choose a document to inspect its evidence and available review actions.</p>'+rows.map(item).join(''))+
      box('Collection holds and failures · '+holds.length,'<p>Separate from merged documents. Counts follow the selected run.</p>'+holds.map(x=>group('Item '+x.item+' · '+x.state,text(x.reason))).join(''))+
      box('Scan history',list(data.history.map(([id,at,s,e])=>escapeText([id,at,s,e].filter(Boolean).join(' · ')))));
  } else if(tab===2){
    html=briefs(r)+comparisons(r)+box('Proposed additions · '+admissions.length,'<p>'+r.catalogue+' retained documents → '+(r.catalogue+Object.keys(r.admissions).length)+' proposed. New originals add no searchable passages.</p>'+admissions.map(item).join(''))+
      box('Catalogue changes · '+patches.length,'<p>Across this edition, '+r.changes+' metadata records and '+(r.candidate?.titles.length||0)+' indexed passage title'+(r.candidate?.titles.length===1?'':'s')+' changed. '+(r.candidate?.weekly?'Existing decisions, saved answers, official pages and maps are unchanged.':'Decision text, timeline entries, saved answers, official pages and maps are unchanged.')+'</p>'+ (patches.map(item).join('')||'<p>No differences in this selection.</p>'))+summary([...patches,...admissions]);
  } else html=preview(r);
  $('view').innerHTML=decisionSection(r)+html;
}
async function poll(){
  clearTimeout(timer);
  try{
    const response=await fetch('/state',{headers:{'X-Owner-Key':sessionStorage.getItem('owner')||''}});
    data=await response.json();
    const r=data.result;
    $('status').textContent=data.busy||!r||data.error?data.message:'Checked '+new Date(r.checked).toLocaleString()+' · '+(r.first?'First inventory':Object.keys(r.delta).length+' new observations')+(r.reused?' · Candidate reused':'');
    $('problem').hidden=!data.error;
    $('problem').textContent=data.error+(data.error&&r?' Showing the last completed comparison.':'');
    $('check').disabled=data.busy;
    document.querySelectorAll('[data-action]').forEach(button=>button.disabled=data.busy||!sessionStorage.getItem('owner'));
    if(r&&!data.busy){
      const prior=$('run').value;
      const runs=[...new Set([...r.items,...r.holds].map(x=>x.run).filter(Boolean))].sort((a,b)=>b-a);
      $('run').innerHTML='<option value="">All runs and backlog</option>'+runs.map(n=>'<option>'+Number(n)+'</option>').join('');
      $('run').value=$('ready').hidden?String(runs[0]||''):prior;
      const initial=$('ready').hidden;
      $('ready').hidden=false;
      if(returnTo){openDocument(returnTo);returnTo=null;}
      else if(initial&&location.hash)openDocument();
      else render();
    }
    if(data.busy)timer=setTimeout(poll,1300);
  }catch(e){
    $('status').textContent='Local service unavailable. Retrying…';
    timer=setTimeout(poll,2500);
  }
}
function openDocument(doc=location.hash.slice(1)){
  if((doc==='resident'||doc==='resident-test')&&document.querySelector('nav [data-desk=resident]')){
    document.querySelector('nav [data-desk=resident]').click();
    return;
  }
  if((doc==='content'||doc==='content-simulation')&&document.querySelector('nav [data-desk]')){
    document.querySelector('nav [data-desk]').click();
    return;
  }
  const x=data?.result?.items.find(x=>x.doc===doc);
  if(!x){render();return;}
  $('find').value=x.doc;
  $('state').value='';
  $('run').value=x.run?String(x.run):'';
  document.querySelectorAll('nav button')[1].click();
  const card=$(doc);
  if(card){card.open=true;card.scrollIntoView({block:'start'});}
}
window.addEventListener('hashchange',()=>{unlock();if(data?.result)openDocument();});
document.querySelectorAll('nav button').forEach((button,index)=>button.onclick=()=>{
  document.querySelector('nav .active').classList.remove('active');
  if(tab===4&&index!==4&&location.hash.startsWith('#content'))history.replaceState(null,'',location.pathname);
  if(tab===5&&index!==5&&location.hash.startsWith('#resident'))history.replaceState(null,'',location.pathname);
  button.classList.add('active'); tab=index; render();
});
$('run').onchange=$('state').onchange=$('find').oninput=render;
$('view').onsubmit=event=>event.preventDefault();
$('view').onclick=async event=>{
  const decision=event.target.closest('button[data-decision],button[data-evidence]');
  if(decision&&!data.busy)return decisionAction(decision);
  const button=event.target.closest('button[data-action]');
  if(!button||data.busy)return;
  const {action,doc}=button.dataset;
  const x=data.result.items.find(x=>x.doc===doc);
  if(!x?.review?.actions.includes(action))return;
  const form=button.form;
  const req={action,doc,scan:data.result.scan,binding:x.review.binding};
  if(action!=='request review'){
    if(!form.reportValidity())return;
    req.reviewer=form.elements.reviewer.value.trim();
    req.reason=form.elements.reason.value.trim();
    if(!req.reviewer||!req.reason)return;
  }
  if(action==='approve'){
    const inputs=[...form.querySelectorAll('[type=checkbox]')];
    if(inputs.some(n=>!n.checked)){window.alert('Confirm every requested permission and the evidence check to approve this source.');return;}
    req.permissions=x.review.packet.requested;
    req.checked=true;
  }
  if(['revoke','exclude','include','approve'].includes(action)&&!window.confirm(button.textContent+' · '+x.title+'? Publication stays off.'))return;
  button.disabled=true;
  const response=await fetch('/review',{method:'POST',headers:{'X-Updates':'local','Content-Type':'application/json','X-Owner-Key':sessionStorage.getItem('owner')},
    body:JSON.stringify(req)});
  if(!response.ok){button.disabled=false;$('problem').hidden=false;$('problem').textContent=response.status===403?'Open Website Updates.command again to authorize this tab.':'Review unavailable. Check for updates and inspect the current evidence.';return;}
  returnTo=doc;
  poll();
};
$('check').onclick=async()=>{
  $('check').disabled=true;
  try{await fetch('/check',{method:'POST',headers:{'X-Updates':'local'}});}finally{poll();}
};
poll();
