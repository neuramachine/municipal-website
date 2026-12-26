'use strict';
// Loaded only by the isolated synthetic Website Updates launcher.
function renderResearch(r,tab){
  $('filter').hidden=true;
  $('check').disabled=!r.owner;
  $('status').textContent='Synthetic research · '+r.stage;
  const job=r.jobs.at(-1), rev=r.rev, s=job?.scope;
  const button=(action,title)=>r.owner?'<button data-exercise="'+action+'">'+escapeText(title)+'</button>':'';
  const actions=html=>html?'<div class="localActions">'+html+'</div>':'';
  const details=(v)=>'<p class="note">'+escapeText(v)+'</p>';
  const hebrew=v=>'<p lang="he" dir="rtl">'+escapeText(v)+'</p>';
  const source=(id,n)=>link('/evidence?source='+encodeURIComponent(id)+'&page='+n,id+' · p. '+n);
  const gate= !r.present ? button('arrival','Add historical report') :
    job?.state==='queued' ? button('run','Run scripted investigation') :
    ['paused','running'].includes(job?.state) ? button('run','Resume') :
    rev&&!rev.grants.includes('editorial') ? button('editorial','Simulate editorial approval') :
    rev&&!rev.grants.includes('include') ? button('include','Include this revision privately') :
    rev&&!r.previews.candidate ? button('build','Build paired preview') : '';
  const status=r.withdrawn?'Source withdrawn. Dependent access is blocked.':
    !job?'Existing reviewed decision and resident answer. No additional evidence yet.':
    job.state==='queued'?'The report mentions a school and account already under review. No worker has started.':
    rev?'The report supports an expenditure. Physical completion remains unresolved.':job.reason||r.stage;
  let html=box('Cedar School · Library extension',hebrew(r.question)+'<p>'+escapeText(status)+'</p>'+
    actions(gate)+details('Scripted exercise only. Publication, external search and model calls are disabled.'));
  if(tab===0){
    html+=box('Research trigger',s?'<p>'+text(s.trigger)+' · '+text(s.source)+'</p>'+
      '<h3>Potential matches</h3>'+list(Object.entries(s.leads).map(([k,v])=>text(k)+' · '+text(v)))+
      '<h3>Affected records</h3>'+text(s.potential)+details('A shared identifier starts an investigation. Only source review can establish a link.')+
      '<h3>Direct dependencies</h3>'+text(s.confirmed.length?s.confirmed:'No previous references to this original.'):
      '<p>One approval, one linked issue and a previously reviewed question.</p>'+hebrew(r.before));
    html+=box('Decision Desk · private',text(r.private)+' dependency records across the two synthetic histories.'+
      details('No permission for worker disclosure, display, indexing or generation.'));
  }else if(tab===1){
    const review=r.findings.filter(x=>!x.field.startsWith('reading/'));
    const reading=r.findings.filter(x=>x.field.startsWith('reading/'));
    html+=metrics({'Assignments':r.turns.length,'Page readings':reading.length,'Reviewed fields':review.length,
      'Disputes':review.filter(f=>f.adjudication).length});
    const finding=f=>group(f.field+' · '+f.result,
      ['initial','independent','adjudication','final'].filter(k=>f[k]).map(k=>
        '<h3>'+escapeText(k)+'</h3><p>'+text(f[k].value)+'</p>'+details(f[k].reason)).join('')+
        [...new Set(f.proof.map(x=>source(x.source,x.physical)))].join(' '));
    if(rev)html+=box('Findings and source review',review.map(finding).join('')+
        '<h3>Missing evidence</h3>'+text(rev.gap)+details('Potential motion referred to a private queue. Nothing was sent to Decision Desk.'))+
      box('Checked English · simulated',reading.map(finding).join(''));
    html+=box('Assignments and evidence requests',r.turns.map(t=>group(t.seq+' · '+t.role+' · '+t.phase+' · '+t.request+' '+(t.query||''),
      text(t.why)+details(t.state+' · '+t.assignment))).join('')||'Awaiting an investigation.')+
      box('Recent activity',list(r.history.map(h=>text(h.at)+' · '+text(h.stage))));
  }else if(tab===2){
    const a=rev?.knowledge.assertion;
    html+=box('Resident answer','<div class="pair"><div><b>Retained</b>'+hebrew(r.before)+'</div><div><b>Proposed</b>'+
      (rev?hebrew(rev.accepted.answer):'<p>No eligible revision.</p>')+'</div></div>');
    if(a)html+=box('Added event · '+a.source_date,hebrew(rev.accepted.event)+source('audit',a.evidence.physical)+
      ' '+source('minutes',1))+box('Offline knowledge changes',
      '<p>Account '+text(a.account)+' · '+text(a.stage)+' · '+text(a.amount)+' '+text(a.currency)+'</p>'+
      '<p>'+text(a.period)+' · '+text(a.evidence.header_path)+' · column '+a.evidence.column+'</p>'+
      '<p>'+text(rev.knowledge.relationship.basis)+' · '+text(rev.gap)+'</p>'+
      details('No additional decision. Aliases are for discovery only. Generated answers and vectors are disabled.')+
      details('Revision '+rev.id+' · '+(rev.grants.join(', ')||'Awaiting editorial approval')));
  }else{
    for(const side of ['retained','candidate']){
      const p=r.previews[side];
      if(!p) continue;
      html+=box((side==='retained'?'Retained':'Proposed')+(p.edition===r.previews.active?' · active':''),
        link(p.url,'Open Hebrew answer')+actions('<button data-retrieve="'+side+'">Retrieve original evidence</button>')+
        '<div id="result-'+side+'"></div>'+details(p.edition));
    }
    html+=box('Access and recovery',details(r.previews.active?'Website and knowledge share the same edition.':'Active edition blocked. Select a valid pair to recover.')+
      actions((r.previews.candidate?button('withdraw','Withdraw synthetic report'):'')+
        (r.active!==r.previews.retained?.edition?button('rollback','Restore retained pair'):'')));
  }
  $('view').innerHTML=html;
}
document.addEventListener('click',async event=>{
  const b=event.target.closest('[data-exercise],[data-retrieve]');
  if(!b||b.disabled)return;
  b.disabled=true;
  try{
    const side=b.dataset.retrieve;
    if(side){
      const res=await fetch('/lookup?side='+side+'&q=0314-22');
      if(!res.ok)throw Error('Evidence unavailable');
      const response=await res.json();
      const hit=response.hits[0];
      if(!hit||response.edition!==data.research.previews[side]?.edition)throw Error('Edition changed');
      $('result-'+side).innerHTML=hit.evidence.map(x=>'<h3>Original · page '+x.physical+'</h3>'+
        '<p dir="ltr">'+text(x.quote)+'</p><p class="note">'+text(x.sha)+'</p>').join('')+
        (hit.verified.uncertainty?'<p>Completion unresolved · '+text(hit.verified.uncertainty.missing)+'</p>':'');
      return;
    }
    const res=await fetch('/exercise',{method:'POST',headers:{'X-Updates':'local','Content-Type':'application/json',
      'X-Owner-Key':sessionStorage.getItem('owner')},body:JSON.stringify({action:b.dataset.exercise,revision:data.research.rev?.id})});
    if(!res.ok)throw Error('Action unavailable. Check the active evidence and revision.');
    await poll();
  }catch(e){$('problem').hidden=false;$('problem').textContent=e.message;}
  finally{b.disabled=false;}
});
