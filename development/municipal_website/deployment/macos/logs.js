(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const node = (tag,text,cls) => {
    const el = document.createElement(tag);
    if (text!=null) el.textContent=text;
    if (cls) el.className=cls;
    return el;
  };
  const date = new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Jerusalem',day:'numeric',month:'short'});
  const time = new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Jerusalem',timeStyle:'medium'});
  const titles = {events:'All events',incidents:'Incidents',services:'Services',agents:'AI agents'};
  const hints = {
    events:'Select an event to see the request, timings and related steps.',
    incidents:'Repeated issues are grouped by service, route and response. Open a group for the latest example.',
    services:'Select a service to see matching events. Durations are averages for the selected period.',
    agents:'Recent local receipts. Paired evaluations are excluded. Eligible input and output can be inspected after review.'
  };
  const services = ['Account','Admin','Archive','Browser','Census','Enrichment','Gateway','Google','GovMap','Land','Map','Ollama','OpenAI','Planning','Reader','Search','Service'];
  let view='events',offset=0,paused=false,version=0,waiting=false,debounce,selected;
  let site='local',siteDays='1';
  const source = () => view==='agents'?'agents':$('source').value;
  const fmt = value => String(value).replaceAll('_',' ').replace(/([a-z])([A-Z])/g,'$1 $2')
    .replaceAll('Gov Map','GovMap').replaceAll('Open AI','OpenAI');
  const duration = n => n==null?'—':n<1000?n+' ms':(n/1000).toFixed(2)+' s';
  async function post(action,data) {
    const headers = {'Content-Type':'application/json'};
    if(action==='inspect') headers['X-Log-Inspection']=document.querySelector('meta[name="inspection"]').content;
    const res=await fetch(action,{method:'POST',headers,body:JSON.stringify(data),cache:'no-store'});
    if(!res.ok) throw Error(res.status===401?'Session expired. Sign in again from Reader.':
        res.status===403?'Access denied. Check your local admin session and review status.':
        source()==='public'?'Public logs unavailable. The installed service must support logs.':'Logs unavailable. Check the local service.');
    return res.json();
  }
  function entry(row) {
    const item=node('button',null,'row');
    if(view==='services'){
      item.append(node('span',row.service,'summary'),node('span',row.n+' events'),node('span',row.errors+' errors','error'),
        node('span',row.warnings+' warnings','summary warning'),node('span',duration(row.ms),'metric'),node('span','›','arrow'));
      item.onclick=()=>{switchView('events',row.service);};
      return item;
    }
    const stamp=row.at*1000;
    const at=node('span',time.format(stamp));
    at.append(node('small',date.format(stamp)));
    const summary=node('span',fmt(row.event),'summary');
    summary.append(node('small',row.route||'—'));
    const metric=node('span',row.n?row.n+'×':row.state||duration(row.ms),'metric');
    if(row.status)metric.append(node('small','HTTP '+row.status));
    item.append(at,node('span',row.level,'badge '+row.level),node('span',row.service,'svc'),summary,metric,node('span','›','arrow'));
    item.onclick=()=>open(row);
    return item;
  }
  function paint(data) {
    const box=$('rows');
    const items=data.rows;
    const labels=node('div',null,'row labels');
    const headings=view==='services'?['Service','Volume','Errors','Warnings','Average']:
        ['Time','Level','Service',view==='agents'?'Stage / scope':'Event / route',
        view==='agents'?'Status':view==='incidents'?'Count':'Duration'];
    headings.forEach((t,i)=>labels.append(node('span',t,i===4?'metric':'')));
    box.replaceChildren(labels,...items.map(entry));
    if(!items.length) box.append(node('p',data.error?'No events available from this source.':'No matching events in this period.','empty'));
    $('page').textContent=items.length?(offset+1)+'–'+(offset+items.length)+' shown':'0 shown';
    $('back').disabled=!offset;
    $('next').disabled=!data.more;
    $('errors').textContent=(data.counts.error||0)+' errors';
    $('warnings').textContent=(data.counts.warning||0)+' warnings';
    $('infos').textContent=(data.counts.info||0)+' info';
    const notices=[data.error,data.dropped?data.dropped+' log entries dropped since startup.':''].filter(Boolean);
    $('alert').textContent=notices.join(' · ');
    $('alert').hidden=!notices.length;
  }
  function clear() {
    $('rows').replaceChildren();
    for(const id of ['page','errors','warnings','infos','updated'])$(id).textContent='';
    $('back').disabled=$('next').disabled=true;
  }
  async function load(reset=false) {
    clearTimeout(debounce);
    if(reset){offset=0;clear();}
    const revision=++version;
    waiting=true;
    $('updated').textContent='Updating…';
    const data={source:source(),days:Number($('days').value),level:$('level').value,service:$('service').value,
      search:$('search').value,offset,view:view==='agents'?'events':view};
    try {
      const result=await post('query',data);
      if(revision!==version||data.source!==source())return;
      if(result.source!==data.source) throw Error('Unexpected log source');
      paint(result);
      $('updated').textContent=(paused?'Paused · ':'Updated ')+time.format(new Date());
      $('updated').dataset.live=String(!paused&&!result.error);
    } catch(e) {
      if(revision!==version)return;
      clear();
      $('alert').hidden=false;
      $('alert').textContent=e.message;
      $('updated').textContent='Disconnected';
      $('updated').dataset.live='false';
    } finally {
      if(revision===version)waiting=false;
    }
  }
  function switchView(next,service='') {
    if(view!=='agents'){site=$('source').value;siteDays=$('days').value;}
    const agents=next==='agents';
    view=next;
    $('source').replaceChildren(...(agents?[new Option('Local desks','agents')]:
        [new Option('Local preview','local'),new Option('Public site','public')]));
    $('source').disabled=agents;
    if(!agents)$('source').value=site;
    $('days').value=agents?'7':siteDays;
    $('service').replaceChildren(new Option('All services',''),...(agents?['Codex','OpenAI']:services).map(s=>new Option(s,s)));
    $('service').value=service;
    $('search').value='';$('level').value='';
    $('search').placeholder=agents?'City, document, run or request ID':'Event, route or trace ID';
    $('title').textContent=titles[view];
    $('hint').textContent=hints[view];
    for(const b of document.querySelectorAll('[data-view]'))b.setAttribute('aria-pressed',String(b.dataset.view===view));
    load(true);
  }
  const measurement = {input:'Input tokens',output:'Output tokens',totalTokens:'Total tokens',
    costUSD:'Cost (USD)',reservedUSD:'Reserved (USD)',request:'Request ID',clientRequest:'Client request ID',
    http:'Provider HTTP',thread:'Thread ID',turn:'Turn ID',inputHash:'Input hash'};
  function fields(values) {
    const list=node('dl');
    for(const [key,value] of Object.entries(values)){
      if(value==null||value==='')continue;
      list.append(node('dt',measurement[key]||fmt(key)),node('dd',String(value)));
    }
    return list;
  }
  function open(row) {
    selected=row;
    $('origin').textContent=$('source').selectedOptions[0].textContent+' / '+row.service;
    $('caption').textContent=fmt(row.event);
    $('notice').textContent=view==='agents'?(row.inspectable?'Opening this redacted preview is audited. New input excerpts expire after seven days.':'Content withheld or unavailable for this record.'):'';
    $('inspect').hidden=!row.inspectable;
    $('inspect').disabled=false;
    $('copy').textContent='Copy diagnostics';
    const stamp=row.at*1000;
    const box=$('facts');
    box.replaceChildren(fields({time:date.format(stamp)+' · '+time.format(stamp),level:row.level,status:row.state,
      scope:row.route,trace:row.trace,edition:row.edition,duration:row.ms==null?null:duration(row.ms),
      HTTP:row.status||null,occurrences:row.n}));
    if(Array.isArray(row.detail)){
      row.detail.forEach((step,i)=>{
        const {phase,ms,...meta}=step;
        box.append(node('h3',(i+1)+'. '+fmt(phase)+' · '+duration(ms)),fields(meta));
      });
    }else box.append(fields(row.detail));
    if(row.service==='GovMap'){
      const related=node('button','View related events');
      related.onclick=()=>{
        $('detail').close();
        view='events';
        $('title').textContent=titles.events;
        $('hint').textContent=hints.events;
        for(const b of document.querySelectorAll('[data-view]'))b.setAttribute('aria-pressed',String(b.dataset.view===view));
        $('search').value=row.trace;$('level').value='';load(true);
      };
      box.append(related);
    }
    $('detail').showModal();
    $('detail').scrollTop=0;
  }
  $('close').onclick=()=>$('detail').close();
  $('detail').onclose=()=>{selected=null;$('content').replaceChildren();$('facts').replaceChildren();};
  $('copy').onclick=async()=>{
    try{await navigator.clipboard.writeText(JSON.stringify(selected,null,2));$('copy').textContent='Copied';}
    catch{$('notice').textContent='Clipboard unavailable. Select the diagnostic fields to copy.';}
  };
  $('inspect').onclick=async()=>{
    const row=selected;
    $('inspect').disabled=true;
    try{
      const data=await post('inspect',{trace:row.trace});
      if(selected!==row)return;
      const content=$('content');
      $('notice').textContent='Private excerpts. Automatic redaction can miss sensitive details.';
      for(const key of ['input','output']){
        const pre=node('pre',data[key]);pre.dir='auto';
        content.append(node('h3',key==='input'?'Input':'Output'),pre);
      }
      content.scrollIntoView({block:'nearest'});
    }catch(e){if(selected===row){$('notice').textContent=e.message;$('inspect').disabled=false;}}
  };
  for(const b of document.querySelectorAll('[data-view]'))b.onclick=()=>switchView(b.dataset.view);
  $('filters').onsubmit=e=>{e.preventDefault();load(true);};
  for(const id of ['source','days','level','service'])$(id).onchange=()=>load(true);
  $('search').oninput=()=>{clearTimeout(debounce);debounce=setTimeout(()=>load(true),300);};
  $('back').onclick=()=>{offset=Math.max(0,offset-50);load();};
  $('next').onclick=()=>{offset+=50;load();};
  $('refresh').onclick=()=>load();
  $('pause').onclick=()=>{
    paused=!paused;
    $('pause').setAttribute('aria-pressed',String(paused));
    $('pause').textContent=paused?'Resume updates':'Pause updates';
    if(!paused)load();
    else{$('updated').dataset.live='false';$('updated').textContent='Paused';}
  };
  // Invalidate in-flight previews and clear the old account's data, even while paused.
  function clearSession() {
    ++version;
    waiting=false;
    selected=null;
    $('content').replaceChildren();
    $('detail').close();
    clear();
  }
  const channel=window.BroadcastChannel && new BroadcastChannel('municipal-account');
  if(channel)channel.onmessage=e=>{
    if(!['login','register','logout'].includes(e.data))return;
    clearSession();
    if(e.data==='logout'){
      $('alert').textContent='Session expired. Sign in again from Reader.';
      $('alert').hidden=false;
    }else location.reload();
  };
  addEventListener('pagehide',clearSession);
  addEventListener('pageshow',e=>{if(e.persisted)location.reload();});
  setInterval(()=>{if(!paused&&!waiting&&!document.hidden&&!$('detail').open&&!offset)load();},15000);
  switchView('events');
})();
