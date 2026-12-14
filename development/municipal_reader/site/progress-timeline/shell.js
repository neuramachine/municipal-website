import {questionTopics, readerSearch, subscriptions, projectUpdates, projectEvidence, projectFilters} from './question-header.js?v=13';
import {normalize} from './menu-search.js?v=5';

const frame = document.querySelector('iframe');
const dashboardPath = '/municipalities/ask';
const headerMenuAliases = {renters:'resident-questions', neighborhoods:'resident-questions', topics:'council-questions'};
const defaultCity = 'municipality-katzrin';
const defaultRecord = 'intake-kz-daliyot-head-acceptance';
const home=document.getElementById('reader-home');
let requested, moduleReady, pendingSearch;
function catalogue(){
  if(!requested)requested=fetch('./reviewed.json',{cache:'no-cache'}).then(response=>{
    if(!response.ok) throw Error('research unavailable');
    return response.json();
  }).catch(()=>{requested=null;return null;});
  return requested;
}
const isHome=()=>!location.hash&&[...new URLSearchParams(location.search).keys()].every(k=>['municipality','research'].includes(k));
let attached, surface, expected = '';
const welcome=document.getElementById('reader-welcome');
const dismiss=()=>{ if(welcome) welcome.hidden=true; };
window.addEventListener('reader-ready', dismiss);
function retry(){
  welcome.hidden=false;
  welcome.querySelector('span').textContent='הטעינה לא הושלמה. אפשר לנסות שוב או לחזור לדף הבית.';
  welcome.querySelector('progress').hidden=true;
  if(welcome.querySelector('button'))return;
  const again=document.createElement('button');
  again.textContent='ניסיון נוסף';again.onclick=()=>location.reload();welcome.append(again);
}
window.addEventListener('reader-ready',()=>{
  if(pendingSearch){
    const {query,address}=pendingSearch;
    pendingSearch=null;
    frame.contentDocument.getElementById('rag-dashboard').layoutSearch.openReaderQuery(query,address);
  }
});
document.querySelector('.skip-link').addEventListener('click',event=>{
  const action=frame.contentDocument?.querySelector('.narrativeSkip');
  if(action){event.preventDefault(); action.click();}
});
let returningTo;
const waiting = new WeakSet();

