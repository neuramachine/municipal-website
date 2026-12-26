'use strict';
const contentDesk=(()=>{
  if(location.host!=='127.0.0.1:32240')return;
  const trigger=document.createElement('button');
  trigger.dataset.desk='content';
  trigger.textContent='Content updates';
  document.querySelector('nav').append(trigger);
  let state,mode,seq=0,refresh=null,sending=false;
  const header=()=>({'X-Owner-Key':sessionStorage.getItem('owner')||''});
  const page=(sha,n=1)=>link('http://127.0.0.1:32242/context-api/corpus-source/doc-'+encodeURIComponent(sha.slice(0,20))+'#page='+Number(n),'PDF · '+sha.slice(0,7)+' p. '+n);
  const cite=rows=>rows.map(x=>page(...x)).join(' · ');
  const tools=html=>'<div class="contentTools">'+html+'</div>';
  const warning=msg=>msg?'<p class="contentProblem" role="alert">'+text(msg)+'</p>':'';
  const canEdit=()=>state.owner&&!state.busy&&!state.operation;
  const btn=(key,title,primary=false,disabled=false)=>'<button data-content="'+escapeText(key)+'"'+
    (primary?' class="primary"':'')+(disabled?' disabled':'')+'>'+escapeText(title)+'</button>';
  const counts=c=>c.issues+' issues · '+c.events+' milestones · '+c.questions+' questions · '+c.records+' registered decisions';
  const kind={answer:'Resident question',milestone:'Timeline milestone',decision:'Decision Desk',summary:'Summary',status:'Status update',
    affected:'Who is affected',place:'Location',context:'Why it matters',gap:'Open evidence',story:'Story',council:'Council question',
    connection:'Relationship',comparison:'Comparison',chain:'Sequence of actions',service:'Municipal service',finance:'Finance',
    committee:'Committee',financial_execution:'Financial execution',notice:'Notice',
    tender:'Tender',directory:'Public directory',official:'Public role',official_web:'Official website',geography:'Geography',planning:'Planning',insight:'Insight'};
  function lead(v){
    const copies=(v.copies||[]).map(c=>{
      if(c.pages?.length)return cite(c.pages.map(n=>[c.sha,n]));
      return link('http://127.0.0.1:32242/context-api/corpus-source/'+encodeURIComponent(c.doc),
        c.format==='text/html'?'Saved webpage':'Saved PDF');
    });
    return text(v.subject)+' · '+text(kind[v.kind]||v.kind)+' · '+text(v.title)+
      (copies.length?'<br>'+copies.join(' · '):'');
  }
  const fmt=n=>Number(n).toLocaleString('en');
  function intake(){
    const r=state.items, editable=canEdit()&&!['signature','signed','running','queued','verifying','preparing'].includes(state.progress.at(-1)?.state);
    const rows=r.map(x=>'<li><label>'+(editable?'<input type="checkbox" data-source="'+escapeText(x.sha)+'"'+
        (x.hold?' disabled':'')+'>':'')+'<span>'+text(x.title)+'<br><span class="note">'+text(x.kind.replaceAll('_',' '))+
        ' · '+text(x.pages??'Unknown')+' pages · '+(x.hold?text(x.hold):page(x.sha))+'</span></span></label></li>').join('');
    const hold=Object.keys(state.withdrawn||{}).length;
    return box('Incoming documents · '+r.length,(hold?warning(hold+' withdrawn originals need review.'):'')+
      (r.length?group('Inspect incoming documents','<ul class="contentList">'+rows+'</ul>'):'<p>No changed documents in this comparison.</p>')+
      (editable&&r.length?tools(btn('all','Select eligible')+btn('prepare','Prepare research',!state.standing)+
        (state.standing?btn('propose','Research and propose',true):''))+
        '<p class="note">Up to 20 searchable PDFs, including earlier sources suggested for comparison. Prepare research checks the evidence and model without sending research requests.</p>'+
        (state.standing?'<p class="note">Research and propose uses signed-in Codex for the selection, matching earlier sources and independent review. Proposals stay private and pending.</p>':''):''));
  }
  function progress(){
    const items=state.progress.slice().reverse().map((p,i)=>{
      const use=p.unconfirmed?.dispatched?
        p.turns+' completed · '+(p.unconfirmed.acknowledged?'1 acknowledged without a result':'1 submission unconfirmed')+
        ' · total token use unknown'+(p.turns?' ('+fmt(p.tokens)+' recorded)':''):
        p.turns+' / '+p.budget.turns+' requests · '+fmt(p.tokens)+' / '+fmt(p.budget.tokens)+' tokens';
      let html='<p>'+text(p.model)+' · '+text(p.effort)+' · '+use+'</p>'+
            '<p>'+Number(p.deliveries?.length??p.completed??0)+' / '+p.groups+' deliveries complete · '+
            (p.deliveries?Number(p.inspected??(p.count-p.unassigned.length))+' originals inspected':Number(p.audits||0)+' topic reviews complete')+
            '</p>'+warning(p.reason);
      if(p.directory?.length){
        html+=group('Research leads · '+p.directory.length,
          '<p class="note">Titles are research leads. Webpage claims need a separate review of the saved text. Each proposal lists the evidence checked.</p>'+
          list(p.directory.map(lead)));
      }
      if(p.directory_hold)html+=warning(p.directory_hold);
      if(p.handoff)html+='<p class="note">Private search proposal · '+Number(p.handoff.findings)+' findings · '+
        Number(p.handoff.relations)+' relationships · '+Number(p.handoff.held)+' held. Not activated.</p>';
      if(!i&&canEdit()){
        if(p.scope?.length){
          const originals=p.scope.map(file=>'<li><div><span class="note">'+
            (file.earlier?'Earlier original':'Incoming')+' · '+page(file.sha)+'</span><br>'+
            '<div dir="auto">'+text(file.title)+'</div></div></li>').join('');
          html+=group('Review selected originals','<ul class="contentList">'+originals+'</ul>');
        }
        if(p.state==='signature'){
          html+='<p>Sign this job once in Terminal. Review the scope and enter the identifier at the prompt. Then refresh here.</p>'+
            '<code>~/Desktop/projects/DocSegmantation/runs/website-updates/phase8/operator/approve approve '+escapeText(p.job)+'</code>';
        }else if(p.state==='signed'){
          html+=tools(btn('process','Start signed research',true));
        }
      }
      const status=p.state==='review'?'Research complete':p.state.replaceAll('_',' ');
      const docs=p.references?(p.count-p.references)+' incoming · '+p.references+' earlier '+(p.references===1?'original':'originals'):p.count+' documents';
      const label=(i?'Earlier job · ':'')+docs+' · '+status+
        (i?' · '+fmt(p.turns)+' responses':'');
      return i?group(label,html):'<b>'+text(label)+'</b>'+html;
    });
    return items.length?box('Research',items.join('')):'';
  }
  function card(c,index){
    const diff=c.anchors.map(x=>'<h3>Earlier entry</h3><p dir="auto">'+text(x.title)+'</p><p dir="auto">'+text(x.body)+'</p>'+cite(x.pages)).join('');
    const quote=(c.quotes||[]).map(x=>'<blockquote lang="he" dir="rtl">'+text(x)+'</blockquote>').join('');
    const evidence=state.owner?group('Source review · '+c.review,'<p>'+text(c.explanation)+'</p>'+quote+
      (c.limits?.length?'<p>Limitations · '+text(c.limits)+'</p>':'')):'<p class="note">Source review · '+text(c.review)+'</p>';
    const retired=(c.options||[]).map(o=>'<p>Replacing '+text(o.target)+' would retire '+
      (o.retired.length?cite(o.retired):'no previous citations')+'.</p>').join('');
    let select='';
    if(canEdit()){
      const actions=[['pending','Leave pending'],['reject','Exclude from preview']];
      if(c.supported){
        if(c.action==='correct'&&c.choice!=='accept'){
          c.options.forEach((o,i)=>actions.push(['correct-'+i,'Replace '+o.target+' · retire '+o.retired.length+' previous citations']));
        }else actions.push(['accept','Include privately']);
      }
      select='<select aria-label="Choice '+(index+1)+'" data-choice="'+index+'">'+
        actions.map(([v,t])=>'<option value="'+v+'"'+(v===c.choice?' selected':'')+'>'+escapeText(t)+'</option>').join('')+'</select>';
    }
    return '<article class="contentCard" data-card="'+index+'"><span class="note">'+text(kind[c.kind]||c.kind)+' · '+
      text(c.standalone?'Standalone answer':c.action)+' · '+text(c.topic)+' · '+
      text(({accept:'In private preview',reject:'Excluded',pending:'Pending'})[c.choice])+
      (c.when?' · '+text(c.when)+(c.role?' · '+text(c.role):''):'')+'</span>'+
      (diff?group('Compare with earlier content',diff):'')+'<h3 dir="auto">'+text(c.title)+'</h3><p dir="auto">'+text(c.body)+'</p>'+
      cite(c.pages)+evidence+retired+warning(c.hold)+
      tools(select+(c.url&&state.preview?link(state.preview+c.url,'See in Reader'):''))+'</article>';
  }
  function coverage(){
    if(!state.owner||!state.subjects?.length)return '';
    const fields={status:'Status',why:'Why it matters',affected:'Who is affected',place:'Location',gap:'Open questions'};
    const entries=state.subjects.map(s=>{
      const first=state.proposals.findIndex(row=>row.topic_id===s.id&&row.subject_research);
      const labels=s.unproposed.map(k=>fields[k]||k);
      const refs=s.referrals.map(r=>'<p>Requires separate '+link('http://127.0.0.1:8786/','Decision Desk review')+
        ' · '+cite(r.pages)+'</p>').join('');
      return '<article class="contentCard" data-subject="'+escapeText(s.id)+'"><h3 dir="auto">'+text(s.title)+'</h3>'+
        '<p>'+text(labels.length?'No proposal for '+labels.join(', '):'All five overview fields proposed')+'</p>'+
        refs+tools(btn('locate-'+first,'Review this subject'))+'</article>';
    });
    return group('Subject coverage · '+entries.length,
      '<p class="note">Coverage describes the proposed fields. Check the original pages for missing details before including an update.</p>'+
      entries.join(''));
  }
  function review(){
    const rows=state.proposals,batches=new Map();
    rows.forEach((c,i)=>{
      const k=c.batch+'-'+c.delivery;
      if(!batches.has(k))batches.set(k,[]);
      batches.get(k).push(i);
    });
    let html=coverage();
    for(const [k,ids] of batches){
      const p=rows[ids[0]];
      const number=state.progress.findIndex(q=>q.batch===p.batch)+1;
      const title='Delivery '+p.delivery+' · '+ids.filter(i=>rows[i].choice==='accept').length+' / '+ids.length+' included';
      const pending=ids.some(i=>rows[i].supported&&rows[i].action!=='correct'&&rows[i].choice==='pending');
      html+='<details data-delivery="'+escapeText(k)+'"><summary>'+escapeText(title)+'<span class="note">Job '+number+'</span></summary><div>'+
        (canEdit()&&pending?tools(btn('include','Select pending additions')):'')+
        ids.map(i=>card(rows[i],i)).join('')+'</div></details>';
    }
    if(rows.length&&canEdit())html+=tools(btn('build','Update private preview',true)+'<span id="selection" role="status"></span>');
    if(state.holds.length)html+=group('Held for review · '+state.holds.length,list(state.holds.map(x=>text(x.title)+' · '+text(x.reason))));
    return html?box('Review proposals',html):'';
  }
  function versions(){
    const s=state;
    const links=s.preview?tools(link(s.preview+'/','Open Reader and ask in Hebrew'))+
       '<p class="note">Search the checked updates in Hebrew. The local model selects related entries. The Reader shows their reviewed wording and sources. Earlier site content remains available to browse.</p>':'';
    const open=!s.seed&&!s.preview&&canEdit()?tools(btn('open','Open local preview')):'';
    const history=s.history.map((v,i)=>'<p>'+text(new Date(v.created*1000).toLocaleString())+' · '+text(counts(v.counts))+
        (v.edition===s.view?' · Current':canEdit()?' '+btn('restore-'+i,'Restore'):'')+'</p>').join('');
    const stats=s.search?'<p class="note">'+fmt(s.search.entries)+' searchable facts · '+fmt(s.search.reused)+' reused · '+
        fmt(s.search.embedded)+' newly indexed · '+fmt(s.search.retired)+' removed</p>':'';
    return box('Private Reader', '<p>'+text(counts(s.counts))+'</p>'+stats+links+open+
        (history?group('Earlier editions and rollback',history):''));
  }
  async function inspect(source){
    const node=$('verifiedResearch'), version=seq, web=source==='web';
    if(!node||!state.owner||mode!=='simulation')return;
    node.textContent=web?'Checking saved sections and permissions…':'Checking votes against the private register and original minutes…';
    node.dataset.source=source;
    try{
      const result=await fetch('/content/verified/'+source,{headers:header()});
      if(!result.ok)throw Error();
      const records=await result.json();
      if(version!==seq||node.dataset.source!==source)return;
      const cards=records.items.map(row=>{
        const refs=web?group('Saved sections · '+row.sections.length,row.sections.map(e=>
          '<p class="note">'+text(e.sha.slice(0,12))+' · Section '+Number(e.section)+'</p><p dir="auto">'+escapeText(e.text)+'</p>').join('')):
          '<p>'+text(row.meeting)+' · '+text(row.authority)+'</p>'+cite(row.pages);
        const limits=row.limits?'<p class="note" dir="auto">'+escapeText(row.limits)+'</p>':'';
        return '<article class="contentCard"><span class="note">'+text(kind[row.kind]||row.kind)+'</span>'+
          '<h3 dir="auto">'+escapeText(row.heading)+'</h3><p dir="auto">'+escapeText(row.body)+'</p>'+
          (web?limits+refs:refs+(limits?group('Qualifications and review notes',limits):''))+'</article>';
      });
      node.innerHTML='<p>'+cards.length+(web?' reviewed proposals from saved webpages. Current validity is unverified.':
        ' actions admitted to the private register. No changes to published decisions.')+'</p>'+
        (records.unavailable?warning(records.unavailable+' studies unavailable. Check the source or review status.'):'')+cards.join('');
    }catch{
      if(version===seq&&node.dataset.source===source)node.innerHTML=warning('Could not verify these records. Reopen Website Updates and check the evidence.');
    }
  }
  function draw(){
    const s=state, sim=mode==='simulation';
    const tabs=tools('<a href="#content">Collection inbox</a> · <a href="#content-simulation">Simulation</a>'+btn('refresh','Refresh'));
    let html=box(sim?'Simulation · Katzrin':'Collection inbox · Katzrin',tabs+
      (sim?'<p>Archived PDFs arrive in separate deliveries. The live inbox and published Reader stay unchanged.</p>':'')+
      warning(s.problem)+'<div id="issue" role="alert"></div>');
    if(s.view){
      const live=({process:'Researching the selected documents…',prepare:'Checking sources and model access…',
        build:'Checking the Reader and local search index…',restore:'Restoring the selected edition…',
        open:'Starting the private Reader…'})[s.operation]||(s.busy?'Busy in another workspace':'');
      html+=box('Scan '+s.scan+' · '+fmt(s.observed)+' observations',
        '<div role="status">'+text(live||'Private review only')+'</div>'+
        (sim&&s.owner?tools(btn('verified-web','Reviewed webpages')+btn('verified-register','Private decision register'))+
          '<div id="verifiedResearch" aria-live="polite"></div>':'')+
        (!s.owner?'<p class="note">Read-only. Launch Open Website Updates.command on this Mac to review changes.</p>':''));
      html+=s.operation?progress()+versions()+intake():versions()+intake()+progress()+review();
    }
    $('view').innerHTML=html;
    $('check').disabled=data.busy||s.busy;
    if(s.busy)refresh=setTimeout(()=>{if(tab===4)show(false)},6000);
  }
  async function show(loading=true){
    clearTimeout(refresh);
    mode=location.hash==='#content-simulation'?'simulation':'live';
    const version=++seq;
    if(loading)$('view').innerHTML=box('Content updates','<p role="status">Checking current evidence…</p>');
    try{
      const res=await fetch('/content/'+mode,{headers:header()});
      if(!res.ok)throw Error();
      const next=await res.json();
      if(tab===4&&version===seq){state=next;draw()}
    }catch(e){
      if(tab===4&&version===seq)$('view').innerHTML=box('Content updates',warning('Could not load private updates.')+btn('refresh','Refresh'));
    }
  }
  function changes(){
    const list=[];
    document.querySelectorAll('[data-choice]').forEach(el=>{
      const c=state.proposals[Number(el.dataset.choice)];
      if(el.value===c.choice)return;
      const [op,i]=el.value.split('-');
      list.push({id:c.id,action:op==='correct'?'accept':op,token:c.token,correction:op==='correct'?c.options[i]:undefined});
    });
    return list;
  }
  function count(){
    if($('selection'))$('selection').textContent=changes().length+' changes selected';
  }
  async function act(b){
    const key=b.dataset.content;
    if(key==='refresh')return show();
    if(key==='verified-web'||key==='verified-register')return inspect(key.slice(9));
    if(!canEdit()||sending)return;
    if(key.startsWith('locate-')){
      const article=document.querySelector('[data-card="'+Number(key.slice(7))+'"]');
      if(!article)return;
      article.closest('[data-delivery]').open=true;
      article.tabIndex=-1;
      article.focus({preventScroll:true});
      article.scrollIntoView({block:'start'});
      return;
    }
    if(key==='all'){
      let n=0;
      document.querySelectorAll('[data-source]:enabled').forEach(v=>v.checked=++n<=20);
      document.querySelector('.contentList')?.closest('details').setAttribute('open','');
      return;
    }
    if(key==='include'){
      b.closest('[data-delivery]').querySelectorAll('[data-choice]').forEach(el=>{
        const row=state.proposals[el.dataset.choice];
        if(row.supported&&row.action!=='correct'&&row.choice==='pending'&&el.value==='pending')el.value='accept';
      });
      return count();
    }
    let req={action:key,view:state.view},warn='';
    if(key==='prepare'||key==='propose'){
      if(key==='propose'){req.action='process';req.prepare=true}
      req.version=state.version;
      req.selected=Array.from(document.querySelectorAll('[data-source]:checked'),x=>x.dataset.source);
      if(!req.selected.length)warn='Select the originals to research.';
    }else if(key==='process'){
      req.job=state.progress.at(-1).job;
    }else if(key==='build'){
      req.changes=changes();
      if(!req.changes.length)warn='Choose at least one change before updating the preview.';
    }else if(key.startsWith('restore-')){
      req.action='restore'; req.restore=state.history[Number(key.split('-')[1])].edition;
    }
    if(warn){$('issue').textContent=warn;$('issue').scrollIntoView();return}
    sending=true;b.disabled=true;
    try{
      const r=await fetch('/content/'+mode,{method:'POST',headers:{...header(),'X-Updates':'local','Content-Type':'application/json'},body:JSON.stringify(req)});
      if(!r.ok)throw Error(r.status===403?'Open the owner launcher again.':'Refresh to see the latest state.');
      window.scrollTo(0,0);
      await show();
    }catch(e){$('issue').textContent=e.message;b.disabled=false}
    finally{sending=false}
  }
  document.getElementById('view').addEventListener('click',event=>{
    const b=event.target.closest('button[data-content]');
    if(b&&tab===4)act(b);
  });
  document.getElementById('view').addEventListener('change',event=>{if(tab===4&&event.target.hasAttribute('data-choice'))count()});
  return {show};
})();
