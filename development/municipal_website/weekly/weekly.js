'use strict';
const $=id=>document.getElementById(id);
const put=(id,text)=>$(id).textContent=text;
const node=(tag,value='')=>Object.assign(document.createElement(tag),{textContent:value});
const fmt=n=>n.toLocaleString('en-US');
function metric(label,value){
  const box=node('div',label);box.className='metric';box.append(node('strong',value));return box;
}
function item(text,detail){
  const row=node('div');row.className='item';
  const title=node('b',text);title.dir='auto';row.append(title,node('span',detail));return row;
}
let current,loading=false;
function render(s){
  const armed=!!s.timer.at,done=!!s.diff.before;
  if(!current || current.timer.at!==s.timer.at){
    $('at').value=armed?s.timer.at.slice(0,16):s.next;
    $('limit').value=s.timer.limit||10;
  }
  current=s;
  put('week',s.week+'  /  Release preparation');
  put('timer',armed?'Scheduled':'Off');$('timer').className=armed?'':'off';
  put('when',armed?'One run on '+s.timer.at.slice(0,16).replace('T',' at ')+' · '+s.timer.limit+' pages':'No release scheduled');
  put('arm',armed?'Update schedule':'Schedule once');$('arm').disabled=s.busy;$('cancel').disabled=!armed;
  put('release',s.release?'Public release · '+s.release:'No collection started this week.');
  put('message',s.message);$('message').className=s.message.startsWith('Stopped.')?'warning':'';
  $('counts').replaceChildren(metric('Pages checked',s.checked),metric('Awaiting review',s.pending.length));
  put('prepare',s.collected?'Collected this week':s.started?'Resume collection':'Collect now');
  $('prepare').disabled=s.busy||s.collected;$('compare').disabled=s.busy||!s.collected;
  $('visits').hidden=!s.collected;
  $('log').replaceChildren(...s.visits.map(r=>item(decodeURI(r.url),r.status)));
  $('changes').hidden=!s.collected;$('reader').hidden=!done;
  $('pending').hidden=!s.pending.length;
  put('instructions','These pages stay out until independently reviewed. Save the review receipts at '+s.review_path+' and compare again.');
  $('queue').replaceChildren(...s.pending.map(url=>item(decodeURI(url),'Pending')));
  put('kind',s.preview?'Local build':'Preview');
  put('about',done?'Current public copy → proposed release. '+s.diff.review.join(' '):'Compare approved pages to see the proposed changes.');
  if(!done)return;
  const {before,after,web}=s.diff;
  $('metrics').replaceChildren(...[['Sources','document_register'],['Indexed documents','indexed_documents'],['Passages','passages'],['Official web additions','active_web']].map(([label,key])=>metric(label,fmt(before[key])+' → '+fmt(after[key]))));
  put('pageCount',web.length+' page changes');
  $('pages').replaceChildren(...web.map(r=>item(r.title,r.action+' · '+r.old_passages+' → '+r.new_passages)));
  $('old').hidden=!s.ready.baseline;$('new').hidden=!s.ready.candidate;
  $('test').disabled=s.busy;$('stop').disabled=s.busy;
  const rows=s.tests.questions||[];
  put('test',rows.length?'Check preview status':'Test both Readers');
  put('testStatus',rows.length?rows.length+' questions · '+s.tests.changed+' changed · '+s.tests.lost+' direct answers lost. '+s.tests.status+'.':'Runs browser checks on local copies. The public website never receives test questions.');
  const open=new Set([...$('answers').querySelectorAll('details[open]')].map(e=>e.id));
  $('answers').replaceChildren(...rows.map(r=>{
    const parent=node('details'),title=node('summary',(r.changed?'Changed':'Same')+'   ·   '+r.question);
    parent.id='case-'+r.id;parent.open=open.has(parent.id);parent.append(title);
    const pair=node('div');pair.className='pair';
    for(const [label,k] of [['Current public copy','before'],['Proposed release','after']]){
      const panel=node('div'),result=r[k];panel.append(node('b',label));
      for(const text of [...result.answers,...result.navigation]){
        const p=node('p',text);p.dir='auto';panel.append(p);
      }
      panel.append(node('small',result.status.replaceAll('_',' ')+' · '+result.sources.length+' citations'));
      pair.append(panel);
    }
    if(r.attention){
      const flag=node('p',r.attention);flag.className='warning';
      title.textContent='Needs review · '+r.question;parent.append(flag);
    }
    parent.append(pair);return parent;
  }));
}
async function refresh(){
  if(loading)return;
  loading=true;
  try{
    const response=await fetch('/state');const state=await response.json();
    if(JSON.stringify(current)!==JSON.stringify(state))render(state);
  }catch{put('problem','Local helper unavailable. Reopen Weekly Release on this Mac.');$('problem').hidden=false;}
  finally{loading=false;}
}
async function send(action){
  $('problem').hidden=true;
  try{
    const result=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json','X-Desk-Token':current.token},
      body:JSON.stringify({action,limit:Number($('limit').value),at:$('at').value})});
    if(!result.ok)throw new Error((await result.json()).error||'Request failed');
    await refresh();
  }catch(e){put('problem',e.message);$('problem').hidden=false;}
}
$('schedule').onsubmit=e=>{e.preventDefault();send('schedule');};
for(const action of ['prepare','cancel','compare','stop','test'])$(action).onclick=()=>send(action);
refresh();setInterval(refresh,5000);
