'use strict';
const $ = id => document.getElementById(id);
const state = {data:null, city:'', story:null, branch:'', focus:null, place:null, topic:'', shown:[], request:0};
const el = (tag, text, cls) => { const e=document.createElement(tag); if(text!=null)e.textContent=text; if(cls)e.className=cls; return e; };
const button = (text, fn, cls) => { const e=el('button',text,cls);e.type='button';e.addEventListener('click',fn);return e; };
const link = (text, url) => {const e=el('a',text);e.href=url;e.target='_blank';e.rel='noopener';return e;};
const date = v => v ? v.split('-').reverse().join('.') : 'המועד לא נקבע במקור';
const record = id => state.data.records.find(r=>r.id===id);
async function api(path, params={}) {
  const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),15000);
  try {const r=await fetch(path+'?'+new URLSearchParams(params),{signal:controller.signal});
    if(!r.ok)throw Error('הבקשה לא הושלמה');return await r.json();
  } finally {clearTimeout(timer);}
}
function error(message) {
  $('error').replaceChildren(el('span',message+' '),button('ניסיון נוסף',()=>location.reload()));$('error').hidden=false;
}
function reading() {
  document.body.classList.remove('hide-reading');$('toggle-reading').setAttribute('aria-expanded','true');
}
function updateURL() {
  const q=new URLSearchParams({city:state.city});
  if(state.story)q.set('case',state.story.id);
  if(state.focus)q.set('item',state.focus);
  if(state.place)q.set('place',state.place);
  history.replaceState(null,'','/ask?'+q);
}
function pickCity(id, caseId, keepQuery=false) {
  ++state.request;
  state.city=id;state.story=null;state.focus=null;state.place=null;state.topic='';state.branch='';$('city').value=id;
  $('map-city').textContent=state.data.municipalities.find(m=>m.id===id)?.name_he||'';
  $('baseline').href=state.data.baseline_url+'?'+new URLSearchParams({municipality:id});
  if(!keepQuery)$('query').value='';
  $('search-results').hidden=true;
  const cases=state.data.cases.filter(c=>c.municipality_id===id);
  const total=state.data.municipalities.find(m=>m.id===id)?.records||0;
  $('coverage').replaceChildren(el('p',`${total.toLocaleString('he-IL')} רשומות לחיפוש · ${cases.length} שאלות שנחקרו`,'countline'));
  $('case-picker').replaceChildren(...cases.map(c=>{
    const q=c.question_research?.question;
    const b=button(q?.question_he||c.title_he,()=>pickCase(c.id),'case-button');b.dataset.case=c.id;
    b.append(el('small',q?'שאלה מוצעת מתוך המקורות':c.connection_label_he));return b;
  }));
  if(cases.length)pickCase((cases.find(c=>c.id===caseId)||cases[0]).id);
  else {
    $('story-title').textContent='עיון במאגר המקומי';$('story-summary').textContent='לרשות זו קיימים קטעים לחיפוש, אך עדיין אין תיק מחקר שנבדק במסגרת האוסף הזה.';
    $('timeline').replaceChildren();$('branch-filters').replaceChildren();$('research-delta').textContent='קטעי הארכיון אינם קשרים מאומתים ואינם נכנסים לציר זמן אוטומטי.';
    $('timeline-note').textContent='';state.shown=[];renderAccount();updateArrows();updateURL();
  }
  renderTopics();renderPlaces();
}
function pickCase(id) {
  const c=state.data.cases.find(c=>c.id===id);if(!c)return;
  ++state.request;state.story=c;state.branch=c.branches?.[0]?.id||'';state.focus=null;state.place=null;
  $('search-results').hidden=true;reading();
  document.querySelectorAll('.case-button').forEach(b=>b.classList.toggle('active',b.dataset.case===id));
  $('story-title').textContent=c.question_research?.question?.question_he||c.title_he;$('story-summary').textContent=c.summary_he;
  $('research-delta').textContent=c.delta_he;
  $('baseline').href=state.data.baseline_url+'?'+new URLSearchParams({municipality:state.city,record:c.seed_ids[0]});
  renderBranches();renderTimeline();renderAccount();updateURL();
}
function renderBranches() {
  const c=state.story;$('branch-filters').replaceChildren(...(c?.branches||[]).map(b=>{
    const n=button(b.label_he,()=>{++state.request;state.branch=b.id;state.focus=null;renderBranches();renderTimeline();renderAccount();updateURL();},'');
    n.classList.toggle('active',b.id===state.branch);n.setAttribute('aria-pressed',String(b.id===state.branch));return n;
  }));
}
function renderTimeline() {
  const c=state.story;if(!c)return;
  const b=c.branches?.find(b=>b.id===state.branch);
  state.shown=(b?.member_ids||c.member_ids).map(record).filter(Boolean).sort((a,b)=>(a.date||'').localeCompare(b.date||'')||c.member_ids.indexOf(a.id)-c.member_ids.indexOf(b.id));
  $('timeline-note').textContent=b?.note_he||c.connection_label_he;
  $('timeline').replaceChildren(...state.shown.map((r,i)=>{
    const n=button('',()=>focusItem(r.id),'timeline-card');n.dataset.id=r.id;
    n.classList.toggle('new',r.origin==='research');n.classList.toggle('selected',state.focus===r.id);
    n.setAttribute('aria-pressed',String(state.focus===r.id));
    const time=el('time',date(r.date));if(r.date)time.dateTime=r.date;
    n.append(time,el('strong',r.title_he),el('span',r.origin==='research'?'נוסף במחקר':r.origin==='baseline_prior'?'עבר מדווח במקור מאוחר':'מהאוסף הקיים','badge '+(r.origin==='research'?'added':'')));
    const edge=(c.links||[]).find(l=>l.to_id===r.id&&state.shown.some(x=>x.id===l.from_id));
    n.append(el('span',edge?edge.label_he:(b?.label_he||c.connection_label_he)));return n;
  }));updateArrows();
}
function updateArrows() {
  const i=state.shown.findIndex(r=>r.id===state.focus);
  $('earlier').disabled=state.shown.length===0||i===0;
  $('later').disabled=state.shown.length===0||i===state.shown.length-1;
  $('position').textContent=i<0?String(state.shown.length):`${i+1} / ${state.shown.length}`;
}
function move(direction) {
  const i=state.shown.findIndex(r=>r.id===state.focus);
  const next=i<0?(direction>0?0:state.shown.length-1):i+direction;
  if(state.shown[next])focusItem(state.shown[next].id);
}
function sourceButton(refs,title='הקטעים התומכים במקור') {
  return button('מקור · הצגת הקטעים המסומנים',()=>openSource(refs,title),'source-btn');
}
function renderAccount() {
  state.place=null;$('place-detail').hidden=true;$('focused').hidden=true;$('account').hidden=false;$('account').replaceChildren();
  const c=state.story;if(!c){$('account').append(el('h2','חיפוש במסמכי הרשות'),el('p','אפשר לחפש נושאים, שמות, מקומות ומילים מתוך המסמכים. התוצאות מהמאגר הישן מסומנות כטרם נבדקו.'));return;}
  const qr=c.question_research;
  if(qr?.question){
    const q=qr.question, plan=el('section',null,'question-plan');
    plan.append(el('span','שאלה מוצעת מתוך המקורות · לא סקר תושבים','badge'),el('h2',q.question_he));
    const needs=el('details');needs.append(el('summary','מה השאלה דורשת לברר?'),el('p',q.rationale_he));
    const list=el('ul');for(const n of q.evidence_needs){
      const row=el('li',`${n.fact_he} — ${n.status_he||'נדרשת בדיקת מקור'}`);
      if(n.source_type_he)row.append(el('p',`המקור הדרוש: ${n.source_type_he}`,'muted'));
      if(n.source_refs?.length)row.append(sourceButton(n.source_refs,n.fact_he));
      list.append(row);
    }needs.append(list);
    needs.append(el('p',q.geographic_reason_he),el('p',q.stop_when_he));plan.append(needs);
    plan.append(el('h3','מה עדיין לא ידוע'),el('p',q.unknown_he,'limitation'));
    const searches=el('div',null,'chips');for(const query of q.local_queries)searches.append(button(query,()=>{$('query').value=query;$('field').value='';state.topic='';runSearch();}));
    plan.append(el('p','חיפוש הקשר במאגר השמור','muted'),searches);$('account').append(plan);
  }
  $('account').append(el('h2',c.summary_title_he),el('p',c.summary_he));
  if(c.limit_he)$('account').append(el('p',c.limit_he,'limitation'));
  for(const ctx of c.contexts||[]) {
    const d=el('section',null,'context');d.append(el('h3',ctx.title_he),el('p',ctx.body_he),el('p',ctx.limit_he,'muted'),sourceButton(ctx.source_refs,ctx.title_he));$('account').append(d);
  }
  for(const ctx of qr?.contexts||[]){
    const d=el('section',null,'context');d.append(el('span','מקור הקשר נוסף · אינו הוכחת ביצוע','badge'),el('h3',ctx.title_he),el('p',ctx.body_he),el('p',ctx.limit_he,'limitation'),sourceButton(ctx.source_refs,ctx.title_he));$('account').append(d);
  }
  if(qr?.searches?.length){
    const audit=el('details');audit.append(el('summary','איך נחקרה השאלה הזאת?'));
    for(const s of qr.searches){const line=el('div',null,'search-receipt');line.append(el('strong',s.query),el('small',`${s.provider.startsWith('Google')?'גוגל':'האוסף המקומי'} · ${date(s.searched_at.slice(0,10))}`),el('p',s.disposition_he));if(s.search_url)line.append(link('פתיחת החיפוש בגוגל',s.search_url));audit.append(line);}
    $('account').append(audit);
  }
  if(qr?.relations?.length){
    const checks=el('details');checks.append(el('summary','אילו קשרים נבדקו, ואילו לא הוכחו?'));
    for(const r of qr.relations){const row=el('section',null,'link-row');row.append(el('strong',r.admitted?'קשר נתמך ומוגבל':'הפריטים נשארים נפרדים'),el('p',r.explanation_he),el('p',r.limit_he,'limitation'),sourceButton(r.source_refs,'המקורות לבדיקת הקשר'));checks.append(row);}
    $('account').append(checks);
  }
  if(c.links?.length){
    const d=el('section',null,'section');d.append(el('h3','על סמך מה חוברו השלבים?'));
    c.links.forEach(l=>{const row=el('div',null,'link-row');row.append(el('strong',l.label_he),el('p',l.reason_he),button('לשלב המקושר',()=>focusItem(l.to_id),'textbutton'));d.append(row);});$('account').append(d);
  }
  const details=el('details');details.append(el('summary','מה נוסף במחקר ומה לא ניתן לקבוע'));
  details.append(el('p',c.delta_he));
  (c.checks||[]).forEach(x=>details.append(el('p',x.reason_he)));
  const w=c.web_search;
  if(w){details.append(el('h3','החיפוש ברשת'),el('p',w.query),el('p',w.note_he),link('פתיחת השאילתה בגוגל ↗',w.search_url));}
  details.append(el('h3','החיפוש המקומי שקדם לחיבור'));
  (c.local_searches||[]).forEach(s=>details.append(el('p',`${s.query||s.topic_label_he||'חיפוש לפי נושא'} — ${s.count} תוצאות בזמן המחקר`)));
  details.append(el('p','המחקר הוא תמונת מצב שמורה. לא הוכח יתרון כמותי על כל המאגר. קישור ברשימת תוצאות או דמיון מילולי אינם ראיה להמשך החלטה.'));
  $('account').append(details);
}
async function focusItem(id) {
  state.place=null;$('place-detail').hidden=true;
  const branch=state.story?.branches?.find(b=>b.member_ids.includes(id));
  if(branch&&branch.id!==state.branch){state.branch=branch.id;renderBranches();}
  const request=++state.request;state.focus=id;reading();$('search-results').hidden=true;$('account').hidden=true;$('focused').hidden=false;
  $('focused').replaceChildren(el('p','טוען את הפריט…'));
  renderTimeline();updateURL();
  try {
    const r=await api('/api/item',{id});if(request!==state.request)return;
    const d=$('focused');d.replaceChildren(button('חזרה לסיפור המלא',()=>{++state.request;state.focus=null;renderAccount();renderTimeline();updateURL();},'back'));
    d.append(el('p',date(r.date),'eyebrow'),el('h2',r.title_he),el('p',r.body_he));
    if(r.origin==='legacy')d.append(el('span','קטע ארכיון · טרם נבדק','badge unreviewed'));
    if(r.origin==='research')d.append(el('span','מקור נוסף שנבדק בנפרד','badge added'));
    if(r.reason_he)d.append(el('h3','הסיבה או ההקשר שנאמרו במקור'),el('p',r.reason_he));
    if(r.limit_he)d.append(el('p',r.limit_he,'limitation'));
    if(r.place_research){
      const geo=r.place_research, box=el('section',null,'place-note');box.append(el('h3','איזה מקום מוזכר בפריט?'));
      if(geo.place)box.append(button(geo.place.name_he,()=>showPlace(geo.place_id),'textbutton'),el('p',geo.unknown_he,'muted'),sourceButton(geo.source_refs,'המקום כפי שנכתב בפריט'));
      else box.append(el('p',geo.unknown_he,'limitation'));
      d.append(box);
    }
    if(r.passages.length){
      const s=el('section',null,'section');s.append(el('h3','הראיות לפריט הזה בלבד'));
      const groups=new Map();for(const p of r.passages){if(!groups.has(p.source_id))groups.set(p.source_id,[]);groups.get(p.source_id).push(p);}
      for(const refs of groups.values()) {
        const text=[...new Set(refs.map(p=>p.quote_he).filter(Boolean))].join(' ');
        if(text)s.append(el('p',text));s.append(sourceButton(refs,r.title_he));
      }d.append(s);
    } else if(r.source_ref?.startsWith('http'))d.append(link('המסמך המקורי ↗',r.source_ref));
    const facets=el('div',null,'chips');for(const f of r.facets.filter(f=>['person','place','project','organization'].includes(f.kind)).slice(0,12))
      facets.append(button(f.label_he,()=>{$('query').value=f.label_he;$('field').value=f.kind;runSearch();}));d.append(facets);
    const card=Array.from(document.querySelectorAll('.timeline-card')).find(c=>c.dataset.id===id);
    card?.scrollIntoView({block:'nearest',inline:'nearest',behavior:'smooth'});
    if(innerWidth<851)$('reading').scrollIntoView({block:'start',behavior:'smooth'});
  }catch(e){if(request===state.request){$('focused').replaceChildren(el('p','טעינת הפריט לא הושלמה.'),button('ניסיון נוסף',()=>focusItem(id)));}}
}
function renderTopics() {
  const assigned=new Set(state.data.facets.filter(f=>f.kind==='topic'&&record(f.record_id)?.municipality_id===state.city).map(f=>f.value));
  const q=$('topic-query').value.trim();const all=state.data.topics;
  let nodes=all.filter(t=>assigned.has(t.id));
  if(q){const matches=new Set(nodes.filter(t=>t.label_he.includes(q)).map(t=>t.id));
    for(const id of [...matches]){let p=all.find(t=>t.id===id)?.parent_id;const seen=new Set();while(p&&!seen.has(p)){seen.add(p);matches.add(p);p=all.find(t=>t.id===p)?.parent_id;}}
    nodes=nodes.filter(t=>matches.has(t.id));}
  const root=$('topic-tree');root.replaceChildren();
  const walk=(parent,container,seen=new Set())=>{
    for(const t of nodes.filter(t=>(nodes.some(n=>n.id===t.parent_id)?t.parent_id:null)===parent)){
      if(seen.has(t.id))continue;const n=button(t.label_he,()=>{state.topic=t.id;renderTopics();runSearch();},'topic');
      n.classList.toggle('active',t.id===state.topic);container.append(n);
      const child=el('div',null,'topic-child');container.append(child);walk(t.id,child,new Set([...seen,t.id]));
    }};walk(null,root);
  if(!nodes.length)root.append(el('p','אין נושאים מתאימים באוסף שנבדק. אפשר לחפש בכל הטקסט.','muted'));
}
async function runSearch() {
  state.place=null;$('place-detail').hidden=true;
  ++state.request;const request=state.request;reading();$('search-results').hidden=false;$('account').hidden=true;$('focused').hidden=true;
  const out=$('search-results');out.replaceChildren(el('p','מחפש במאגר המקומי…'));
  try {
    const r=await api('/api/search',{query:$('query').value,city:state.city,kind:$('field').value,topic:state.topic,date_from:$('from').value,date_to:$('to').value,limit:60});
    if(request!==state.request)return;
    const textRows=r.count?r.results:(r.text_fallback||[]), placeRows=r.place_results||[];
    const seen=new Set(textRows.map(x=>x.id)), rows=[...textRows,...placeRows.filter(x=>!seen.has(x.id))];
    out.replaceChildren(el('h2',`${r.count||r.fallback_count||0} התאמות בטקסט ובשדות`));
    if(placeRows.length){out.append(el('p',`${r.place_count} פריטים מקושרים לפי כתובת או שם מתקן. לא כל פריט מציין חלקה. הקישור אינו מאחד תקציבים או מוכיח ביצוע.`,'place-explanation'));const chips=el('div',null,'chips');for(const p of r.places)chips.append(button(p.name_he,()=>showPlace(p.id)));out.append(chips);}
    if(!r.count&&textRows.length)out.append(el('p','לא נמצאו התאמות בשדה המסומן. אלה אזכורים בטקסט בלבד; הם אינם זיהוי מאומת של אדם, מקום או פרויקט.','limitation'));
    if(r.match_mode==='text_contains'&&r.count)out.append(el('p','ההתאמות כוללות מילים עם אותיות צמודות, למשל ו׳ או ל׳ בתחילת מילה. אלה תוצאות לאיתור מידע, לא הוכחה לקשר.','muted'));
    if(!rows.length)out.append(el('p','לא נמצאו תוצאות. אפשר לנסות מילה קצרה יותר או לנקות מסננים.'));
    if((r.count||r.fallback_count)>rows.length)out.append(el('p',`מוצגות ${rows.length} התוצאות הראשונות. אפשר לצמצם את החיפוש.`,'muted'));
    out.append(button('חזרה לסיפור',()=>{$('search-results').hidden=true;renderAccount();},'back'));
    for(const x of rows){const n=el('article',null,'result');n.append(button(x.title_he,()=>{
      const c=state.data.cases.find(c=>c.member_ids.includes(x.id));
      if(c)pickCase(c.id);
      else {state.story=null;state.shown=[];state.branch='';$('timeline').replaceChildren();$('branch-filters').replaceChildren();$('story-title').textContent=x.title_he;$('story-summary').textContent='פריט מהחיפוש המקומי. הוא אינו משויך לסיפור מחקר שנבדק באוסף הזה.';$('timeline-note').textContent='';$('research-delta').textContent='תוצאת חיפוש אינה חיבור אוטומטי לציר הזמן.';updateArrows();}
      focusItem(x.id);
    }));n.append(el('small',`${date(x.date)} · ${x.origin==='legacy'?'ארכיון שטרם נבדק':x.origin==='research'?'נוסף במחקר':'האוסף הקיים'}`));if(x.place_id)n.append(el('p',`דרך המקום: ${x.place_name_he}`,'place-explanation'));n.append(el('p',x.body_he));out.append(n);}
    $('reading').focus();
  }catch(e){if(request===state.request)out.replaceChildren(el('p','החיפוש לא הושלם.'),button('ניסיון נוסף',runSearch));}
}
function renderPlaces(){
  let panel=$('place-browser');
  if(!panel){panel=el('details');panel.id='place-browser';panel.append(el('summary','מקומות, כתובות ומתקנים'));$('discovery').insertBefore(panel,$('topic-panel'));}
  while(panel.children.length>1)panel.lastChild.remove();
  const places=state.data.places.filter(p=>p.municipality_id===state.city);
  panel.append(el('p',places.length?`${places.length} מקומות שנבדקו בשאלות המחקר. זה אינו מיפוי מלא של הרשות.`:'עדיין אין מחקר מקומות שנבדק ברשות זו. אפשר לחפש בטקסט.','muted'));
  for(const p of places)panel.append(button(`${p.name_he} · ${p.record_count} פריטים`,()=>showPlace(p.id),'place-button'));
}
async function showPlace(id){
  const request=++state.request;state.place=id;state.focus=null;reading();updateURL();
  for(const n of ['account','focused','search-results'])$(n).hidden=true;
  const out=$('place-detail');out.hidden=false;out.replaceChildren(el('p','טוען את פרטי המקום…'));
  try{
    const p=await api('/api/place',{id,city:state.city});if(request!==state.request)return;
    out.replaceChildren(button('חזרה לשאלה',()=>{++state.request;renderAccount();updateURL();},'back'),el('h2',p.name_he),el('p','פריטים שנקשרו לפי כתובת או שם מתקן. כל שדה נתמך במקור שלו; לא כל פריט מציין חלקה. אין בכך הוכחה לאותו שטח, פרויקט או תהליך.','place-explanation'));
    const values=[['רחוב',p.street_he],['מספר בית',p.house_number],['שכונה',p.neighborhood_he],['גוש',p.block_number],['חלקה',p.parcel_number],['היקף החלקה',p.parcel_scope==='part_of_parcel'?'חלק מחלקה':p.parcel_scope==='parcel_reference'?'אזכור חלקה; גבול הנכס לא נבדק':null]];
    const fields=el('dl',null,'place-fields');for(const [label,value] of values)if(value)fields.append(el('dt',label),el('dd',value));out.append(fields);
    out.append(el('p',p.location_limit_he,'limitation'),el('p','קואורדינטות וגבולות: לא נבדקו. המפה נשארת ריקה.','muted'));
    if(p.aliases.length)out.append(el('p','שם נוסף ממקור הקשר: '+p.aliases.join(' · ')));
    out.append(sourceButton(p.source_refs,'המקור לזיהוי המקום'),el('h3','הפריטים, כל אחד עם הפעולה והמקור שלו'));
    for(const m of p.mentions){const row=el('article',null,'result');row.append(button(m.title_he,()=>{const c=state.data.cases.find(x=>x.member_ids.includes(m.id));if(c)pickCase(c.id);focusItem(m.id);}),el('small',date(m.date)),sourceButton(m.source_refs,m.title_he));out.append(row);}
    $('reading').focus();
  }catch(e){if(request===state.request)out.replaceChildren(el('p','פרטי המקום לא נטענו.'),button('ניסיון נוסף',()=>showPlace(id)));}
}
async function openSource(refs,title) {
  $('source-title').textContent=title;const content=$('source-content');content.replaceChildren(el('p','טוען את המקור…'));
  if(!$('source-dialog').open)$('source-dialog').showModal();
  try {
    content.replaceChildren();
    for(const ref of refs){
      const d=el('section',null,'source-piece');content.append(d);
      d.append(el('h3',(ref.title_he||'המקור')+(ref.page?` · עמוד ${ref.page}`:'')));
      if(ref.quote_he)d.append(el('blockquote',ref.quote_he));
      const url='/api/source?'+new URLSearchParams({id:ref.source_id,...(ref.page?{page:ref.page}:{})});
      if(ref.page){
        const img=new Image();img.src=url;await img.decode();
        const regions=(ref.regions||[]).map(r=>Array.isArray(r)?r:(r.bbox||r.rect||[r.x0,r.y0,r.x1,r.y1])).filter(r=>r.length===4&&r.every(Number.isFinite));
        const box=regions.length?[Math.max(0,Math.min(...regions.map(r=>r[0]))-.035),Math.max(0,Math.min(...regions.map(r=>r[1]))-.025),Math.min(1,Math.max(...regions.map(r=>r[2]))+.035),Math.min(1,Math.max(...regions.map(r=>r[3]))+.025)]:[0,0,1,1];
        const [x,y,x1,y1]=box.map((v,i)=>v*(i%2?img.naturalHeight:img.naturalWidth));
        const canvas=el('canvas');canvas.width=Math.ceil(x1-x);canvas.height=Math.ceil(y1-y);canvas.setAttribute('role','img');canvas.setAttribute('aria-label','קטע מהמקור עם סימון הקטעים התומכים');
        const ctx=canvas.getContext('2d');ctx.drawImage(img,x,y,x1-x,y1-y,0,0,x1-x,y1-y);ctx.fillStyle='rgba(255,205,30,.25)';
        for(const [a,b,c,e] of regions)ctx.fillRect(a*img.naturalWidth-x,b*img.naturalHeight-y,(c-a)*img.naturalWidth,(e-b)*img.naturalHeight);
        d.append(canvas);const full=el('details');full.append(el('summary','הצגת העמוד המלא'));img.alt='העמוד המלא ללא סימון';full.append(img);d.append(full);
      } else {
        const response=await fetch(url);if(!response.ok)throw Error('source');const text=await response.text();
        const details=el('details');details.append(el('summary','הצגת הטקסט שנשמר מהמקור'),el('pre',text));d.append(details);
        const info=await api('/api/source-info',{id:ref.source_id});
        if(info.publisher_he)d.append(el('p',`המפרסם: ${info.publisher_he}`,'muted'));
        if(info.publication_metadata_timestamp)d.append(el('p',`תאריך פרסום בפרטי העמוד: ${date(info.publication_metadata_timestamp.slice(0,10))}`));
        if(info.modification_metadata_timestamp)d.append(el('p',`תאריך עדכון בפרטי העמוד: ${date(info.modification_metadata_timestamp.slice(0,10))}`));
        if(info.date_limit_he)d.append(el('p',info.date_limit_he,'limitation'));
        d.append(link('העמוד המקורי שנשמר, כטקסט ↗','/api/source?'+new URLSearchParams({id:ref.source_id,raw:'1'})));
      }
      d.append(link('המקור השמור ↗','/api/source?'+new URLSearchParams({id:ref.source_id})));
      if(ref.source_url)d.append(document.createTextNode(' · '),link('באתר המפרסם ↗',ref.source_url));
    }
  }catch(e){content.append(el('p','חלק מהמקור לא נטען. אפשר לפתוח את הקישור למקור השמור או לנסות שוב.','limitation'));}
}
async function start() {
  try {
    state.data=await api('/api/bootstrap');
    $('city').replaceChildren(...state.data.municipalities.map(c=>{const o=el('option',c.name_he);o.value=c.id;return o;}));
    const counts=state.data.counts;$('total-coverage').textContent=`${counts.baseline||0} פריטי החלטה קיימים, ${counts.research||0} שלבים נוספים ו־${counts.legacy||0} קטעי ארכיון שטרם נבדקו. החיפוש מכסה את האינדקס; מחקר הרשת מכסה את 14 השאלות בלבד.`;
    $('total-coverage').append(el('p',`בהרחבה הנוכחית: ${state.data.questions.length} שאלות מוצעות ו-${state.data.places.length} מקומות שנבדקו. השאלות נגזרו מהמקורות ולא מסקר תושבים. נתוני מיקום מדויקים שלא הוכחו נשארו חסרים.`));
    const q=new URLSearchParams(location.search), c=state.data.cases.find(c=>c.id===q.get('case'));
    const first=state.data.questions?.[0];
    pickCity(c?.municipality_id||q.get('city')||first?.municipality_id||'municipality-bnei-brak',c?.id||(!q.get('city')?first?.case_id:null));
    if(q.get('item'))await focusItem(q.get('item'));
    else if(q.get('place'))await showPlace(q.get('place'));
    if(!state.data.research_ready)error('החיפוש המקומי זמין. תיקי המחקר עדיין לא נטענו.');
  }catch(e){$('story-title').textContent='הטעינה לא הושלמה';error('החיבור למאגר המקומי לא הושלם.');}
}
$('searchform').addEventListener('submit',e=>{e.preventDefault();runSearch();});
$('city').addEventListener('change',()=>pickCity($('city').value));
$('earlier').addEventListener('click',()=>move(-1));$('later').addEventListener('click',()=>move(1));
$('close-source').addEventListener('click',()=>$('source-dialog').close());
$('source-dialog').addEventListener('click',e=>{if(e.target===$('source-dialog'))$('source-dialog').close();});
$('topic-query').addEventListener('input',renderTopics);
$('all-topics').addEventListener('click',()=>{state.topic='';renderTopics();runSearch();});
$('filters-toggle').addEventListener('click',()=>{const open=$('filters').hidden;$('filters').hidden=!open;document.body.classList.toggle('filters-open',open);$('filters-toggle').setAttribute('aria-expanded',String(open));});
$('clear').addEventListener('click',()=>{$('field').value='';$('from').value='';$('to').value='';state.topic='';renderTopics();runSearch();});
for(const part of ['discovery','reading'])$('toggle-'+part).addEventListener('click',()=>{const hidden=document.body.classList.toggle('hide-'+part);$('toggle-'+part).setAttribute('aria-expanded',String(!hidden));});
document.querySelector('.skip').addEventListener('click',e=>{e.preventDefault();reading();$('reading').focus();$('reading').scrollIntoView({block:'start'});});
start();