function params() {
  const result = new URLSearchParams(location.search);
  if (!result.get('municipality')) result.set('municipality',defaultCity);
  if (result.get('municipality') === defaultCity && [...result.keys()].every(key => ['research','municipality'].includes(key))) {
    result.set('view','records');
    result.set('record',defaultRecord);
    result.set('scope','record:'+defaultRecord);
    result.set('event','record-'+defaultRecord);
  }
  result.set('research', '1');
  return result;
}
function key(query) {
  const p = new URLSearchParams(query);
  p.delete('progress_preview');
  p.sort();
  return p.toString();
}
function openDashboard() {
  home.hidden=true;
  frame.parentElement.hidden=false;
  welcome.hidden=false;
  moduleReady=import('./timeline.js?v=94').catch(()=>null);
  catalogue();
  setTimeout(()=>{if(!welcome.hidden)retry();},25000);
  const p = params();
  // Preserve the featured landing state across a reload of its resolved URL.
  const record = p.get('record');
  const featured = Boolean(record && (!new URLSearchParams(location.search).has('record') ||
    (!location.hash && history.state?.featuredRecord === record)));
  frame.toggleAttribute('data-featured-entry', featured);
  if (featured) history.replaceState({...history.state, featuredRecord:record}, '');
  expected = key(p);
  p.set('progress_preview','1');
  attached = surface = null;
  frame.contentWindow.location.replace(dashboardPath + '?' + p);
}
function detailFragment(kind, id, centered) {
  if (!kind) return '';
  const preview = kind === 'stage-preview';
  const params = new URLSearchParams([[preview ? 'stage' : kind,id]]);
  if (preview) params.set('preview','1');
  if (centered) params.set('answer-layout','center');
  return params.toString();
}
function detailParents() {
  return history.state?.detailParents || [];
}
function closeNestedDetail() {
  const parent = detailParents().at(-1);
  if (!parent) return false;
  if (!returningTo) {
    returningTo = parent;
    history.back();
  }
  return true;
}
function writeDetail(kind, id, replace = false, fromQuestionMenu = false, centered = false, parentView) {
  const url = new URL(location.href);
  url.hash = detailFragment(kind,id,centered);
  const previousMenuAnswer = Boolean(history.state?.questionMenuAnswer);
  const fragment = location.hash.slice(1);
  let parents = detailParents();
  if (location.href !== url.href) {
    // Native answers live in the dashboard query and can have no hash.
    if (parentView && (fragment || parentView.answerDialog)) {
      // The previous history entry is the dialog view that opened this detail.
      parents = [...parents,{...parentView,fragment,questionMenuAnswer:previousMenuAnswer}];
    } else if (!replace || !kind || !new URLSearchParams(fragment).has(kind)) parents = [];
  }
  const state = fromQuestionMenu || parents.length ? {questionMenuAnswer:fromQuestionMenu,detailParents:parents} : null;
  if (location.href !== url.href) history[replace ? 'replaceState' : 'pushState'](state, '', url);
  else if (fromQuestionMenu !== previousMenuAnswer) history.replaceState(state,'',url);
  surface?.restore();
}
function readDetail() {
  const detail = new URLSearchParams(location.hash.slice(1));
  const [kind,city] = [...detail][0] || [];
  // Translate old menu keys during same-page navigation without moving the
  // selected decision or adding a browser history entry.
  if (!city || !Object.hasOwn(headerMenuAliases,kind)) return detail;
  const url = new URL(location.href);
  const migrated = new URLSearchParams([[headerMenuAliases[kind],city]]);
  url.hash = migrated.toString();
  history.replaceState(history.state,'',url);
  return migrated;
}
async function attach() {
  const doc = frame.contentDocument;
  if (!doc || doc === attached || doc.location.pathname !== dashboardPath) return;
  // A route message can arrive before the reader's deferred script supplies
  // the shared controls. Wait for that script, without waiting for map tiles.
  if (!doc.getElementById('rag-dashboard')?.readerIcon && doc.readyState !== 'complete') {
    doc.addEventListener('DOMContentLoaded',attach,{once:true});
    return;
  }
  // The dashboard can announce its route between two deferred scripts. Wait
  // for both native controls without waiting for external map tiles to load.
  if (!doc.querySelector('.layoutTimelineStrip') || !doc.getElementById('question-answer-dialog')) {
    if (!waiting.has(doc)) {
      waiting.add(doc);
      const ready = new MutationObserver(() => {
        if (frame.contentDocument !== doc) { ready.disconnect(); return; }
        if (doc.querySelector('.layoutTimelineStrip') && doc.getElementById('question-answer-dialog')) {
          ready.disconnect(); attach();
        }
      });
      ready.observe(doc, {childList:true,subtree:true});
    }
    return;
  }
  attached = doc;
  const [data,components] = await Promise.all([catalogue(),moduleReady]);
  if (attached !== doc || frame.contentDocument !== doc) return;
  if (!data||!components) {
    retry();
    const note = doc.createElement('p');
    note.setAttribute('role', 'status');
    note.textContent = 'נתוני ציר ההתקדמות לא נטענו. הקשרים הקיימים זמינים. אפשר לטעון מחדש כדי לנסות שוב.';
    doc.querySelector('#timeline-title').after(note);
    return;
  }
  const css = doc.createElement('link');
  css.rel = 'stylesheet';
  css.href = '/progress-timeline/timeline.css?v=48';
  // Insert before Reader styles once. Re-appending an active link triggers
  // another transfer and can remove the layout if that transfer fails.
  const styles=doc.querySelector('link[href^="/reader.css"]');
  doc.head.insertBefore(css,styles||null);
  const dashboard = doc.getElementById('rag-dashboard');
  function navigate(query, hash = '', fromSearch = false) {
    if (!dashboard.applySearchRoute || dashboard.dataset.loaded !== 'true') return false;
    const next = new URL(location.href);
    next.search = query.toString();
    next.searchParams.delete('progress_preview');
    next.hash = hash;
    if (next.href !== location.href) history.pushState(null, '', next);
    if (fromSearch || key(next.search) !== key(doc.location.search)) {
      dashboard.applySearchRoute(next.searchParams, {fromSearch});
      surface.syncRoute();
    } else surface.restore();
    return true;
  }
  dashboard.navigateSearchResult = query => navigate(query, '', true);
  dashboard.navigatePreviousItem = query => navigate(query, detailFragment('selected-view', query.get('record')), true);
  surface = components.mountTimeline(doc, data, {
    detail: readDetail,
    detailParents,
    closeNestedDetail,
    open: writeDetail,
    fromQuestionMenu: () => Boolean(history.state?.questionMenuAnswer),
    href: (query, kind, id, centered = false) => {
      const url = new URL(location.pathname, location.origin);
      const publicQuery = new URLSearchParams(query);
      publicQuery.delete('progress_preview');
      url.search = publicQuery.toString();
      if (kind) url.hash = detailFragment(kind,id,centered);
      return url.href;
    }
  });
  // Dialog and timeline controls can handle clicks themselves. Any remaining
  // link to this timeline uses its bookmark without replacing either document.
  doc.addEventListener('click', event => {
    if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest?.('a[href]');
    if (!link || link.hasAttribute('download') || (link.target && !['_self', '_top'].includes(link.target))) return;
    const url = new URL(link.href);
    if (url.origin !== location.origin || url.pathname !== location.pathname) return;
    if (!navigate(url.searchParams, url.hash)) return;
    event.preventDefault();
    const record = url.searchParams.get('record');
    if (record && !url.searchParams.has('answer') && (!url.hash || new URLSearchParams(url.hash.slice(1)).has('selected-view'))) {
      surface.revealRecord(record);
    }
  });
  surface.restore();
}
frame.addEventListener('load', attach);
window.addEventListener('message', event => {
  if (event.origin !== location.origin || event.source !== frame.contentWindow ||
      event.data?.type !== 'municipal-route') return;
  const doc = frame.contentDocument;
  const route = new URL(event.data.href, location.origin);
  if (!doc || route.href !== doc.location.href || route.pathname !== dashboardPath ||
      route.origin !== location.origin) return;
  if (expected && key(route.search) !== expected && doc.readyState === 'loading') return;
  expected = '';
  // The native page owns its query. The separate page owns its pathname
  // and only the fragment used to bookmark a research detail.
  const next = new URL(location.href);
  next.search = route.search;
  next.searchParams.delete('progress_preview');
  if (next.href !== location.href) history.replaceState(history.state, '', next);
  attach();
  surface?.refresh();
});
window.addEventListener('popstate', () => {
  if(isHome()){location.reload();return;}
  const parentView = returningTo?.fragment === location.hash.slice(1) ? returningTo : undefined;
  returningTo = undefined;
  const doc = frame.contentDocument;
  if (!doc || doc.location.pathname !== dashboardPath) { openDashboard(); return; }
  const query = params();
  if (key(doc.location.search) !== key(query)) {
    const dashboard = doc.getElementById('rag-dashboard');
    if (surface && dashboard?.applySearchRoute) {
      dashboard.applySearchRoute(query);
      surface.syncRoute();
    } else openDashboard();
    return;
  }
  surface?.restore(parentView);
});
window.addEventListener('hashchange', () => surface?.restore());
// Start with the header menus closed, including when the URL was copied
// while a menu was open. Answer and evidence links still open their detail.
const [initialDetail] = new URLSearchParams(location.hash.slice(1)).keys();
if (initialDetail === 'resident-questions' || initialDetail === 'council-questions' ||
    Object.hasOwn(headerMenuAliases,initialDetail)) writeDetail('','',true);
