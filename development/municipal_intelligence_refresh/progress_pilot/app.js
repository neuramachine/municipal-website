'use strict';
const main=document.querySelector('#main'),cityChoice=document.querySelector('#city'),nav=document.querySelector('#tabs');
const modal=document.querySelector('#answer'),answerBody=document.querySelector('#answer-body');
const views={stories:'מה השתנה בעיר',records:'החלטות קשורות',questions:'שאלות לתושב',connections:'Follow the evidence'};
let data, issues, records, questions, nodes, current;
function el(tag,text,cls){
  const element=document.createElement(tag);
  if(text!==undefined && text!==null)element.textContent=text;
  if(cls)element.className=cls;
  return element;
}
function box(cls,...children){const div=el('div',null,cls);div.append(...children);return div}
function section(title,...children){const node=el('section');node.append(el('h3',title),...children);return node}
function link(text,href,cls){const a=el('a',text,cls);a.href=href;return a}
function outside(text,href){const a=link(text,href);a.target='_blank';a.rel='noopener noreferrer';return a}
function route(view,options={}){
  const params=new URLSearchParams({research:'1',municipality:options.city||current.city,view});
  for(const [k,v] of Object.entries(options))if(k!=='city'&&v)params.set(k,v);
  return '/?'+params;
}
function ordered(es){return es.slice().sort((a,b)=>a.seq-b.seq)}
function eventList(id){return ordered(Object.values(data.events).filter(e=>e.issue===id))}
function linkEvent(e,label){
  return e.record ? link(label||e.heading,route('records',{issue:e.issue,record:e.record}),'decision-link') :
    link(label||e.heading,route('records',{issue:e.issue,evidence:e.id}),'evidence-link');
}
function intro(title,detail){
  const node=el('div',null,'intro');node.append(el('h2',title));if(detail)node.append(el('p',detail,'sub'));return node;
}
function qlink(q,from){
  const first=records[q.records[0]];
  const standalone=from==='connections'?'connections':'questions';
  return link(q.title,first ? route('records',{issue:first.issue,record:first.id,question:q.id,from}) :
    route(standalone,{issue:q.issue,entity:standalone==='connections'?'q:'+q.id:null,question:q.id,from}),'question');
}
function featuredQuestions(city,group,includeOverview=true){
  const available=data.questions.filter(q=>q.city===city);
  const overview=questions[city+':roundup']||available.find(q=>q.category==='overview');
  const perTopic=group.map(i=>questions[i.id+':main']||
    available.find(q=>q.issue===i.id&&q.category==='guidance')||available.find(q=>q.issue===i.id));
  return [...new Set([...(includeOverview?[overview]:[]),...perTopic].filter(Boolean))];
}
function description(e){return [e.role,e.issuer,e.display_date,e.date_role].filter(Boolean).join(' · ')}
function sourceName(e){return e.source_title||e.issuer}
function evidenceLinks(e){
  const wrap=el('div',null,'small-links doc'),src=e.source;
  const routeLocal='/source?'+new URLSearchParams({id:src.sha});
  if(e.pages.length){
    for(const page of e.pages)wrap.append(outside('עמ׳ '+page,routeLocal+'#page='+page));
  } else wrap.append(outside('עותק שנבדק',routeLocal));
  if(src.original_url)wrap.append(outside('אצל המפרסם',src.original_url));
  if(src.viewer_url)wrap.append(outside('תיק התוכנית והמפה',src.viewer_url));
  return wrap;
}
function sourcePanel(e){
  const panel=el('details',null,'extra');
  panel.append(el('summary','מקור ומיקום במסמך'),el('p',e.origin+' · '+sourceName(e),'meta'),evidenceLinks(e));
  return panel;
}
function focusCard(e){
  const node=box('card tint',el('p',description(e),'meta'),el('h3',e.heading),el('p',e.body),sourcePanel(e));
  node.dataset.event=e.id; return node;
}
function askScope(issue){return box('card',el('h4','למי זה נוגע?'),el('p',issue.affected),el('h4','מה עדיין חסר?'),el('p',issue.gap))}
function issueCard(i){
  const e=data.events[i.latest];
  return box('card',el('p',i.place+' · '+i.status,'meta'),el('h3',i.title),el('p',e.heading),
    el('p',e.display_date+' · '+e.date_role,'meta'),box('actions',link('למעקב ולהחלטות',route('records',{issue:i.id,record:i.seed}))));
}
function roundUp(city,group){
  const label=data.cities.find(c=>c.id===city).label;
  main.append(intro('מה השתנה ב'+label+'?',group.length+' נושאים שנבדקו. בכל נושא מוצגים השלב האחרון שיש לו אסמכתה והמידע שחסר לתושבים.'));
  const places=[...new Set(group.map(i=>i.place))],param=new URLSearchParams(location.search).get('place');
  const place=places.includes(param)?param:'',visible=place?group.filter(i=>i.place===place):group;
  if(places.length>1){
    const labelEl=el('label','מיקוד במקום ');labelEl.htmlFor='area';
    const picker=el('select');picker.id='area';picker.add(new Option('כל המקומות',''));
    for(const name of places)picker.add(new Option(name,name));picker.value=place;
    picker.addEventListener('change',()=>go(route('stories',{place:picker.value})));
    main.append(box('area-picker',labelEl,picker));
  }
  main.append(box('cards',...visible.map(issueCard)));
  const suggestions=featuredQuestions(city,visible,!place).map(q=>qlink(q,'stories'));
  main.append(section('שאלות לדוגמה',box('questions',...suggestions)));
  main.append(el('p','הסקירה מציגה נושאים שנבדקו מתוך פעילות הרשות. מועד המסמך והמועד הרלוונטי לפעולה מופיעים ליד כל שלב.','scope'));
  const metrics=data.evaluation[city];
  if(metrics&&!place){
    const more=el('details',null,'extra');more.append(el('summary','בדיקת שלושת הנושאים במחקר המקורי'));
    more.append(el('p','קישורים לשלב נוסף באותו נושא או לתלות מתועדת: במחקר הקודם היה אפשר להגיע ל־'+(metrics.reachable_before||0)+' מתוך '+metrics.reference+' הקשרים שנבדקו, וכאן ל־'+metrics.reachable_after+' מתוך '+metrics.reference+'.'));
    more.append(el('p','השלב האחרון והמועד שלו הופיעו בתצוגת ההחלטה ב־'+(metrics.before_latest||0)+' מתוך 3 נושאים במחקר הקודם וב־'+metrics.after_latest+' מתוך 3 כאן. זוהי בדיקת תוכן מול המקורות.','meta'));main.append(more);
  }
}
function issueChooser(group,focus,view){
  const d=el('details',null,'extra');d.append(el('summary','נושאים נוספים ברשות'));
  const holder=el('div',null,'record-nav');for(const i of group){const a=link(i.title,route(view,{issue:i.id,...(view==='records'?{record:i.seed}:{})}));if(i.id===focus)a.setAttribute('aria-current','page');holder.append(a)}
  d.append(holder);return d;
}
function timeline(i){
  const list=el('ol',null,'timeline');
  const stages=i.history_stages ? i.history_stages.map(id=>data.events[id]) : eventList(i.id);
  const sorted=stages.sort((a,b)=>!a.observed&&!b.observed?a.seq-b.seq:!a.observed?1:!b.observed?-1:a.observed.localeCompare(b.observed)||a.seq-b.seq);
  for(const e of sorted){
    const row=el('li');row.append(el('p',e.display_date+' · '+e.date_role+' · '+e.role,'meta'),linkEvent(e),el('p',e.body),sourcePanel(e));list.append(row);
  }
  return list;
}
function webPanel(i){
  const group=(data.web||[]).filter(w=>w.issue===i.id);
  const search=data.search[i.id],wrap=el('div',null,'flow');
  if(search){const day=search.checked_utc.slice(0,10).split('-').reverse().join('.');
    wrap.append(el('p','ב־'+day+' נערך חיפוש ב־'+search.provider+'. '+(group.length?'להלן המקורות שנבדקו והקשרם להחלטה.':'בסבב הזה לא צורפה אסמכתה חיצונית נוספת להיסטוריה של הנושא.'),'meta'));
  }
  for(const w of group){
    const node=box('card',el('p',w.role_he+' · '+w.publisher_he,'meta'),el('h4',w.title_he),el('p',w.text_he));
    node.append(el('p','בדיקת המקור '+w.checked_he+' · '+w.discovery_he,'meta'));
    const actions=box('small-links',outside('המקור המקורי',w.url));
    if(w.sha)actions.append(outside('העותק שנבדק','/source?'+new URLSearchParams({id:w.sha})+(w.page?'#page='+w.page:'')));
    if(w.location){
      const loc=w.location;
      const map=new URL('https://www.govmap.gov.il/');
      map.search=new URLSearchParams({c:Math.round(loc.itm_x)+','+Math.round(loc.itm_y),z:'10'});
      actions.append(outside('למיקום ב־GovMap',map));
    }
    node.append(actions);wrap.append(node);
  }
  return section('בדיקת מקורות ברשת',wrap);
}
function recordsView(i,e,group){
  main.append(intro(i.title,i.place+' · '+i.status),issueChooser(group,i.id,'records'));
  main.append(section('הפריט שנבחר',focusCard(e)));
  const latest=data.events[i.latest];
  const resident=box('card',el('h4','השלב האחרון שאפשר לבסס'),el('p',latest.display_date+' · '+latest.date_role,'meta'),el('h3',latest.heading),el('p',latest.body),evidenceLinks(latest));
  main.append(section('מה ידוע לתושב?',box('split',resident,askScope(i))));
  const ranked=data.links.filter(c=>c.src===e.id).sort((a,b)=>a.rank-b.rank);
  const deck=el('div',null,'flow');deck.id='ranked';
  for(const row of ranked){
    const dst=data.events[row.dst], target=box('card',el('p',row.label+' · '+dst.role+' · '+dst.display_date,'meta'),
      el('h3',dst.heading),el('p',dst.body),el('p',row.reason,'from'),box('actions',linkEvent(dst,dst.record?'לפריט בפרוטוקול':'לראיה ולמקור')));
    target.dataset.target=dst.id;target.dataset.rank=row.rank;deck.append(target);
  }
  if(!ranked.length)deck.append(el('p','טרם נמצא שלב נוסף שאפשר לקשור במישרין לפריט זה. '+i.gap));
  main.append(section('החלטות קשורות וראיות המשך',deck));
  const relevant=data.questions.filter(q=>q.issue===i.id);
  main.append(section('שאלות מנחות',box('questions',...relevant.map(q=>qlink(q,'records')))));
  main.append(section('ציר הזמן והמקורות',timeline(i)));
  const web=webPanel(i);if(web)main.append(web);
  const live=new URL('/progress-timeline/',location.protocol+'//'+location.hostname+':8769');live.search=new URLSearchParams({research:'1',municipality:i.city,view:'records',record:i.seed});
  main.append(section('מיקום וקשרים',box('actions',outside('למפה של החלטת המקור',live),link('לגרף הראיות',route('connections',{issue:i.id,entity:e.id})))));
}
function questionsView(city,group){
  main.append(intro('שאלות לתושב','בחירה בשאלה פותחת את התשובה ואת פריט ההחלטה שעליו היא נשענת.'));
  const featured=featuredQuestions(city,group);
  main.append(box('questions',...featured.map(q=>qlink(q,'questions'))));
  for(const i of group)main.append(section(i.title,box('questions',...data.questions.filter(q=>q.issue===i.id && !featured.includes(q)).map(q=>qlink(q,'questions')))));
}
function graph(i,entity,group){
  const key=nodes[entity]?.city===i.city?entity:'issue:'+i.id,n=nodes[key];
  main.append(intro('Follow the evidence',i.title),issueChooser(group,i.id,'connections'));
  const container=box('card tint',el('p','הפריט בגרף','meta'),el('h3',n.label));
  if(data.events[key])container.append(el('p',data.events[key].body),linkEvent(data.events[key],'לפריט ולמקור'));
  if(key.startsWith('doc:')){
    const sha=key.slice(4);
    const e=Object.values(data.events).find(x=>x.issue===i.id && x.source.sha===sha);
    if(e)container.append(evidenceLinks(e));
    else {
      const w=data.web.find(x=>x.issue===i.id && x.sha===sha);
      if(w)container.append(el('p',w.text_he),outside('המקור שנבדק',w.url));
      else if(data.sources?.[sha])container.append(evidenceLinks({source:data.sources[sha],pages:[]}));
    }
  }
  if(key.startsWith('q:')&&questions[key.slice(2)])container.append(qlink(questions[key.slice(2)],'connections'));
  main.append(container);
  const list=el('div',null,'flow');list.id='neighbors';
  const seen=new Set();
  const related=data.edges.filter(z=>(z.a===key||z.b===key)&&nodes[z.a].city===i.city);
  const nearIssue=z=>z.role==='תלות בין נושאים'?0:z.a.startsWith('q:')?3:z.b.startsWith('place:')?2:1;
  const priorities=new Map(data.links.filter(l=>l.src===key).map(l=>[l.dst,l.rank]));
  function order(row){const other=row.a===key?row.b:row.a;return priorities.get(other)||10+nearIssue(row)}
  related.sort((a,b)=>order(a)-order(b));
  for(const row of related){
    const other=row.a===key?row.b:row.a;
    if(seen.has(other+'|'+row.role))continue;seen.add(other+'|'+row.role);
    const target=nodes[other],iid=other.startsWith('issue:')?other.slice(6):data.events[other]?.issue||row.issue;
    const arrow=el('span',null,'line');arrow.setAttribute('aria-hidden','true');
    list.append(box('card',el('p',row.role,'kind'),box('edge',el('span',n.label,'node'),arrow,link(target.label,route('connections',{issue:iid,entity:other}),'node')),
      el('p',row.explanation)));
  }
  main.append(section('הקשרים והסיבה לכל קשר',list),section('חזרה למעקב',link(i.title,route('records',{issue:i.id,record:i.seed}))));
}
function openQuestion(q){
  answerBody.replaceChildren();
  const title=el('h2',q.title);title.id='dialog-title';
  answerBody.append(title);
  for(const part of q.parts){
    const card=el('div',null,'answer-part');
    card.append(el('h4',part.basis),el('p',part.text,'paragraphs'));
    if(part.service_link)card.append(outside(part.service_link.label,part.service_link.url));
    if(part.table){
      const details=el('details'),table=el('table');
      details.append(el('summary',part.table.caption));
      const header=table.createTHead().insertRow();
      for(const name of part.table.columns){const th=el('th',name);th.scope='col';header.append(th)}
      const body=table.createTBody();
      for(const values of part.table.rows){const row=body.insertRow();for(const value of values)row.insertCell().textContent=value}
      details.append(table);card.append(details);
    }
    for(const s of part.sources||[]){
      const line=el('p',null,'small-links');
      line.append(outside(s.publisher+' · '+s.title,s.url));
      if(part.kind!=='record_request'){
        const page=s.pages[0];line.append(outside(s.copy_label+(page?' · עמ׳ '+s.pages.join(', '):''),
          '/source?'+new URLSearchParams({id:s.sha})+(page?'#page='+page:'')));
      }
      card.append(line);
    }
    for(const id of part.sources?.length?[]:part.refs){
      if(id.startsWith('web:')){
        const w=data.web.find(w=>w.sha===id.slice(4)&&w.issue===q.issue);
        if(w)card.append(outside(w.publisher_he+' · '+w.title_he,w.url));
        continue;
      }
      const e=data.events[id];
      if(!e)continue;
      const page=e.pages.length?' · עמ׳ '+e.pages.join(', '):'';
      card.append(el('p',e.issuer+' · '+e.source_title+' · '+e.display_date+page+' · '+e.origin,'meta'));
    }
    answerBody.append(card);
  }
  
  
  const holder=el('div',null,'record-nav');
  for(const rid of q.records){const r=records[rid],e=data.events[r.milestone];holder.append(linkEvent(e,e.heading))}
  if(holder.childElementCount)answerBody.append(section('לפריטי ההחלטה',holder));
  if(!modal.open)modal.showModal();
}
function render(){
  const p=new URLSearchParams(location.search);
  let city=p.get('municipality')||'municipality-harish';
  if(!data.cities.some(c=>c.id===city))city='municipality-harish';
  const group=data.issues.filter(i=>i.city===city);
  const view=Object.hasOwn(views,p.get('view'))?p.get('view'):(p.has('entity')?'connections':'stories');
  const r=records[p.get('record')],ev=data.events[p.get('evidence')],entity=p.get('entity'),wanted=p.get('issue');
  const i=(r&&issues[r.issue].city===city?issues[r.issue]:null)||(ev&&issues[ev.issue].city===city?issues[ev.issue]:null)||
    (issues[wanted]?.city===city?issues[wanted]:null)||(data.events[entity]&&issues[data.events[entity].issue].city===city?issues[data.events[entity].issue]:null)||group[0];
  const selected=r?.issue===i.id?data.events[r.milestone]:ev?.issue===i.id?ev:data.events[records[i.seed].milestone];
  current={city,view,issue:i.id};cityChoice.value=city;nav.replaceChildren();main.replaceChildren();
  for(const [k,title] of Object.entries(views)){const a=link(title,route(k,k==='records'?{issue:i.id,record:i.seed}:k==='connections'?{issue:i.id}:{}));
    if(k===view){a.classList.add('active');a.setAttribute('aria-current','page')}nav.append(a);}
  if(view==='stories')roundUp(city,group);else if(view==='questions')questionsView(city,group);else if(view==='connections')graph(i,entity,group);else recordsView(i,selected,group);
  const q=questions[p.get('question')];
  if(q?.city===city)openQuestion(q);else if(modal.open)modal.close();
  document.title=(view==='records'?i.title:views[view])+' · '+data.cities.find(c=>c.id===city).label+' · מחקר הקשרי';
}
function go(href){history.pushState(null,'',href);render();if(!modal.open){window.scrollTo(0,0);main.focus({preventScroll:true})}}
function closeQuestion(){
  const p=new URLSearchParams(location.search),from=p.get('from');
  if(from==='questions'||from==='stories'){go(route(from));return}
  p.delete('question');p.delete('from');go('/?'+p);
}
document.addEventListener('click',e=>{
  const a=e.target.closest('a');
  if(!a||a.target==='_blank'||e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
  const u=new URL(a.href);
  if(u.origin===location.origin&&u.pathname==='/'){e.preventDefault();go(u.pathname+u.search)}
});
cityChoice.addEventListener('change',()=>go(route(current.view,{city:cityChoice.value})));
document.querySelector('#close-dialog').addEventListener('click',closeQuestion);
modal.addEventListener('cancel',e=>{e.preventDefault();closeQuestion()});
window.addEventListener('popstate',render);
fetch('/api/pilot').then(r=>{if(!r.ok)throw new Error();return r.json()}).then(d=>{
  data=d;const index=arr=>Object.fromEntries(arr.map(v=>[v.id,v]));issues=index(d.issues);records=index(d.records);questions=index(d.questions);nodes=index(d.nodes);
  for(const c of d.cities)cityChoice.add(new Option(c.label,c.id));render();
}).catch(()=>{main.textContent='לא ניתן לטעון את מסד המחקר. יש לרענן את העמוד.'});
