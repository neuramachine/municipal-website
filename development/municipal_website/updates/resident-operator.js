'use strict';
const residentDesk=(()=>{
  if(location.host!=='127.0.0.1:32240')return;
  const trigger=document.createElement('button');
  trigger.dataset.desk='resident';
  trigger.textContent='Resident updates';
  document.querySelector('nav').append(trigger);
  const header=()=>({'X-Owner-Key':sessionStorage.getItem('owner')||''});
  const tools=html=>'<div class="contentTools">'+html+'</div>';
  const warning=value=>value?'<p class="contentProblem" role="alert">'+text(value)+'</p>':'';
  const fmt=n=>Number(n||0).toLocaleString('en');
  const btn=(key,title,primary=false)=>'<button'+(primary?' class="primary"':'')+' data-resident="'+key+'">'+title+'</button>';
  const task={update:'Checking the database and preparing private content…',scan:'Checking source changes…',process:'Investigating and verifying originals…',
    open:'Checking evidence and starting the Reader…',approve:'Rechecking the private proposal…',rollback:'Restoring the earlier private edition…'};
  const viewNames={before:'Before',after:'Proposed'};
  let current,version=0,refresh,sending=false;
  function page(sha,n,title){
    return link('http://127.0.0.1:31986/context-api/corpus-source/doc-'+encodeURIComponent(sha.slice(0,20))+
        '#page='+Number(n),title);
  }
  function sources(s){
    return (s.items||[]).map(row=>{
      const d=s.proposal?.decisions?.[row.sha];
      const scope=row.reason?'Held':d?d.status:row.selected?'Selected':'Queued';
      return '<li><strong>'+text(row.title||row.sha.slice(0,12))+'</strong><br>'+
        text(scope)+' · '+text(row.kind.replaceAll('_',' '))+(row.pages?' · '+fmt(row.pages)+' pages':'')+
        (row.fields.length?' · '+text(row.fields.join(', ')):'')+
        (row.required?' · '+fmt(row.required)+' linked questions':'')+
        '<br>'+(row.reason?text(row.reason):page(row.sha,1,'Original PDF'))+
        (d?' · '+text(d.pages.length?'Inspected pages '+d.pages.join(', '):'No page inspected')+
             '<div dir="auto">'+text(d.reason)+'</div>':'')+'</li>';
    }).join('');
  }
  function compare(s,edit){
    const q=s.proposal, urls=s.previews;
    const url=(k,id)=>s.mode==='resident'?urls[k]+(id?'#investigation='+encodeURIComponent(id):''):
      urls[k]+'/?browse=discover'+(id?'&investigation='+encodeURIComponent(id):'');
    const side=(k,id)=>urls[k]?link(url(k,id),
        viewNames[k]+(id?'':' Reader')):'';
    if(!q)return urls.before?tools(link(url('before'),'Open current Reader')):'';
    const counts=['before','after'].map(k=>{
      const v=q[k];
      return '<div><b>'+viewNames[k]+'</b><p>'+fmt(v.questions)+' questions<br>'+fmt(v.rows)+' index records<br>'+
        fmt(v.links)+' story links<br>'+fmt(v.referrals)+' Decision Desk referrals</p>'+side(k)+'</div>';
    }).join('');
    const prior=c=>c.history?.length?group('Earlier Reader entries · '+fmt(c.history.length),
      '<p class="note">Compare earlier outcomes with the proposed wording. These titles are for navigation only.</p>'+
      '<div dir="auto">'+list(c.history.map(v=>text(v)))+'</div>'+
      (urls.before?link(urls.before+(s.mode==='resident'?'#':'/?')+'project='+encodeURIComponent(c.project)+'&layer=2','Open earlier project') : '')):'';
    const cards=(q.cards||[]).map(c=>group(c.title,(c.subject?'<p dir="auto">'+text(c.subject)+'</p>':'')+
      '<p>'+text(c.views.join(' · ').replaceAll('_',' '))+
      ' · '+text(c.notice)+'</p>'+(c.was?'<h3>Earlier answer</h3><p dir="auto">'+text(c.was)+'</p>':'')+
      prior(c)+
      '<h3>Proposed answer</h3><p dir="auto">'+text(c.answer)+'</p><p dir="auto">'+text(c.unknown)+'</p>'+
      '<h3>What changed</h3><p dir="auto">'+text(c.change)+'</p>'+
      c.pages.map(p=>group(p.title+' · page '+p.page,'<p dir="auto">'+text(p.excerpt)+'</p>'+page(p.sha,p.page,'Original page'))).join('')+
      tools((c.was?side('before',c.id):'')+side('after',c.id)))).join('');
    const gaps=q.holds?.length?group('Unresolved evidence · '+q.holds.length,
      list(q.holds.map(h=>(h.group?'Delivery '+fmt(h.group)+' · ':'')+text(h.doc||'')+' '+text(h.reason)+
        (h.details&&h.details!==h.reason?' · '+text(h.details):'')+
        (h.pages||[]).map(p=>'<br>'+page(p.sha,p.page,(p.title||'Original')+' · page '+p.page)).join('')))):'';
    const canApprove=edit&&urls.after&&urls.before&&!q.screened&&!s.delivery_pending&&!s.approval_hold;
    return box(s.accepted?'Included in the private edition':'Proposed changes · '+fmt(q.changed),
      '<div class="pair">'+counts+'</div>'+cards+
      (s.delivery_pending?warning('Knowledge preparation incomplete. Use Update Katzrin content to finish the existing study.'):
        s.properties!=null?'<p>'+fmt(s.properties)+' reviewed properties in this batch · RAG eligibility is checked at retrieval.</p>':'')+
      '<p>'+fmt(q.pending)+' pending documents · '+fmt(q.held)+' held changes</p>'+gaps+
      (s.approval_hold?warning(s.approval_hold):q.screened?'<p class="note">Independent AI assessment. The comparison excludes rejected answers from the Reader and search. The original results are preserved. Local approval is disabled.</p>':
      '<p class="note">Independent AI review. Local approval updates the private Reader and its search index together. No publication, formal decision admission or messages.</p>')+
      (canApprove?tools(s.accepted?btn('rollback','Restore previous local edition'):btn('approve','Approve local changes',true)):''));
  }
  function draw(s){
    const test=s.mode==='resident-test';
    const active=task[s.operation]||(s.busy?'Another workspace is busy.':'');
    const edit=s.owner&&!active&&!data.busy&&!data.error;
    let controls=btn('refresh','Refresh');
    if(edit)controls=btn('scan','Scan sources',test&&!s.selected&&!s.proposal)+controls;
    if(!test&&s.owner)controls=(edit?btn('update','Update Katzrin content',true):
      '<button disabled>Update Katzrin content</button>')+controls;
    const p=s.progress||{}, ready=!s.stale&&s.available;
    const model=p.model==='gpt-6.3-astra'&&p.effort==='medium'?'Astra Medium':[p.model,p.effort].filter(Boolean).join(' ');
    const start=ready&&edit&&!s.proposal&&s.selected&&['ready','signed','review','verifying'].includes(p.state);
    if(start)controls+=btn('process',p.state==='review'||p.state==='verifying'?'Finish private proposal':'Research and propose',true);
    if(ready&&edit&&(!s.previews.before||(s.proposal&&!s.previews.after)))controls+=btn('open',s.proposal?'Open comparison':'Open current Reader');
    let html=box(test?'Private test · Katzrin':'Resident investigations · Katzrin',
      '<div class="note">'+(test?'Simulated arrivals from the archive. Changes stay in the test workspace':'Reviewed questions, stories and offline search')+
      ' · <a href="#'+(test?'resident':'resident-test')+'">'+(test?'Back to current sources':'View private test')+'</a></div>'+
      tools(controls)+(!test&&s.owner?'<p class="note">Manual update only · checks new and revised sources, then prepares a private Reader and RAG proposal using signed-in Codex. Up to 20 PDFs. No publication.</p>':'')+
      (s.update_message&&!s.busy&&!s.problem&&!s.approval_hold?'<p role="status">'+text(s.update_message)+'</p>':'')+'<div id="residentError" role="alert"></div>'+warning(s.problem)+warning(s.stale)+
      '<div role="status">'+text(active||(!s.available?'No study opened.':s.stale?'Review the updated sources.':
      !s.changes?'No new source changes.':s.proposal?.screened?'Quality check failed. Reviewers withheld '+fmt(s.proposal.held)+(s.proposal.held===1?' answer.':' answers.')+' Inspection only.':s.proposal?'Independent review complete.':
        s.owner?fmt(s.selected)+' selected for this investigation.':'Inspection available in the owner session.'))+'</div>'+
      (start&&['ready','signed'].includes(p.state)?'<p class="note">Signed-in Codex · '+text(model)+' · up to 20 searchable PDFs including references. No retries.</p>':'')+
      (s.available&&!s.owner?'<p class="note">Read only. Open Website Updates.command on this Mac for owner controls.</p>':''));
    if(ready){
      html+=metrics({'Source changes':fmt(s.changes),'Linked questions':fmt(s.affected),'Answers withheld':fmt(s.withheld),'Pending documents':fmt(s.proposal?.pending??s.pending)});
      if(p.state!=='ready'||active)html+=box('Investigation · '+(p.state==='review'?'reviewed':p.state||'starting'),
        '<p>'+fmt(p.turns)+' assignments · '+fmt(p.tokens)+(p.budget?' / '+fmt(p.budget):'')+' reported tokens'+
        (p.groups?' · '+fmt(p.state==='review'?p.groups:p.completed)+' of '+fmt(p.groups)+' deliveries':'')+'</p>'+
        '<p class="note">'+text([p.model,p.effort].filter(Boolean).join(' · '))+' · Credit usage unavailable</p>'+warning(p.reason));
      html+=compare(s,edit);
      html+=box('Source review · scan '+fmt(s.scan),
        '<p>'+fmt(s.count)+' questions in the current private edition'+(s.reader_changed?' · Reader edition changed':'')+'</p>'+
        (s.geo_held?warning('Geographic links need review. They are withheld in this edition.'):'')+
        (s.items?.length?'<ul class="contentList">'+sources(s)+'</ul>':''));
    }
    $('view').innerHTML=html;
    $('check').disabled=data.busy||s.busy;
    if(s.busy)refresh=setTimeout(()=>{if(tab===5)show(false)},4000);
  }
  async function show(loading=true){
    clearTimeout(refresh);
    const seq=++version;
    const mode=location.hash==='#resident-test'?'resident-test':'resident';
    if(loading)$('view').innerHTML=box('Resident updates','Checking the local edition…');
    try{
      const response=await fetch('/content/'+mode,{headers:header()});
      if(!response.ok)throw Error();
      const state=await response.json();
      if(tab===5&&seq===version){current=state;draw(current)}
    }catch(e){
      if(tab===5&&seq===version)$('view').innerHTML=box('Resident updates',warning('Local comparison unavailable.')+btn('refresh','Refresh'));
    }
  }
  async function act(b){
    const action=b.dataset.resident;
    if(action==='refresh')return show();
    if(!current?.owner||current.busy||sending)return;
    if(['approve','rollback'].includes(action)&&!confirm(b.textContent+'? Only this private workspace will change.'))return;
    sending=true;b.disabled=true;
    try{
      if(action==='update'){
        const response=await fetch('/update-katzrin',{method:'POST',headers:{...header(),'X-Updates':'local'}});
        if(!response.ok)throw Error(response.status===403?'Open the owner launcher again.':'An update is already running.');
        return await poll();
      }
      const r=await fetch('/content/'+current.mode,{method:'POST',headers:{...header(),'X-Updates':'local','Content-Type':'application/json'},
        body:JSON.stringify({action,case:current.case,edition:current.edition})});
      if(!r.ok)throw Error(r.status===403?'Open the owner launcher again.':'Refresh the current investigation.');
      if(tab===5)await show();
    }catch(e){if($('residentError'))$('residentError').textContent=e.message;b.disabled=false}
    finally{sending=false}
  }
  document.getElementById('view').addEventListener('click',event=>{
    const b=event.target.closest('button[data-resident]');
    if(b&&tab===5)act(b);
  });
  return {show};
})();