if(isHome())startHome();
else openDashboard();

// A fresh visit needs just the decision list. Load the full research,
// geographic layers and embedded Reader only when someone requests them.
async function startHome(){
  dismiss();
  frame.parentElement.hidden=true;
  home.hidden=false;
  const get=id=>document.getElementById('rh-'+id);
  const search=get('query'), city=get('city'), feed=get('content'), note=get('feedback');
  const skip=document.querySelector('.skip-link');
  skip.href='#rh-query';
  let tab='recent', filter='', term='', sequence=0, pageSize=12;
  let data, collection, rows=[], issues=[], questions=[], index, match, geo, geoCity, evidence;
  let current=new URLSearchParams(location.search).get('municipality')||defaultCity;
  let saved=subscriptions(current);
  const node=(tag,text,cls)=>{
    const n=document.createElement(tag);
    if(text)n.textContent=text;
    if(cls)n.className=cls;
    return n;
  };
  function button(text,fn,cls='rh-chip'){
    const b=node('button',text,cls);b.type='button';b.onclick=fn;return b;
  }
  function route(record,kind,id){
    const url=new URL(location.pathname,location.origin);
    const p=new URLSearchParams({municipality:current,view:'records'});
    if(record)for(const [k,v] of Object.entries({record,scope:'record:'+record,event:'record-'+record}))p.set(k,v);
    url.search=p;
    if(kind)url.hash=new URLSearchParams([[kind,id]]);
    return url.href;
  }
  function navigate(url,query){
    // Keep typed addresses out of the URL and local storage.
    pendingSearch=query;
    history.replaceState({feed:{tab,filter,pageSize,top:home.scrollTop}},'');
    history.pushState(null,'',url);
    skip.href='#page-content';
    openDashboard();
  }
  function link(label,url,cls='rh-link'){
    const a=node('a',label,cls);a.href=url;
    a.onclick=e=>{
      if(e.button||e.ctrlKey||e.altKey||e.shiftKey||e.metaKey)return;
      e.preventDefault();navigate(url);
    };
    return a;
  }
  const searchTerms=()=>normalize(term).split(' ').filter(Boolean);
  function matches(text){return searchTerms().every(t=>normalize(text).includes(t));}
  function choose(next,value=''){
    clearTimeout(timer);
    tab=next;filter=value;pageSize=12;term='';search.value='';
    search.placeholder=next==='area'?'כתובת, רחוב או מקום':next==='projects'?'חיפוש פרויקט או מקום':'חיפוש שאלה, כתובת או החלטה';
    render();
  }
  function rowView(item){
    const box=node('article','','rh-row');
    const labels=(index.byRecord.get(item.id)||[]).map(k=>index.labels.get(k));
    box.append(node('small',[item.date?.split('-').reverse().join('.'),...labels,item.type].filter(Boolean).join('  ·  ')),
      link(item.title,route(item.id)),node('p',item.summary));
    return box;
  }
  function questionView(q){
    const a=link(q.title,route((q.records||[]).find(id=>rows.some(r=>r.id===id)),q.kind,q.id),'rh-question');
    const bound=collection.question_subjects?.[current]?.[q.kind]?.[q.id];
    const direct=bound?.[0]===q.title&&index.labels.has(bound[1]);
    const context=index.context(q);
    const via=direct?'':index.related(q).length?' • לפי החלטה קשורה':context?' • '+context:'';
    a.prepend(node('small',(q.detail?.cross_topic_story?'בין נושאים':q.audience==='resident'?'שאלת תושב':'שאלה על החלטה')+via));
    return a;
  }
  function saveControl(key,version,title){
    const active=saved.has(key);
    const b=button(active?'✓ במעקב':'+ מעקב',()=>{
      if(!saved.save(key,active?null:version)){note.textContent='השמירה אינה זמינה בדפדפן זה.';return;}
      render();
    },'rh-follow');
    b.setAttribute('aria-pressed',String(active));
    b.setAttribute('aria-label',(active?'הסרת מעקב אחר ':'מעקב אחר ')+title);
    return b;
  }
  function projectView(i){
    const box=node('article','','rh-project');
    const latest=data.events[i.latest], key='project:'+i.id, version=projectUpdates(data,i);
    const anchor=rows.find(r=>r.id===latest?.record&&r.issue===i.id)||rows.find(r=>r.issue===i.id);
    const name=anchor?link(i.title,route(anchor.id,'tracking',anchor.id)):node('strong',i.title);
    box.append(saveControl(key,version,i.title),name);
    if(saved.changed(key,version)){
      box.append(button('יש עדכון • סימון כנקרא',()=>{if(saved.save(key,version))render();},'rh-changed'));
    }
    if(i.status)box.append(node('small',i.status));
    const sections=new Set((evidence.get(i.id)||[]).flatMap(item=>item.sections));
    if(sections.size)box.append(node('small',[...sections].map(k=>projectFilters.get(k)).join(' • '),'rh-kinds'));
    if(latest)box.append(node('p',[latest.display_date,latest.heading].filter(Boolean).join(' · ')));
    if(i.gap)box.append(node('p','עדיין פתוח • '+i.gap,'rh-gap'));
    const sources=questions.filter(q=>index.issueByQuestion.get(q.id)===i.id);
    if(sources.length){
      const more=node('details');more.append(node('summary','שאלות ומקורות ('+sources.length+')'));
      more.ontoggle=()=>{if(more.open&&more.childElementCount===1)more.append(...sources.map(questionView));};
      box.append(more);
    }
    return box;
  }
  function list(items,view,empty='לא נמצאו תוצאות מתאימות.'){
    if(!items.length){feed.append(node('p',empty,'rh-empty'));return;}
    const box=node('div','','rh-list');
    feed.append(box);
    const more=button('הצגת עוד תוצאות',()=>{pageSize+=12;show();},'rh-more');
    function show(){
      const offset=box.childElementCount;
      box.append(...items.slice(offset,pageSize).map(view));
      more.hidden=items.length<=pageSize;
      if(offset)box.children[offset]?.querySelector('a,button')?.focus();
    }
    feed.append(more);show();
  }
  const label=(text,desc)=>{
    const head=node('div','','rh-caption');
    head.append(node('h2',text));
    if(desc)head.append(node('p',desc));
    feed.append(head);return head;
  };
  function chips(pairs){
    const box=node('div','','rh-chips');
    for(const [key,title] of pairs){
      const item=button(title,()=>{
        if(tab==='projects'){filter=key;pageSize=12;render();}
        else choose(tab,key);
      });
      item.setAttribute('aria-pressed',String(filter===key));
      box.append(item);
    }
    feed.append(box);
    const selected=box.querySelector('[aria-pressed=true]');
    if(selected&&box.scrollWidth>box.clientWidth)
      box.scrollLeft=selected.getBoundingClientRect().right-box.getBoundingClientRect().right;
  }
  function arrange(){
    const he=collection.hebrew_presentation?.records||{};
    const corrected=collection.item_source_passages?.presentation_corrections||{};
    const topic=new Map((data?.records||[]).map(r=>[r.id,r.issue]));
    if(data)evidence??=projectEvidence(data);
    rows=collection.episodes.filter(r=>r.municipality_id===current&&r.is_protocol_decision)
      .map(r=>({id:r.id,kind:'record',title:he[r.id]?.subject||r.subject,issue:topic.get(r.id),
        summary:corrected['record:'+r.id]?.final_text_he||he[r.id]?.summary||r.summary,
        date:r.date||'',type:r.decision_type?.label_he,isDecision:true,year:r.date?.slice(0,4),sortDate:r.date||''}))
      .sort((a,b)=>b.date.localeCompare(a.date));
    index=questionTopics(collection,current,data);
    questions=(data?.menu_questions||[]).filter(q=>q.city===current&&!q.detail?.awaiting_source_review);
    issues=(data?.issues||[]).filter(i=>i.city===current).sort((a,b)=>
      (data.events[b.latest]?.observed||'').localeCompare(data.events[a.latest]?.observed||''));
    match=null;
    const cityName=city.selectedOptions[0]?.textContent;
    get('title').textContent='מה קורה ב'+cityName+'?';
    get('eyebrow').textContent='החלטות, תקציבים ושירותים לתושבים';
    document.title='הרשות שלי · '+cityName;
    get('saved').textContent='♡ המעקב שלי'+(saved.entries().length?' ('+saved.entries().length+')':'');
  }
  function zones(){
    const options=new Map();
    for(const [id,places] of Object.entries(geo?.decision_places?.records||{})){
      for(const place of places){
        if(!place.object||place.fallback||!['street','neighborhood','district','zone'].includes(place.kind))continue;
        // Use the atlas's explicit shared drawing id. Similar names alone
        // cannot establish that two map features represent the same place.
        const key=geo.local_map?.drawing_groups?.[place.site_id]||place.site_id||place.object;
        const type=geo.decision_places.objects?.[place.object]?.geometry?.type;
        if(!options.has(key))options.set(key,{label:place.name,type,records:new Map()});
        const zone=options.get(key);
        if(place.name.length<zone.label.length)zone.label=place.name;
        zone.records.set(id,place);
      }
    }
    return options;
  }
  function zoneRows(zone){
    return rows.filter(r=>zone.records.has(r.id));
  }
  const revision=items=>JSON.stringify(items.map(r=>[r.id,r.date]));
  function updateWatch(){
    const entries=saved.entries();
    let changes=0;
    for(const [key] of entries){
      const id=key.slice(key.indexOf(':')+1);
      let version;
      if(key.startsWith('project:')){
        const issue=issues.find(i=>i.id===id);
        if(issue)version=projectUpdates(data,issue);
      }else if(key.startsWith('topic:')&&index.labels.has(id)){
        version=revision(rows.filter(r=>index.byRecord.get(r.id)?.includes(id)));
      }else if(key.startsWith('area:')&&geoCity===current){
        const zone=zones().get(id);
        if(zone)version=revision(zoneRows(zone));
      }
      if(version&&saved.changed(key,version))changes++;
    }
    get('saved').textContent=changes?'● עדכונים ('+changes+')':'♡ המעקב שלי'+(entries.length?' ('+entries.length+')':'');
    get('saved').classList.toggle('rh-new',!!changes);
  }
  async function render(){
    const ticket=++sequence;
    for(const b of home.querySelectorAll('[data-tab]'))b.setAttribute('aria-pressed',String(b.dataset.tab===tab));
    if(!collection)return;
    feed.replaceChildren();note.textContent='';
    const watching=saved.entries().map(([key])=>key);
    const needed=!!term||tab==='topics'||tab==='projects'||(tab==='saved'&&watching.some(k=>k.startsWith('project:')));
    // Show the feed immediately even when a followed topic needs a second request.
    if(!needed&&!data&&watching.some(k=>k.startsWith('project:'))){
      catalogue().then(result=>{
        if(!result||ticket!==sequence)return;
        data=result;arrange();updateWatch();
      });
    }
    if(needed&&!data){
      note.textContent='טוענים שאלות ומקורות…';
      const result=await catalogue();
      if(ticket!==sequence)return;
      if(!result){note.replaceChildren('המקורות אינם זמינים כרגע. ',button('ניסיון נוסף',render));return;}
      data=result;arrange();note.textContent='';
    }
    updateWatch();
    if(geoCity!==current&&(tab==='area'||watching.some(k=>k.startsWith('area:')))){
      const wait=tab==='area'||tab==='saved';
      if(wait)note.textContent='טוענים מקומות…';
      const loading=fetch('/context-api/resident-geography?'+new URLSearchParams({municipality:current,research:'1',progress_preview:'1'}))
        .then(r=>r.ok?r.json():null).catch(()=>null).then(result=>{
          if(ticket!==sequence)return;
          geo=result?.city===current?result:null;
          if(geo)geoCity=current;
          if(wait)note.textContent=geo?'':'אין כרגע מידע גאוגרפי זמין לרשות זו.';
          updateWatch();
        });
      if(wait){await loading;if(ticket!==sequence)return;}
    }
    if(term&&tab!=='area'&&tab!=='projects'){
      match??=readerSearch([...questions,...rows]);
      const {hits}=match(term);
      label('תוצאות במאגר',hits.length+' תוצאות • השאלות מובילות לתשובות ולמקורות.');
      feed.append(button('חיפוש נוסף במסמכים ובמפה',()=>openSearch(false),'rh-more'));
      list(hits,h=>{const item=h.row.kind==='record'?rowView(h.row):questionView(h.row);
        if(h.similar)item.prepend(node('small','התאמה חלקית'));return item;});
    }else if(tab==='recent'){
      const subjects=[...index.labels].filter(([id])=>rows.some(r=>index.byRecord.get(r.id)?.includes(id)));
      label('החלטות אחרונות','לפי תאריך ההחלטה במקורות שנבדקו');
      chips([['','הכול'],...subjects]);
      const items=rows.filter(r=>!filter||index.byRecord.get(r.id)?.includes(filter));
      if(filter)feed.append(saveControl('topic:'+filter,revision(items),index.labels.get(filter)));
      list(items,rowView,'אין כרגע החלטות להצגה ברשות זו.');
    }else if(tab==='topics'){
      label('שאלות לפי נושא','כולל שאלות שנמצאו דרך החלטות קשורות. שאלה יכולה להופיע בכמה נושאים.');
      const opts=[...index.labels].filter(([id])=>questions.some(q=>index.subjects(q).includes(id)));
      chips([['','הכול'],['stories','בין נושאים'],...opts]);
      const items=questions.filter(q=>!filter||(filter==='stories'?q.detail?.cross_topic_story:index.subjects(q).includes(filter)));
      list(items,questionView);
    }else if(tab==='projects'){
      label('פרויקטים ונושאים','השלב האחרון שתועד, מה שעדיין פתוח וקישורים למקורות');
      chips([['','הכול'],...projectFilters]);
      list(issues.filter(i=>{
        const docs=evidence.get(i.id)||[];
        if(filter&&!docs.some(d=>d.sections.includes(filter)))return false;
        return !term||matches([i.title,i.place,i.affected,i.status,i.gap].join(' '))||
          docs.some(({event})=>matches([event.heading,event.body].join(' ')));
      }),projectView);
    }else if(tab==='area'){
      const options=zones();
      label('בסביבה שלי','בחרו אזור או הקלידו כתובת למעלה לחיפוש במפה. קשר לאזור אינו הוכחה להשפעה על כל בית בו.');
      const z=options.get(filter);
      if(!z){
        const places=node('div','','rh-places');
        for(const [k,zone] of [...options].sort(([,a],[,b])=>a.label.localeCompare(b.label,'he'))){
          const area=button(zone.label,()=>choose('area',k),'rh-chip');
          const kind={point:'נקודת ציון',line:'תוואי',polygon:'אזור'}[zone.type]||'מקום';
          area.append(node('small',kind+' · החלטות '+zoneRows(zone).length));
          places.append(area);
        }
        feed.append(places);
      }else{
        const items=zoneRows(z);
        const heading=label(z.label);
        heading.append(button('כל האזורים',()=>choose('area')),saveControl('area:'+filter,revision(items),z.label));
        list(items,r=>{const row=rowView(r), p=z.records.get(r.id);
          row.append(node('small',[p.orientation_only?'להתמצאות בלבד':'קשר למקום',p.name,p.limit].filter(Boolean).join(' · ')));return row;});
      }
    }else{
      label('המעקב שלי','עדכונים בביקור הבא בדפדפן הזה. נשמרים רק בחירות המעקב וסימוני הקריאה.');
      const items=saved.entries();
      if(!items.length)feed.append(node('p','בחרו מעקב בפרויקט, בנושא או באזור שמעניין אתכם.','rh-empty'));
      for(const [key] of items){
        const id=key.slice(key.indexOf(':')+1), isArea=key.startsWith('area:');
        const project=key.startsWith('project:')&&issues.find(i=>i.id===id);
        if(project){feed.append(projectView(project));continue;}
        const zone=isArea&&zones().get(id);
        const name=zone?.label||index.labels.get(id);
        const entries=zone?zoneRows(zone):rows.filter(r=>index.byRecord.get(r.id)?.includes(id));
        const card=node('article','','rh-project');
        card.append(saveControl(key,revision(entries),name||'פריט'),node('strong',name||'הפריט אינו זמין כעת'));
        if(name&&saved.changed(key,revision(entries)))card.append(button('הרשימה השתנתה • סימון כנקרא',()=>{
          if(saved.save(key,revision(entries)))render();
        },'rh-changed'));
        if(name)card.append(...entries.slice(0,3).map(rowView),button('לכל ההחלטות',()=>choose(isArea?'area':'recent',id)));
        feed.append(card);
      }
    }
  }
  function openSearch(address){
    if(!search.value.trim())return search.focus();
    if(!collection)return;
    navigate(route(),{query:search.value.trim(),address});
  }
  let timer;
  search.oninput=()=>{
    clearTimeout(timer);
    if(tab==='area')return;
    timer=setTimeout(()=>{term=search.value.trim();pageSize=12;render();},240);
  };
  get('form').onsubmit=e=>{
    e.preventDefault();clearTimeout(timer);
    term=search.value.trim();
    if(!term)return search.focus();
    if(tab==='area')return openSearch(true);
    if(tab!=='projects'&&/^[\p{L} .״׳'-]+ \d{1,3}[\p{L}]?$/u.test(term)&&collection){
      const {hits,decisionOnly}=readerSearch(rows)(term);
      if(!decisionOnly&&!hits[0]?.exact&&!hits[0]?.numberRank)return openSearch(true);
    }
    render();
  };
  for(const b of home.querySelectorAll('[data-tab]'))b.onclick=()=>choose(b.dataset.tab);
  city.onchange=()=>{
    current=city.value;saved=subscriptions(current);geo=null;geoCity='';
    history.replaceState(null,'','?'+new URLSearchParams({municipality:current}));
    arrange();choose('recent');
  };
  note.textContent='טוענים החלטות…';
  try{
    const [published,menu]=await Promise.all([fetch('/api/presentation?research=1&progress_preview=1').then(r=>r.json()),
      fetch('/municipality-menu.json').then(r=>r.json()).catch(()=>({}))]);
    collection=published;
    const cities=collection.municipalities.filter(c=>c.episode_count||collection.episodes.some(r=>r.municipality_id===c.id));
    for(const c of cities)city.add(new Option(menu.municipalities?.[c.id]?.name_he||collection.hebrew_presentation?.municipalities?.[c.id]||c.name,c.id));
    if(!cities.some(c=>c.id===current))current=cities[0]?.id||current;
    city.value=current;saved=subscriptions(current);
    arrange();
    const prior=history.state?.feed;
    if(prior&&[...home.querySelectorAll('[data-tab]')].some(b=>b.dataset.tab===prior.tab)){
      tab=prior.tab;filter=prior.filter;pageSize=prior.pageSize;
      search.placeholder=tab==='area'?'כתובת, רחוב או מקום':tab==='projects'?'חיפוש פרויקט או מקום':search.placeholder;
    }
    await render();
    if(prior)home.scrollTop=prior.top;
    window.addEventListener('pageshow',e=>{if(e.persisted){saved=subscriptions(current);render();}});
    window.addEventListener('storage',e=>{
      if(e.key==='reader.follows.v1.'+current&&!home.hidden){saved=subscriptions(current);render();}
    });
  }catch{
    note.replaceChildren('רשימת ההחלטות לא נטענה. ',button('טעינה מחדש',()=>location.reload()));
  }
}
