import {cityQuestions,insightUrl,insightRevision,sourceUrl} from './city-questions.js?v=4';
import {withDateContext} from './decision-history.js?v=1';
import {bindContent,identity,indexChanges,residentContent} from './decision-changes.js?v=1';
import {coverageDetails,reviewedMenu,reviewedLabel,reviewedTitle,decisionZones,questionTopics, readerSearch, readerQuestion, readerMaps, subscriptions, followLabel, followNotice, projectUpdates, projectEvidence, projectFilters, hasNumbers, laterDocument, dateLabel, namedProject, featuredProjects, projectMilestone, decisionIndex,reviewedDecisions,questionInterest,trackQuestionChoice} from './question-header.js?v=27';
import {financeIndex,financeMatches} from './finance.js?v=1';
import {normalize} from './menu-search.js?v=5';
import {dutyIndex,renderDirectory} from './public-duties.js?v=2';
import {names as publicNames,team} from './duty-records.js?v=2';

const answerMenu=reviewedMenu(document);
const frame = document.querySelector('iframe');
// A zoomed parent can give the embedded dashboard a layout viewport
// wider than its visible area. Lay it out at the available CSS size and
// apply the same magnification once, after layout. Leave pinch zoom native.
function fitDashboard(){
  const scale = Number(getComputedStyle(document.documentElement).zoom);
  document.documentElement.classList.toggle('reader-magnified', scale > 1);
  document.documentElement.classList.toggle('reader-narrow', document.body.clientWidth <= 300);
  if(scale > 1) document.documentElement.style.setProperty('--reader-scale', scale);
  else document.documentElement.style.removeProperty('--reader-scale');
}
// Keep the frame's compensation in the same layout as a change of root
// zoom. A loaded WebKit frame can retain the intermediate doubled scale.
new MutationObserver(() => {
  const root = document.documentElement;
  if (Number(getComputedStyle(root).zoom) !== Number(root.style.getPropertyValue('--reader-scale') || 1))
    fitDashboard();
}).observe(document.documentElement, {attributes:true, attributeFilter:['style']});
new ResizeObserver(fitDashboard).observe(document.documentElement);
fitDashboard();
const dashboardPath = '/municipalities/ask';
const headerMenuAliases = {renters:'resident-questions', neighborhoods:'resident-questions', topics:'council-questions'};
const defaultCity = 'municipality-katzrin';
const defaultRecord = 'intake-kz-daliyot-head-acceptance';
// Cross-collection links are supplied only by the local development servers.
// Navigate the entire page so the two collections never share an index or map.
const archive=document.querySelector('meta[name="reader-archive"]');
const liveArchive=document.querySelector('meta[name="reader-live-archive"]');
const {reviewed={},documents={}}=archive?JSON.parse(archive.content):{};
const initial=new URL(location.href);
// The local archive serves the other municipalities. Old bookmarks for
// this town belong to the same Reader as the municipality picker.
if(liveArchive&&(initial.searchParams.get('municipality')||defaultCity)===defaultCity){
  location.replace('http://127.0.0.1:31990/'+initial.search+initial.hash);
}
const localEntry=initial.searchParams.get('mode')==='local';
if(localEntry)window.readerMapProvider='local';
let openDocuments=liveArchive&&initial.searchParams.get('documents')==='live';
if(openDocuments){
  // Consume this one-shot instruction before passing the URL to the dashboard.
  initial.searchParams.delete('documents');
  history.replaceState(history.state,'',initial);
}
function connectCityPicker(select,current){
  if(!select||(!archive&&!liveArchive)||select.dataset.connectedReader)return;
  select.dataset.connectedReader='true';
  if(archive){
    for(const [name,choices] of [['רשויות נוספות · החלטות',reviewed],['רשויות נוספות · ארכיון',documents]]){
      const group=select.ownerDocument.createElement('optgroup');
      group.label=name;
      for(const [id,label] of Object.entries(choices).sort((a,b)=>a[1].localeCompare(b[1],'he')))
        group.append(new Option(label,id));
      select.append(group);
    }
  }
  select.addEventListener('change',event=>{
    const target=select.value;
    const openArchive=Object.hasOwn(documents,target);
    if(!openArchive&&!Object.hasOwn(reviewed,target)&&!(liveArchive&&target===defaultCity))return;
    event.stopImmediatePropagation();
    select.value=current(); // Back should restore the city actually on screen.
    const origin=archive?'http://127.0.0.1:31981':'http://127.0.0.1:31986';
    const query=new URLSearchParams({municipality:target});
    if(openArchive)query.set('view','records');
    location.assign(origin+'/progress-timeline/?'+query);
  },true);
}
let home=document.getElementById('reader-home');
const editorial=liveArchive?null:residentContent();
let requested, moduleReady, pendingSearch, resumeHome, restoreSection, pendingPlace;
async function readCatalogue(){
  // Retry only this read-only request. A failed attempt must never replay
  // navigation, an account action or an AI submission.
  for(let attempt=0;attempt<2;attempt++){
    try{
      const response=await fetch('./reviewed.json',{cache:'no-cache',signal:AbortSignal.timeout(22000)});
      if(response.ok){
        const raw=await response.json();
        const data=withDateContext(window.localKatzrin?await window.localKatzrin.merge(raw):raw);
        bindContent(data,await editorial,identity(response));
        return data;
      }
      if(![502,503,504].includes(response.status))return null;
    }catch(error){
      if(!['TypeError','TimeoutError','AbortError'].includes(error.name))throw error;
    }
    if(!attempt)await new Promise(resolve=>setTimeout(resolve,1000));
  }
  return null;
}
function catalogue(){
  if(!requested)requested=readCatalogue().catch(()=>null).then(data=>{
    if(!data)requested=null;
    return data;
  });
  return requested;
}
// Keep the home controls and their handlers in the same versioned module.
// A running Reader can still have an earlier entry page cached in memory.
function homeSection(url=location){
  const section=new URLSearchParams(url.search).get('section');
  if(section==='officials'||section==='finance'||section==='saved')return {tab:section,filter:''};
  const browse=/^(topics|directory|decisions)(?:-([a-z0-9_-]+))?$/.exec(section);
  if(browse)return {tab:{topics:'topics',directory:'projects',decisions:'recent'}[browse[1]],filter:browse[2]||''};
  const match=/^insights(?:-([a-z0-9-]+))?$/.exec(section);
  return match?{tab:'insights',filter:match[1]||''}:null;
}
function isHome(url=location){
  const query=new URLSearchParams(url.search);
  return (!url.hash||['#rh-query','#page-content'].includes(url.hash))&&
    [...query].every(([k,v])=>['municipality','research'].includes(k)||(k==='mode'&&v==='local')||
      (k==='section'&&homeSection(url)!==null));
}
let attached, surface, expected = '';
const main=frame.parentElement;
let preparedCity, pendingRoute, readyTimer, geographySettled, styled;
const welcome=document.getElementById('reader-welcome');
const dismiss=()=>{
  if(!welcome)return;
  welcome.hidden=true;
  welcome.querySelector('.r-initial')?.remove();
};
function retry(){
  if(main.inert){
    preparedCity=null;
    if(!pendingRoute)return; // Background failure must not cover the feed.
    // The prepared frame was loading the city's default record. If it arrives
    // late it must not overwrite the chosen URL or dismiss the retry screen.
    pendingRoute=attached=surface=null;
    frame.remove();
    main.append(frame);
    showDashboard();
  }
  welcome.hidden=false;
  welcome.querySelector('span').textContent='הטעינה לא הושלמה. אפשר לנסות שוב או לחזור לדף הבית.';
  welcome.querySelector('progress').hidden=true;
  if(welcome.querySelector('button'))return;
  window.municipalDiagnostic?.('download');
  const again=document.createElement('button');
  again.textContent='ניסיון נוסף';again.onclick=()=>location.reload();welcome.append(again);
}
function dashboardReady(){
  if(attached!==frame.contentDocument||!surface)return;
  const dashboard=attached.getElementById('rag-dashboard');
  if(!dashboard.dataset.readerReady||!styled)return;
  connectCityPicker(attached.getElementById('narrative-municipality'),()=>params().get('municipality'));
  if(main.inert&&pendingRoute){
    // These answers live in the city's geography catalogue. Never show
    // the default decision while the requested answer is still arriving.
    if(!geographySettled&&/^#(map-question|renter-question)=/.test(location.hash))return;
    // Apply the underlying record first. The timeline otherwise interprets
    // the new fragment as belonging to the previously selected record.
    const changed=key(attached.location.search)!==key(pendingRoute);
    if(changed||dashboard.hasAttribute('data-city-results'))dashboard.applySearchRoute(pendingRoute);
    if(changed||pendingRoute.has('record'))surface.syncRoute();
    pendingRoute=null;
    surface.restoreLocation();
    showDashboard();
    syncAddress(attached.location.search);
    document.title=attached.title;
    frame.contentWindow.dispatchEvent(new frame.contentWindow.Event('reader-activated'));
  }
  clearTimeout(readyTimer);
  if(main.inert)return;
  dismiss();
  if(openDocuments){
    openDocuments=false;
    dashboard.readerArchive();
  }
  if(pendingSearch){
    const {query,address,choice}=pendingSearch;
    pendingSearch=null;
    dashboard.layoutSearch.openReaderQuery(query,address,choice);
  }
}
window.addEventListener('reader-ready',dashboardReady);
document.querySelector('.skip-link').addEventListener('click',event=>{
  // A focus destination isn't a detail route, including during preload.
  event.preventDefault();
  if(home && !home.hidden){
    const query=document.getElementById('rh-query');
    if(query && !query.disabled)query.focus();
    else {home.tabIndex=-1;home.focus();}
    return;
  }
  const doc=frame.contentDocument;
  const search=doc?.querySelector('#ask-question');
  if(search && (hasCityResults() || doc.querySelector('#municipal-search-dropdown:not([hidden])'))){
    search.focus();
    doc.getElementById('rag-dashboard').layoutSearch.resumeReaderQuery();
    return;
  }
  const action=doc?.querySelector('.narrativeSkip');
  if(action)action.click();else main.focus();
});
let returningTo;
const waiting = new WeakSet();

function params() {
  const result = new URLSearchParams(location.search);
  if(result.get('mode')==='local')result.delete('mode');
  if (!result.get('municipality')) result.set('municipality',defaultCity);
  if (result.get('municipality') === defaultCity && [...result.keys()].every(key => ['research','municipality'].includes(key))) {
    result.set('view','records');
    result.set('record',defaultRecord);
    result.set('scope','record:'+defaultRecord);
    result.set('event','record-'+defaultRecord);
  }
  result.set('research', '1');
  return dashboardQuery(result);
}
// The embedded dashboard uses record as the owner of a related list and
// event as its highlight. Public links name the decision the reader sees.
function dashboardQuery(query) {
  const detail = readDetail();
  const current = detail.get('related-view');
  const scope = query.get('scope');
  if (current && current === query.get('record') && scope?.startsWith('record:') &&
      query.get('event') === 'record-'+current) {
    query.set('record',scope.slice(7));
  }
  return query;
}
function key(query) {
  const p = new URLSearchParams(query);
  p.delete('progress_preview');
  p.sort();
  return p.toString();
}
function showDashboard(){
  if(home){
    home.hidden=true;
    home.inert=false;
    home.removeAttribute('aria-busy');
    document.querySelector('.skip-link').href='#page-content';
  }
  main.inert=false;
  main.hidden=false;
  preparedCity=null;
}
function prepareDashboard(city){
  if(home.hidden||!isHome())return;
  // Use the same city-wide route as the search form. No question is sent
  // until the resident submits it, even when returning with Back.
  preparedCity=city;
  main.inert=true;
  main.hidden=false;
  // A normal Back can keep the mounted Reader. Start clean if a separate
  // search, map or overlay was left open, or the municipality changed.
  if(surface&&attached===frame.contentDocument&&attached.getElementById('narrative-municipality').value===city&&
      !attached.querySelector('body.map-expanded,dialog[open]:not(#pt-dialog),:popover-open')&&
      (!attached.getElementById('ask-question').value||hasCityResults())){
    surface.restore();
    return;
  }
  loadDashboard(new URLSearchParams({municipality:city,view:'records',research:'1'}));
}
function openDashboard() {
  const p=params();
  if(main.inert&&preparedCity===p.get('municipality')){
    // A click during startup joins the in-flight preparation, including
    // Forward navigation. Leave the feed visible until the route is ready.
    pendingRoute=p;
    home.inert=true;
    home.setAttribute('aria-busy','true');
    clearTimeout(readyTimer);
    readyTimer=setTimeout(retry,25000);
    dashboardReady();
    return;
  }
  showDashboard();
  welcome.hidden=false;
  loadDashboard(p);
}
function loadDashboard(p){
  clearTimeout(readyTimer);
  if(welcome.querySelector('button')){
    welcome.querySelector('button').remove();
    welcome.querySelector('progress').hidden=false;
    welcome.querySelector('span').textContent='טוענים את ההחלטות והמקורות…';
  }
  geographySettled=styled=false;
  moduleReady=import('./timeline.js?v=119').catch(()=>null);
  catalogue();
  readyTimer=setTimeout(retry,25000);
  // Preserve the featured landing state across a reload of its resolved URL.
  const record = p.get('record');
  const featured = Boolean(record && (!new URLSearchParams(location.search).has('record') ||
    (!location.hash && history.state?.featuredRecord === record)));
  // The initial record in a prepared search was not selected by the user.
  frame.toggleAttribute('data-featured-entry', featured||main.inert);
  if (featured) history.replaceState({...history.state, featuredRecord:record}, '');
  expected = key(p);
  p.set('progress_preview','1');
  attached = surface = null;
  // A different destination must never expose the previous decision while
  // its replacement loads. Prepared destinations bypass this function.
  if(frame.contentDocument?.URL!=='about:blank'){
    frame.remove();
    main.append(frame);
  }
  frame.contentWindow.location.replace(dashboardPath + '?' + p);
}
function detailFragment(kind, id, centered, place) {
  if (!kind) return '';
  const preview = kind === 'stage-preview';
  const params = new URLSearchParams([[preview ? 'stage' : kind,id]]);
  if (preview) params.set('preview','1');
  if (centered) params.set('answer-layout','center');
  if (kind==='map-question'&&place) params.set('place',place);
  return params.toString();
}
function detailParents() {
  return history.state?.detailParents || [];
}
function closeNestedDetail() {
  const parent = detailParents().at(-1);
  if (!parent) {
    // Pop a detail opened inside the Reader. A shared URL has no opener
    // and must close in place, without taking the reader away from the site.
    if (!history.state?.backOnClose) {
      if(readDetail().has('service-question')&&!history.state?.questionMenuAnswer){
        const city=new URLSearchParams(location.search).get('municipality')||defaultCity;
        location.replace(location.pathname+'?'+new URLSearchParams({municipality:city}));
        return true;
      }
      return false;
    }
    history.back();
    return true;
  }
  if (!returningTo) {
    returningTo = parent;
    history.back();
  }
  return true;
}
function writeDetail(kind, id, replace = false, fromQuestionMenu = false, centered = false, parentView, place) {
  const url = new URL(location.href);
  url.hash = detailFragment(kind,id,centered,place);
  if(kind==='service-question'){
    url.search=new URLSearchParams({municipality:url.searchParams.get('municipality')||defaultCity,view:'records'});
  }else if(new URLSearchParams(location.hash.slice(1)).has('service-question')&&attached){
    url.search=attached.location.search;
    url.searchParams.delete('progress_preview');
  }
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
  const backOnClose = !replace && ['tracking','web','service-question','duties','official','officials','finance'].includes(kind);
  const state = fromQuestionMenu || parents.length ? {questionMenuAnswer:fromQuestionMenu,detailParents:parents}
    : backOnClose ? {backOnClose:true,fromDecision:kind==='tracking'} : null;
  if (location.href !== url.href) history[replace ? 'replaceState' : 'pushState'](state, '', url);
  else if (fromQuestionMenu !== previousMenuAnswer) history.replaceState(state,'',url);
  if (kind === 'selected-view') surface?.restoreLocation();
  else surface?.restore();
}
function readDetail() {
  if(pendingRoute)return new URLSearchParams();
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
  doc.addEventListener('reader-results',()=>{
    if(doc!==attached||main.inert)return;
    // Only mark the history entry. Never persist the question or replay a search.
    const active=hasCityResults();
    if(active||history.state?.readerResults){
      history.replaceState({...history.state,readerResults:active},'');
    }
    syncAddress(doc.location.search);
    document.title=active?resultsTitle:doc.title;
  });
  const css = doc.createElement('link');
  css.rel = 'stylesheet';
  css.href = '/progress-timeline/timeline.css?v=48';
  // A slow stylesheet must not expose an unfinished layout on first click.
  css.onload=()=>{
    if(attached!==doc)return;
    styled=true;
    dashboardReady();
  };
  css.onerror=()=>{if(attached===doc)retry();};
  // Insert before Reader styles once. Re-appending an active link triggers
  // another transfer and can remove the layout if that transfer fails.
  const styles=doc.querySelector('link[href^="/reader.css"]');
  doc.head.insertBefore(css,styles||null);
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
  const dashboard = doc.getElementById('rag-dashboard');
  // Keep live answer nodes in this frame only. A history entry carries
  // an opaque key, never the query, passages or a request to submit again.
  const searches=new Map();
  dashboard.rememberReaderResults=restore=>{
    const id=crypto.randomUUID();
    searches.set(id,restore);
    if(searches.size>6)searches.delete(searches.keys().next().value);
    history.replaceState({...history.state,readerSearch:id},'');
  };
  dashboard.restoreReaderResults=id=>searches.get(id)?.();
  function navigate(query, hash = '', fromSearch = false, replace = false) {
    if (!dashboard.applySearchRoute || dashboard.dataset.loaded !== 'true') return false;
    const next = new URL(location.href);
    next.search = query.toString();
    next.searchParams.delete('progress_preview');
    next.hash = hash;
    const route = dashboardQuery(new URLSearchParams(next.search));
    if (replace && next.href === location.href && key(route) === key(doc.location.search)) return false;
    const backToAnswer=!replace && readDetail().has('question') && next.hash.startsWith('#tracking=');
    if (next.href !== location.href) history[replace ? 'replaceState' : 'pushState'](backToAnswer?{backOnClose:true}:null, '', next);
    if (fromSearch || key(route) !== key(doc.location.search)) {
      dashboard.applySearchRoute(route, {fromSearch});
      surface.syncRoute();
    } else surface.restoreLocation();
    return true;
  }
  dashboard.navigateSearchResult = query => navigate(query, '', true);
  dashboard.navigatePreviousItem = query => navigate(query, detailFragment('selected-view', query.get('record')), true);
  surface = components.mountTimeline(doc, data, {
    detail: readDetail,
    navigateRecord(query, kind, replace = false) {
      return navigate(query, detailFragment(kind,query.get('record')), false, replace);
    },
    onGeographySettled(){
      if(attached!==doc)return;
      geographySettled=true;
      if(pendingRoute)dashboardReady();
    },
    takePlaceLayers(city,question,place){
      if(pendingPlace?.city!==city||pendingPlace.question!==question||pendingPlace.place!==place)return;
      const {layers}=pendingPlace;
      pendingPlace=null;
      return layers;
    },
    detailParents,
    closeNestedDetail,
    fromDecision: () => Boolean(history.state?.fromDecision),
    open: writeDetail,
    fromQuestionMenu: () => Boolean(history.state?.questionMenuAnswer),
    href: (query, kind, id, centered = false, place) => {
      const url = new URL(location.pathname, location.origin);
      const publicQuery = new URLSearchParams(query);
      publicQuery.delete('progress_preview');
      url.search = publicQuery.toString();
      if (kind) url.hash = detailFragment(kind,id,centered,place);
      return url.href;
    }
  });
  // Dialog and timeline controls can handle clicks themselves. Any remaining
  // link to this timeline uses its bookmark without replacing either document.
  doc.addEventListener('click', event => {
    if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest?.('a[href]');
    if (!link || link.hasAttribute('download')) return;
    const url = new URL(link.href);
    // The homepage belongs to this outer page. Sending its URL to the
    // embedded dashboard instead would select a default decision.
    if (url.origin !== location.origin || url.pathname !== location.pathname || isHome(url)) return;
    // The map's generic source popup opens publications in a separate tab.
    // Follow Reader marker links in this view so a related map can retain
    // the reader's choices. Modified clicks still open the original URL.
    const marker=link.closest('#protocol-map-object');
    const detail=new URLSearchParams(url.hash.slice(1));
    if(marker&&detail.has('map-question')&&detail.has('place')){
      event.preventDefault();
      marker.close();
      writeDetail('map-question',detail.get('map-question'),false,false,false,null,detail.get('place'));
      return;
    }
    if(link.target&&!['_self','_top'].includes(link.target)&&!(marker&&url.searchParams.has('record')))return;
    if (!navigate(url.searchParams, url.hash)) return;
    marker?.close();
    event.preventDefault();
    const record = url.searchParams.get('record');
    if (record && !url.searchParams.has('answer') &&
        (!url.hash || detail.get('selected-view') === record || detail.get('progress') === record)) {
      surface.revealRecord(record, detail.get('progress') === record);
    }
  });
  surface.restoreLocation();
  // A dashboard with no selected municipality can be ready before its
  // timeline has mounted. Finish the handoff once both are available.
  if(dashboard.dataset.readerReady)dashboardReady();
}
window.addEventListener('reader-controls-ready', attach);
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
  if(!main.inert&&!isHome())syncAddress(route.search);
  attach();
  surface?.refresh();
});
function syncAddress(search){
  // The native page owns its query. The separate page owns its pathname
  // and only the fragment used to bookmark a research detail.
  const next = new URL(location.href);
  next.search = search;
  next.searchParams.delete('progress_preview');
  const related = readDetail().get('related-view');
  if (related && next.searchParams.get('event') === 'record-'+related) next.searchParams.set('record',related);
  // A city-wide question or financial source has no selected decision. Don't promote the
  // dashboard's background record to a public bookmark or history entry.
  const original = new URLSearchParams(location.search);
  const [kind] = readDetail().keys();
  const cityQuestion = kind && (kind === 'question' || kind.endsWith('-question') || kind === 'finance') &&
    original.get('view') === 'records' && !original.has('record') && !original.has('scope');
  if(kind==='service-question'||cityQuestion||
     attached?.getElementById('rag-dashboard')?.hasAttribute('data-city-results')){
    next.search=new URLSearchParams({municipality:next.searchParams.get('municipality')||defaultCity,view:'records'});
  }
  // The archive picker changes cities inside the mounted dashboard. Keep
  // the previous municipality reachable when the frame replaces its URL.
  if(liveArchive && original.has('municipality') && next.searchParams.has('municipality') &&
      original.get('municipality')!==next.searchParams.get('municipality')){
    history.pushState(null,'',next);
  }else if (next.href !== location.href) history.replaceState(history.state, '', next);
}
const resultsTitle='תוצאות החיפוש · הרשות שלי';
function hasCityResults(){
  return attached===frame.contentDocument&&attached?.getElementById('rag-dashboard')?.hasAttribute('data-city-results');
}
function resetResultsEntry(){
  const municipality=new URLSearchParams(location.search).get('municipality')||defaultCity;
  history.replaceState(null,'','?'+new URLSearchParams({municipality}));
}
window.addEventListener('popstate', () => {
  const saved=history.state?.readerSearch;
  const board=frame.contentDocument?.getElementById('rag-dashboard');
  if(saved && board?.restoreReaderResults && surface){
    const query=params();
    if(key(attached.location.search)!==key(query)) {
      board.applySearchRoute(query);
      surface.syncRoute();
    }
    showDashboard();
    dismiss();
    surface.restore();
    if(board.restoreReaderResults(saved))return;
  }
  if(history.state?.readerResults){
    // Forward can reuse the mounted results. After a record selection or a
    // reload the in-memory answer is gone, so return to the search form.
    if(hasCityResults()){
      showDashboard();
      dismiss();
      document.title=resultsTitle;
      attached.getElementById('rag-dashboard').layoutSearch.resumeReaderQuery();
      return;
    }
    resetResultsEntry();
  }
  if(isHome()){
    if(home&&!home.hidden&&!home.inert&&restoreSection?.())return;
    if(!resumeHome){location.reload();return;}
    returningTo=pendingSearch=pendingRoute=pendingPlace=null;
    resumeHome();
    return;
  }
  if(home && !home.hidden){openDashboard();return;}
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
  surface?.restoreLocation(parentView);
});
window.addEventListener('hashchange', () => { if(!main.inert && !isHome())surface?.restore(); });
// Start with the header menus closed, including when the URL was copied
// while a menu was open. Answer and evidence links still open their detail.
const [initialDetail] = new URLSearchParams(location.hash.slice(1)).keys();
if (initialDetail === 'resident-questions' || initialDetail === 'council-questions' ||
    Object.hasOwn(headerMenuAliases,initialDetail)) writeDetail('','',true);
if(history.state?.readerResults)resetResultsEntry();
if(isHome())startHome();
else openDashboard();

// Prepare the Reader behind the feed without waiting for a click.
async function startHome(){
  if(!home){
    // Static markup only. Published data is inserted as text below.
    frame.parentElement.insertAdjacentHTML('beforebegin',`<section id="reader-home" hidden aria-label="דף הבית">
    <header class="rh-head">
      <a href="/progress-timeline/" class="rh-brand"><img width="35" height="35" src="/mark.svg" alt="">הרשות שלי</a>
      <select aria-label="בחירת רשות" id="rh-city"></select>
      <button id="rh-saved" type="button" data-tab="saved">♡ המעקב שלי</button>
    </header>
    <div class="rh-inner">
      <div class="rh-hero">
        <svg class="rh-town" viewBox="0 0 370 140" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-width="2" aria-hidden="true">
          <circle cx="100" cy="56" r="39" fill="#f9d89e" stroke="none"/>
          <path d="M0 80Q60 35 118 79T246 67T370 78V140H0Z" fill="#d9d5fb" stroke="none"/>
          <path d="M12 121H357M37 121V78L71 51L105 78V121M48 83H61V98H48ZM78 83H90V121H78ZM104 121V65H138V121M139 121V48H227V121M130 48L183 19L236 48ZM158 57V110M174 57V110M192 57V110M208 57V110M147 111H220M229 121V81L257 60L287 81V121M240 90H252V106H240ZM264 90H276V106H264ZM318 121V73M304 86Q283 86 307 46Q320 13 333 48Q355 87 332 87Z"/>
          <path d="M8 130H105M123 130H277M291 130H348" opacity=".42"/>
        </svg>
        <p id="rh-eyebrow">החלטות הרשות והמקורות שלהן</p>
        <h1 id="rh-title">מה קורה ברשות שלי?</h1>
        <form id="rh-form" role="search">
          <input id="rh-query" maxlength="500" type="search" autocomplete="off" placeholder="חיפוש שאלה, כתובת או החלטה" aria-label="חיפוש שאלה, כתובת או החלטה">
          <button type="submit">חיפוש</button>
        </form>
      </div>
      <nav class="rh-tabs" aria-label="אפשרויות עיון">
        <button data-tab="home" aria-label="חזרה לדף הבית" title="חזרה לדף הבית" hidden>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 10 12 3l9 7v10H15v-7H9v7H3Z"/></svg>
        </button>
        <button data-tab="area">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.7"/></svg>בסביבה שלי
        </button>
        <button data-tab="topics">
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>לפי נושא
        </button>
        <button data-tab="finance" hidden>
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="5" width="20" height="14" rx="3"/><circle cx="12" cy="12" r="3.3"/><path d="M5 12h.4m13.2 0h.4"/></svg>כסף ומימון
        </button>
        <button data-tab="insights" hidden>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3v18h18M7 16l4-5 4 2 6-8M16 5h5v5"/></svg>התמונה הרחבה
        </button>
        <button data-tab="officials" hidden>
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="7.5" r="3.5"/><path d="M2 20v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2M16 4a3.5 3.5 0 0 1 0 7m2 2a5 5 0 0 1 4 5v2"/></svg>מי במועצה
        </button>
      </nav>
      <button id="rh-updates" hidden></button>
      <div id="rh-feedback" role="status"></div>
      <div id="rh-content"></div>
    </div>
  </section>`);
    home=document.getElementById('reader-home');
    if(liveArchive)home.querySelector('.rh-brand').href='http://127.0.0.1:31986/progress-timeline/';
  }
  dismiss();
  frame.parentElement.hidden=true;
  home.hidden=false;
  window.localKatzrin?.mount()
  const get=id=>document.getElementById('rh-'+id);
  const search=get('query'), city=get('city'), feed=get('content'), note=get('feedback');
  // Wait for the municipality selection before accepting the first submit.
  search.disabled=get('form').querySelector('button').disabled=true;
  const skip=document.querySelector('.skip-link');
  skip.href='#rh-query';
  let tab='home', filter='', term='', sequence=0, pageSize=12;
  let data, collection, rows=[], issues=[], questions=[], insights=[], index, match, geo, geoCity, maps, evidence;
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
  const browseAnswers=button(reviewedLabel,()=>choose('reviewed'),'rh-reviewed');
  browseAnswers.hidden=true;
  get('form').after(browseAnswers);
  const teamTab=home.querySelector('[data-tab=officials]');
  const financeTab=home.querySelector('[data-tab=finance]');
  let funds=[];
  function setFinance(catalogueData){
    funds=financeIndex(catalogueData,collection,current);
    financeTab.hidden=!funds.length;
  }
  let directory;
  const nameForms=(index,key)=>[publicNames[key],index.roles.get(key)?.alias].filter(Boolean);
  function route(record,kind,id,place){
    const url=new URL(location.pathname,location.origin);
    const p=new URLSearchParams({municipality:current,view:'records'});
    if(record)for(const [k,v] of Object.entries({record,scope:'record:'+record,event:'record-'+record}))p.set(k,v);
    url.search=p;
    if(kind)url.hash=detailFragment(kind,id,false,place);
    return url.href;
  }
  function navigate(url,query,trigger=search){
    // Keep the actual list, expanded sections and typed input in this page only.
    cancelLookup();
    const top=home.scrollTop, title=document.title;
    resumeHome=()=>{
      dismiss();
      home.hidden=false;
      home.inert=false;
      home.removeAttribute('aria-busy');
      skip.href='#rh-query';
      document.title=title;
      const fresh=subscriptions(current);
      if(JSON.stringify(fresh.entries())!==JSON.stringify(saved.entries())){
        saved=fresh;
        render();
      }
      prepareDashboard(current);
      warmMap();
      home.scrollTop=top;
      (trigger.isConnected?trigger:search).focus({preventScroll:true});
    };
    pendingSearch=query;
    pendingPlace=trigger.placeLayers?.();
    history.replaceState({feed:{tab,filter,pageSize,top}},'');
    const detail=new URL(url).hash;
    history.pushState(detail?{backOnClose:true}:null,'',url);
    openDashboard();
  }
  function link(label,url,cls='rh-link'){
    const a=node('a',label,cls);a.href=url;
    a.onclick=e=>{
      if(e.button||e.ctrlKey||e.altKey||e.shiftKey||e.metaKey)return;
      e.preventDefault();navigate(url,undefined,a);
    };
    return a;
  }
  function projectMatches(){
    const overview=namedProject(issues,term,data.events,evidence);
    const query=normalize(term), words=query.split(' '), numbers=query.match(/\d+/g)||[];
    function matches(text){
      const name=normalize(text);
      return hasNumbers(name,numbers)&&words.every(w=>name.includes(w));
    }
    const hits=[];
    for(const issue of issues){
      const docs=evidence.get(issue.id)||[];
      if(filter&&filter!=='all'&&!docs.some(d=>d.sections.includes(filter)))continue;
      let rank=0;
      if(!query||issue===overview)rank=3;
      else if(matches(issue.title))rank=2;
      else if(matches([issue.title,issue.place,issue.affected,issue.status,issue.gap].join(' ')))rank=1;
      else if(!docs.some(({event})=>matches([event.heading,event.body].join(' '))))continue;
      hits.push({issue,rank});
    }
    return hits.sort((a,b)=>b.rank-a.rank).map(h=>h.issue);
  }
  // Restore the last filter on Back without putting typed text in a URL,
  // browser history or the follow store.
  let lastFilter;
  const browseSections={topics:'topics',projects:'directory',recent:'decisions',saved:'saved'};
  function choose(next,value='',prior,searchTerm=''){
    if(!prior&&(browseSections[next]||['insights','officials','finance'].includes(next)||homeSection())){
      const query=new URLSearchParams({municipality:current});
      if(next==='officials'||next==='finance')query.set('section',next);
      if(browseSections[next])query.set('section',browseSections[next]+(value?'-'+value:''));
      const url=next==='insights'?insightUrl(current,value):location.pathname+'?'+query;
      if(new URL(url,location.origin).href!==location.href){
        const filterId=term?sequence:0;
        if(filterId)lastFilter={filterId,term};
        history.replaceState({feed:{tab,filter,pageSize,top:home.scrollTop,filterId}},'');
        history.pushState({feed:{tab:next,filter:value,pageSize:12,top:0}},'',url);
      }
    }
    clearTimeout(timer);
    cancelLookup();
    tab=next;filter=value;pageSize=prior?.pageSize||12;
    term=prior?.filterId&&lastFilter?.filterId===prior.filterId?lastFilter.term:searchTerm;
    search.value=term;
    search.placeholder=next==='area'?'כתובת, רחוב או מקום':'חיפוש שאלה, כתובת או החלטה';
    home.scrollTop=0;
    render().then(()=>{
      if(prior)home.scrollTop=prior.top;
      else if(next==='topics'&&value&&tab===next&&filter===value&&home.clientWidth<760){
        // Keep the navigation in view and give the selected topic the rest of the screen.
        home.querySelector('.rh-tabs').scrollIntoView({block:'start'});
      }
      (areaPanel.inert?feed:areaPanel).querySelector('h2')?.focus({preventScroll:true});
    });
  }
  restoreSection=()=>{
    const section=homeSection();
    if((!browseSections[tab]&&!['insights','officials','finance'].includes(tab)&&!section)||!collection)return false;
    const prior=history.state?.feed||{};
    choose(section?.tab||prior.tab||'home',section?.filter??prior.filter??'',prior);
    return true;
  };
  function rowView(item){
    const box=node('article','','rh-row');
    const labels=(index.byRecord.get(item.id)||[]).map(k=>index.labels.get(k));
    box.append(node('small',[item.undatedLabel||item.date?.split('-').reverse().join('.'),...labels,item.type].filter(Boolean).join('  ·  ')),
      link(item.title,route(item.id)),node('p',item.summary));
    if(tab==='recent'||tab==='area')for(const entry of reviewedRows())
      if(entry.keys.has('decision:'+item.id)){
        box.className='rh-project';
        box.append(reviewedLink(entry,'משמעות ההחלטה לתושבים'));
      }
    return box;
  }
  function questionView(q,compact=false){
    const entry=guide?.entries.get(q.id);
    if(entry&&wording(q.title)===wording(entry.q.title))return reviewedLink(entry);
    const record=q.kind==='map-question'&&q.records?.length!==1?null:
      (q.records||[]).find(id=>rows.some(r=>r.id===id));
    const a=link(q.title,route(record,q.kind,q.id,q.place),'rh-question');
    if(compact)return a;
    const direct=index.direct(q);
    const context=index.context(q);
    const via=direct?'':index.related(q).length?' • לפי החלטה קשורה':context?' • '+context:'';
    a.prepend(node('small',(q.detail?.cross_topic_story?'בין נושאים':q.audience==='resident'?'שאלת תושב':'שאלה על החלטה')+via));
    return a;
  }
  const notice=node('div','','rh-notice');
  notice.setAttribute('role','status');
  home.append(notice);
  let noticeTimer;
  function saveControl(key,version,title){
    const active=saved.has(key),area=key.startsWith('area:');
    const insight=key.startsWith('insight:')||key.startsWith('finance:');
    const label=key.startsWith('topic:')?'+ מעקב אחר החלטות':insight?'+ מעקב':followLabel(false,area);
    const b=button(active?followLabel(true,area):label,()=>{
      const ok=saved.save(key,active?null:version);
      clearTimeout(noticeTimer);
      const message=insight?(active?'המעקב הוסר.':'נוסף למעקב שלי בדפדפן הזה.'):followNotice(!active,area);
      notice.textContent=ok?message:'השמירה אינה זמינה בדפדפן הזה.';
      noticeTimer=setTimeout(()=>notice.textContent='',4000);
      if(ok)render();
    },'rh-follow');
    b.setAttribute('aria-pressed',String(active));
    b.setAttribute('aria-label',(active?'הסרת מעקב אחר ':'מעקב אחר ')+title);
    return b;
  }
  function insightLink(text,id,cls){
    const a=node('a',text,cls);
    a.href=insightUrl(current,id);
    a.onclick=e=>{
      if(e.button||e.ctrlKey||e.altKey||e.shiftKey||e.metaKey)return;
      e.preventDefault();choose('insights',id);
    };
    return a;
  }
  function insightActions(entry){
    return followActions(entry,'insight:'+entry.id,insightRevision(entry));
  }
  function followActions(entry,key,version){
    const actions=node('div','','rh-insight-actions');
    actions.append(saveControl(key,version,entry.title));
    if(saved.changed(key,version)){
      actions.append(button('יש עדכון · סימון כנקרא',()=>{
        if(saved.save(key,version))render();
        else notice.textContent='השמירה אינה זמינה בדפדפן הזה.';
      },'rh-changed'));
    }
    return actions;
  }
  function insightCard(entry){
    const card=node('article','','rh-insight-card');
    const title=node('h3');
    title.append(insightLink(entry.title,entry.id));
    const actions=insightActions(entry);
    actions.prepend(insightLink(entry.eventDate?'לשלבים ולמקורות':'להסבר ולמקורות',entry.id,'rh-insight-more'));
    card.append(node('small',entry.topic+' · '+(entry.eventDate||'נבדק ב־'+entry.reviewed)),title,node('p',entry.answer),actions);
    return card;
  }
  function insightMatches(){
    if(!term)return insights;
    const words=normalize(term).split(' ').filter(Boolean);
    if(!words.length)return [];
    return insights.filter(entry=>{
      const name=normalize([entry.topic,entry.title,entry.answer,entry.eventDate,...entry.sections.map(s=>s.title)].join(' '));
      return words.every(w=>name.includes(w));
    });
  }
  function evidenceLink(text,url){
    const a=node('a',text,'rh-evidence-link');
    a.href=url;a.target='_blank';a.rel='noopener noreferrer';
    return a;
  }
  function insightBlock(block){
    const section=node('section','','rh-insight-part');
    section.append(node('h3',block.title));
    if(block.columns){
      const table=node('table');
      table.setAttribute('aria-label',block.title);
      const head=table.createTHead().insertRow();
      for(const col of block.columns){
        const th=node('th',col);th.scope='col';head.append(th);
      }
      const body=table.createTBody();
      for(const values of block.rows){
        const row=body.insertRow();
        values.forEach((value,i)=>{
          const cell=node(i?'td':'th');
          if(!i)cell.scope='row';
          const num=node('bdi',value);num.dir=/[א-ת]/.test(value)?'rtl':'ltr';
          cell.append(num);row.append(cell);
        });
      }
      const wrap=node('div','','rh-comparison');
      wrap.append(table);section.append(wrap);
    }
    section.append(node('p',block.note||block.text));
    const references=node('div','','rh-insight-sources');
    references.append(node('small','מקורות'));
    for(const source of block.sources)references.append(evidenceLink(source[0],sourceUrl(data,source)));
    section.append(references);
    return section;
  }
  const trendTitle='מגמות ושינויים',eventTitle='אירועים מרכזיים';
  function showInsights(){
    const entry=filter&&!term&&insights.find(item=>item.id===filter);
    if(!entry){
      const events=filter==='events'||filter.startsWith('event-');
      const description=events?'מה קרה, אילו החלטות התקבלו ומה כבר בוצע בקצרין':'מה השתנה לאורך השנים ואיך קצרין משתווה לשאר הארץ';
      label('התמונה הרחבה',term?'תוצאות חיפוש במגמות ובאירועים':description);
      if(filter&&filter!=='events'&&!term)note.textContent='הסקירה המבוקשת אינה זמינה במהדורה הזו.';
      const views=node('nav','','rh-insight-views');
      views.setAttribute('aria-label','תצוגות בתמונה הרחבה');
      const trendsLink=insightLink(trendTitle,''),eventsLink=insightLink(eventTitle,'events');
      if(!term)(events?eventsLink:trendsLink).setAttribute('aria-current','page');
      views.append(trendsLink,eventsLink);
      feed.append(views);
      const matches=insightMatches().filter(item=>term||Boolean(item.eventDate)===events);
      for(const isEvent of term?[events,!events]:[events]){
        const group=matches.filter(item=>Boolean(item.eventDate)===isEvent);
        if(!group.length)continue;
        if(term)feed.append(node('h3',isEvent?eventTitle:trendTitle));
        const grid=node('div','',isEvent?'rh-insight-grid rh-event-grid':'rh-insight-grid');
        grid.append(...group.map(insightCard));
        feed.append(grid);
      }
      if(!matches.length){
        feed.append(node('p',term?'לא נמצאו תוצאות. אפשר לנסות מילה אחרת.':'אין סקירות זמינות כאן במהדורה הזו.','rh-empty'));
      }
      return;
    }
    document.title=entry.title+' · '+city.selectedOptions[0].textContent;
    const article=node('article','','rh-insight');
    const lead=node('header','','rh-insight-lead');
    const back=entry.eventDate?insightLink('לכל האירועים המרכזיים','events','rh-insight-return'):insightLink('לכל המגמות והשינויים','','rh-insight-return');
    lead.append(back,node('small',[entry.topic,entry.eventDate,'נבדק ב־'+entry.reviewed].filter(Boolean).join(' · ')));
    label(entry.title,'',lead);
    lead.append(node('p',entry.answer));
    if(entry.contact){
      const [name,url,phone]=entry.contact, contact=node('div','','rh-insight-contact');
      const call=node('a',phone);call.href='tel:'+phone;call.dir='ltr';
      contact.append(evidenceLink(name,url),call);lead.append(contact);
    }
    const actions=insightActions(entry);
    actions.append(node('small','עדכון יופיע במעקב שלי בדפדפן הזה רק אחרי שינוי שנבדק.'));
    lead.append(actions);
    const story=node('div','','rh-insight-story');
    if(entry.comparison)story.append(insightBlock(entry.comparison));
    story.append(...entry.sections.map(insightBlock));
    const gap=node('section','','rh-insight-gap');
    gap.append(node('h3',entry.nextTitle||'מה יכול לשנות את התשובה?'),node('p',entry.next));
    story.append(gap);
    const more=node('aside','','rh-insight-related');
    more.append(node('h3','על מה מבוססת הסקירה?'),node('p',entry.coverage),
      node('small','הניתוח נערך בעזרת בינה מלאכותית. אפשר לבדוק את הנתונים במסמכים המקוריים לצד כל הסבר.'));
    const history=node('details');
    history.append(node('summary','היסטוריית עדכונים'));
    for(const [date,change] of entry.history)history.append(node('p',date+' · '+change));
    more.append(history);
    const related=insights.filter(item=>entry.trends?.includes(item.id)||item.trends?.includes(entry.id));
    if(related.length){
      more.append(node('h3',entry.eventDate?trendTitle:eventTitle),node('small','להקשר ולהשוואה. אין להסיק מכך שהאירוע גרם לשינוי בנתונים.'));
      for(const item of related)more.append(insightLink(item.title,item.id,'rh-insight-related-link'));
    }
    more.append(node('h3','להמשך הקריאה'));
    for(const id of entry.questions){
      const q=data.questions.find(q=>q.city===current&&q.id===id);
      more.append(questionView({...q,kind:'question'},true));
    }
    const decisions=rows.filter(r=>entry.records.includes(r.id));
    if(decisions.length){
      const heading=node('h3','החלטות קשורות');
      more.append(heading);
      if(entry.eventDate){
        heading.tabIndex=-1;
        actions.prepend(button('להחלטות הקשורות',()=>{
          heading.focus({preventScroll:true});
          heading.scrollIntoView({block:'start'});
        },'rh-event-decisions'));
      }
      for(const row of decisions){
        const decision=link([row.undatedLabel||row.date.split('-').reverse().join('.'),row.title].filter(Boolean).join(' · '),route(row.id));
        if(entry.context?.[row.id])decision.append(node('small',entry.context[row.id]));
        more.append(decision);
      }
      const projects=issues.filter(i=>decisions.some(row=>row.issue===i.id));
      if(projects.length)more.append(node('h3','סקירות למעקב'));
      for(const project of projects){
        const row=decisions.find(r=>r.issue===project.id);
        more.append(link(project.title,route(row.id,'tracking',row.id),'rh-project-title'));
      }
    }
    article.append(lead,story,more);
    feed.append(article);
  }
  function projectHighlights(){
    const featured=featuredProjects(issues,data.records,questions,index,evidence,data.events);
    if(!featured.length)return false;
    const head=label('במוקד');
    head.classList.add('rh-feature-heading');
    const cards=node('div','','rh-featured');
    for(const {issue,related,milestone} of featured){
      const box=node('article','','rh-feature');
      const anchor=rows.find(r=>r.id===milestone.record&&r.issue===issue.id)||rows.find(r=>r.issue===issue.id);
      const title=node('h3');
      if(anchor)title.append(link(issue.title,route(anchor.id,'tracking',anchor.id),'rh-project-title'));
      else title.textContent=issue.title;
      const date=dateFormat.format(Date.parse(milestone.observed));
      const role=milestone.record?'החלטה':dateLabel(milestone.date_role);
      const source=link('',milestone.record?route(milestone.record):route(anchor?.id,'stage',milestone.id),'rh-milestone');
      source.append(node('small',[role,date].filter(Boolean).join(' · ')),node('span',milestone.heading));
      box.append(title,node('p',issue.status),source);
      const foot=node('div','','rh-feature-actions');
      foot.append(saveControl('project:'+issue.id,projectUpdates(data,issue),issue.title));
      // A question's citations establish a link to a record. They don't
      // establish ownership or allow us to merge individual permit statuses.
      const linked=rows.filter(r=>related.has(r.id)||r.issue===issue.id)
        .sort((a,b)=>(related.get(b.id)||0)-(related.get(a.id)||0));
      if(linked.length){
        const more=node('details','','rh-linked');
        more.append(node('summary','החלטות קשורות ('+linked.length+')'));
        more.ontoggle=()=>{
          if(!more.open||more.childElementCount>1)return;
          more.append(node('small','מהפרויקט ומהשאלות לתושבים שקשורות אליו'));
          list(linked,r=>link(r.title,route(r.id)),undefined,more);
        };
        foot.append(more);
      }
      box.append(foot);cards.append(box);
    }
    feed.append(cards);
    return true;
  }
  function financeUrl(item){
    return route(item.records[0]?.[0],'finance',item.id);
  }
  function financeLink(item){
    return link('כסף ומימון · '+item.title+' · '+item.amount+' · '+item.status,financeUrl(item),'rh-question rh-finance-hit');
  }
  function financeCard(item){
    const card=node('article','','rh-insight-card rh-finance');
    const meta=node('div','','rh-funding');
    meta.append(node('bdi',item.amount),node('span',item.status));
    const title=node('h3');
    title.append(link(item.title,financeUrl(item)));
    const actions=followActions(item,'finance:'+item.id,item.version);
    actions.prepend(link('לפירוט ולמקורות',financeUrl(item),'rh-insight-more'));
    card.append(meta,title,node('p',item.summary));
    if(item.refs.length)card.append(node('small',item.refs.join(' · ')));
    card.append(actions);
    return card;
  }
  // Only the account gateway supplies these entries. The city catalogue stays
  // intact, including older questions whose wording differs from a new one.
  let guide,alerts=[];
  const reviewedRows=()=>guide?[...guide.entries.values()]:[];
  const wording=text=>normalize(text).replace(/\?$/,'').trim();
  function reviewedLink(entry,why='',summary=false,step){
    const {p,q,v,windowInfo,check}=entry;
    const a=node('a',q.title,'rh-question');
    a.href=window.localKatzrin.question(q.id)+(step?'&step='+step:'');
    a.dataset.investigation=q.id;
    // Store only the selected public list, never a search, coordinates or draft.
    a.addEventListener('click',e=>{
      if(!e.button&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey)
        history.replaceState({...history.state,feed:{tab,filter,pageSize,top:home.scrollTop}},'');
    });
    const status=windowInfo&&({ended:'המועד חלף',disputed:'המועד לא אומת',unconfirmed:'נדרש בירור'}[windowInfo.status]);
    a.prepend(node('small',[p.label,why||'בדיקה במקורות',status].filter(Boolean).join(' · ')));
    if(summary)a.append(node('p',check?.summary||v.message||q.teaser||v.heading));
    return a;
  }
  function reviewedMatches(entry,query){
    if(!query)return true;
    const {p,q,v,check}=entry;
    const text=normalize([p.label,q.title,q.teaser,v.answer,v.effect,v.missing,check?.claim].join(' '));
    return hasNumbers(text,query.match(/\d+/g)||[])&&query.split(' ').every(w=>text.includes(w));
  }
  function reviewedUpdates(project,query,section){
    return reviewedRows().filter(entry=>(!project||entry.p.id===project)&&
      (!section||entry.sections.has(section))&&reviewedMatches(entry,query))
      .map(entry=>reviewedLink(entry));
  }
  function reviewedGroup(host,title,links,lens){
    if(!links.length)return;
    const box=node('div','','rh-list');
    if(lens){
      const head=label(title,'',host);
      const more=node('a','לכל הבדיקות','rh-all');
      more.href=window.localKatzrin.guide({lens});
      head.append(more);
    }else label(title,'',host);
    box.append(...links);
    host.append(box);
  }
  function areaQuestions(host,ids){
    if(!guide||!ids.size)return;
    const links=[],limits=new Set();
    for(const entry of reviewedRows()){
      const id=[...ids].find(key=>entry.locations.has(key)||entry.keys.has('area:'+key));
      if(!id)continue;
      const limit=entry.locations.get(id)||entry.p.map?.note;
      links.push(reviewedLink(entry,limit&&!limits.has(limit)?limit:'קשר מתועד לאזור'));
      limits.add(limit);
    }
    reviewedGroup(host,'מה כדאי לדעת באזור הזה?',links,'places');
  }
  function questionUpdates(){
    if(!alerts.length)return;
    label('מה השתנה מאז הביקור האחרון?');
    for(const n of alerts){
      const card=node('article','','rh-project');
      card.append(node('strong',n.heading),node('p',n.text));
      for(const id of n.match)card.append(reviewedLink(guide.entries.get(id),'לשינוי ולמקורות',false,n.steps?.[id]??n.step));
      card.append(button('סימון כנקרא',()=>{
        if(guide.seen(n.id))render();
        else note.textContent='לא ניתן לשמור את סימון הקריאה.';
      },'rh-changed'));
      feed.append(card);
    }
  }
  function watchedQuestion(id){
    const entry=guide.entries.get(id);
    const card=node('article','','rh-project');
    const remove=button('הסרה מהמעקב',()=>{
      if(guide.forget(id))render();
      else note.textContent='השמירה אינה זמינה בדפדפן הזה.';
    },'rh-follow');
    remove.setAttribute('aria-label','הסרה מהמעקב · '+entry.q.title);
    const title=reviewedLink(entry,'שאלה במעקב');
    title.className='rh-project-title';
    title.textContent=entry.q.title;
    const heading=node('strong');heading.append(title);
    card.append(remove,heading,node('p',entry.v.answer));
    if(entry.v.effect)card.append(node('p',entry.v.effect));
    if(entry.v.missing)card.append(node('small','עדיין לא ידוע · '+entry.v.missing));
    return card;
  }
  function projectView(i){
    const box=node('article','','rh-project');
    const latest=data.events[i.latest], key='project:'+i.id, version=projectUpdates(data,i);
    const anchor=rows.find(r=>r.id===latest?.record&&r.issue===i.id)||rows.find(r=>r.issue===i.id);
    const compact=(tab==='projects'||tab==='topics')&&!term;
    const heading=node('strong',i.title);
    if(anchor)heading.replaceChildren(link(i.title,route(anchor.id,'tracking',anchor.id),'rh-project-title'));
    box.append(saveControl(key,version,i.title),heading);
    if(saved.changed(key,version)){
      box.append(button('יש עדכון • סימון כנקרא',()=>{if(saved.save(key,version))render();},'rh-changed'));
    }
    if(i.status)box.append(node('p',i.status));
    for(const item of funds)if(item.projects.includes(i.id))box.append(financeLink(item));
    const docs=evidence.get(i.id)||[];
    const sections=new Set(docs.flatMap(item=>item.sections));
    if(sections.size)box.append(node('small',[...sections].map(k=>projectFilters.get(k)).join(' • '),'rh-kinds'));
    const extra=compact?node('details','','rh-project-extra'):box;
    if(compact)extra.append(node('summary','פרטים ומקורות'));
    // Label the underlying decision explicitly so it cannot be mistaken
    // for the current state of the entire project.
    const newer=laterDocument(docs,latest);
    const source=newer||latest;
    if(source&&(!anchor||source.record!==anchor.id)){
      const label=source.record?'שלב בנושא':dateLabel(source.date_role)||'מסמך בנושא';
      extra.append(link([label,source.display_date,source.heading].filter(Boolean).join(' · '),
        route(anchor?.id,'stage',source.id),'rh-source'));
    }
    if(anchor)extra.append(link(['החלטה קשורה',anchor.undatedLabel||anchor.date?.split('-').reverse().join('.'),anchor.title]
      .filter(Boolean).join(' · '),route(anchor.id),'rh-link'));
    if(i.gap)extra.append(node('p','עדיין פתוח • '+i.gap,'rh-gap'));
    const sources=questions.filter(q=>index.issueByQuestion.get(q.id)===i.id);
    if(sources.length){
      const more=node('details');more.append(node('summary','שאלות ומקורות ('+sources.length+')'));
      more.ontoggle=()=>{if(more.open&&more.childElementCount===1)more.append(...sources.map(q=>questionView(q,true)));};
      extra.append(more);
    }
    extra.append(...reviewedUpdates(i.id));
    if(compact && extra.childElementCount>1)box.append(extra);
    return box;
  }
  function list(items,view,empty='לא נמצאו תוצאות מתאימות.',host=feed){
    if(!items.length){host.append(node('p',empty,'rh-empty'));return;}
    const box=node('div','','rh-list');
    host.append(box);
    let limit=host===feed?pageSize:12;
    const more=button('הצגת עוד תוצאות',()=>{
      limit+=12;
      if(host===feed)pageSize=limit;
      show();
    },'rh-more');
    function show(){
      const offset=box.childElementCount;
      box.append(...items.slice(offset,limit).map(view));
      more.hidden=items.length<=limit;
      if(offset){
        const first=box.children[offset];
        (first.matches('a,button')?first:first.querySelector('a,button'))?.focus();
      }
    }
    host.append(more);show();
  }
  const label=(text,desc,host=feed)=>{
    const head=node('div','','rh-caption');
    const title=node('h2',text);
    title.tabIndex=-1;
    head.append(title);
    if(desc)head.append(node('p',desc));
    host.append(head);return head;
  };
  function topicFilter(head,pairs){
    const select=node('select','','rh-filter');
    select.setAttribute('aria-label','סינון לפי נושא');
    const all=tab==='projects'?'all':'';
    select.add(new Option('כל הנושאים',all));
    for(const [id,title] of pairs)select.add(new Option(title,id));
    select.value=filter||all;
    select.onchange=async()=>{
      filter=select.value;pageSize=12;
      if(browseSections[tab]){
        const query=new URLSearchParams({municipality:current,section:browseSections[tab]+(filter?'-'+filter:'')});
        history.replaceState({feed:{tab,filter,pageSize,top:0}},'','?'+query);
      }
      await render();
      feed.querySelector('.rh-filter')?.focus({preventScroll:true});
    };
    head.append(select);
  }

  // The preview can share a heading, never a verdict. Require the same
  // numbered title pattern, meeting, source, subject and action. Every
  // record retains its own link and remains separate in the full list.
  function recentHighlights(){
    const groups=[], numbered=new Map();
    for(const r of rows){
      const parts=r.title?.match(/^(.+\s+\d[\d/-]*)\s+[·–—|]\s+(.+)$/u);
      const key=parts && r.date && r.meeting && r.documentId && r.subjectCode && r.action &&
        JSON.stringify([r.date,r.meeting,r.documentId,r.subjectCode,r.action,parts[1].replace(/\d[\d/-]*$/,''),parts[2]]);
      let group=key && numbered.get(key);
      if(!group || group.items.some(x=>x.title===r.title)){
        group={first:r,heading:parts?.[2],items:[]};
        groups.push(group);
        if(key)numbered.set(key,group);
      }
      group.items.push(r);
    }
    // Sample different meetings first. Keep the chronological order and
    // offer all decisions, including other items on the same agenda.
    const seen=new Set(), selected=new Set();
    for(const g of groups){
      const key=g.first.meeting||g.first.id;
      if(!seen.has(key)){seen.add(key);selected.add(g);}
      if(selected.size===3)break;
    }
    for(const g of groups)if(selected.size<3)selected.add(g);
    return groups.filter(g=>selected.has(g));
  }
  const dateFormat=new Intl.DateTimeFormat('he-IL',{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'});
  const sentences=Intl.Segmenter && new Intl.Segmenter('he',{granularity:'sentence'});
  function highlight({first,items,heading}){
    const row=node('article','','rh-row rh-highlight');
    const date=/^\d{4}-\d{2}-\d{2}$/.test(first.date) && Date.parse(first.date);
    const when=date?dateFormat.format(date):first.undatedLabel||first.date;
    if(items.length>1){
      row.append(node('small',when+' · '+items.length+' החלטות מאותה ישיבה'),node('h3',heading));
      const links=node('div','','rh-numbered');
      for(const item of items){
        const label=item.title.slice(0,-heading.length).replace(/\s+[·–—|]\s*$/u,'');
        const a=link(label,route(item.id));
        a.setAttribute('aria-label',item.title);
        links.append(a);
      }
      row.append(links);
    }else{
      const links=collection.resident_decision_context?.[first.id]?.links||[];
      const theme=links[0]?.theme_he;
      const context=theme && links.every(l=>l.theme_he===theme) && !first.title.includes(theme)?theme:'';
      const a=link('',route(first.id),'rh-entry');
      a.append(node('small',[when,context,first.reviewedStatus].filter(Boolean).join(' · ')),node('h3',first.title));
      // Use a complete sentence from the published summary. Do not turn a
      // procedural badge into an unconditional statement of approval.
      const text=first.summary?.trim();
      if(text && text!==first.title)a.append(node('p',sentences?.segment(text).containing(0).segment.trim()||text));
      row.append(a);
    }
    return row;
  }
  function suggestedQuestions(){
    // These published resident links are already in the lightweight city
    // index. Keep the full answer catalogue off the initial request path.
    const subjects=collection.question_subjects?.[current]||{};
    const choices=[],alternatives=[];
    const distinct=q=>!choices.some(c=>c.subject===q.subject || c.title===q.title);
    for(const kind of ['map-question','service-question','renter-question']){
      const candidates=Object.entries(subjects[kind]||{})
        .map(([id,[title,subject]])=>({id,kind,title,subject}))
        .filter(q=>q.title && index.labels.has(q.subject))
        .sort((a,b)=>questionInterest(b,current)-questionInterest(a,current)||
          a.title.length-b.title.length || a.title.localeCompare(b.title,'he'));
      const next=candidates.find(distinct);
      if(next)choices.push(next);
      alternatives.push(...candidates);
    }
    // A city may publish only one or two kinds. Fill any spare places
    // with other subjects without repeating a question or a subject.
    for(const q of alternatives){
      if(choices.length===3)break;
      if(distinct(q))choices.push(q);
    }
    return choices;
  }
  function overview(){
    const columns=node('div','','rh-overview');
    function column(title,label,next){
      const section=node('section'),head=node('div','','rh-caption');
      const h=node('h2',title);
      h.tabIndex=-1;
      head.append(h,button(label,()=>choose(next,next==='topics'?'all':''),'rh-all'));
      section.append(head);
      columns.append(section);
      return section;
    }
    const latest=column('החלטות אחרונות במאגר','לכל ההחלטות','recent');
    latest.append(...recentHighlights().map(highlight));
    if(!rows.length){
      latest.append(node('p','אין כרגע החלטות להצגה ברשות זו.','rh-empty'));
      if(liveArchive)latest.append(link('לעיון במסמכי הרשות',route()));
    }
    const suggested=suggestedQuestions();
    const picks=guide?.recommended().slice(0,2)||[];
    if(suggested.length||picks.length){
      const common=column('שאלות לתושבים','לכל השאלות','topics');
      for(const {entry,why} of picks)common.append(reviewedLink(entry,why,true));
      // The shared overview has three positions alongside the three decisions.
      // Keep local services in the last position and the full catalogue one click away.
      const watched=saved.entries().length&&questions.find(q=>q.kind==='question'&&q.audience==='resident'&&
        (saved.has('published:'+q.id)||saved.has('project:'+index.issueByQuestion.get(q.id))||
          index.subjects(q).some(k=>saved.has('topic:'+k)))&&!picks.some(x=>x.entry.q.id===q.id));
      if(watched&&!picks.length){
        const a=questionView(watched,true);
        a.prepend(node('small','לפי המעקב שלך'));common.append(a);
      }
      for(const q of suggested.slice(0,4-common.childElementCount)){
        const a=questionView(q,true);
        a.prepend(node('small',index.labels.get(q.subject)));
        common.append(a);
      }
    }
    feed.append(columns,coverageDetails(document,()=>collection,()=>current,()=>data||catalogue()));
  }
  function arrange(){
    const he=collection.hebrew_presentation?.records||{};
    const corrected=collection.item_source_passages?.presentation_corrections||{};
    const changes=indexChanges(collection,data);
    const decisions=decisionIndex(collection,undefined,undefined,changes);
    const topic=new Map((data?.records||[]).map(r=>[r.id,r.issue]));
    if(data)evidence??=projectEvidence(data);
    const undated=new Map(Object.values(data?.events||{}).filter(e=>e.undatedLabel).map(e=>[e.record,e.undatedLabel]));
    rows=reviewedDecisions(collection,current,data)
      .map(r=>({id:r.id,kind:'record',title:changes.get(r.id)?.step.title||he[r.id]?.subject||r.subject,issue:topic.get(r.id),
        meeting:r.meeting_id,documentId:r.document_id,subjectCode:r.decision_subject?.code,action:r.decision_type?.code,
        summary:corrected['record:'+r.id]?.final_text_he||he[r.id]?.summary||r.summary,
        date:r.date||'',undatedLabel:undated.get(r.id),type:decisions.get(r.id)?.status||r.decision_type?.label_he,
        reviewedStatus:decisions.get(r.id)?.status,isDecision:true,year:r.date?.slice(0,4),sortDate:r.date||''}))
      .sort((a,b)=>b.date.localeCompare(a.date));
    index=questionTopics(collection,current,data);
    questions=index.distinct((data?.menu_questions||[]).filter(q=>q.city===current&&!q.detail?.awaiting_source_review));
    insights=cityQuestions(current,data);
    home.querySelector('[data-tab=insights]').hidden=!insights.length;
    directory=data&&dutyIndex(data,collection,current);
    teamTab.hidden=!directory?.byActor.size;
    setFinance(data);
    if(!data){
      const cityId=current;
      catalogue().then(result=>{
        if(!result||cityId!==current||directory)return;
        directory=dutyIndex(result,collection,current);
        teamTab.hidden=!directory.byActor.size;
        setFinance(result);
      });
    }
    issues=(data?.issues||[]).filter(i=>i.city===current);
    const dates=new Map(issues.map(i=>[i.id,projectMilestone(evidence.get(i.id)||[],data.events[i.latest])?.observed||'']));
    issues.sort((a,b)=>dates.get(b.id).localeCompare(dates.get(a.id)));
    match=null;
    const cityName=city.selectedOptions[0]?.textContent;
    get('title').textContent='מה קורה ב'+cityName+'?';
    get('eyebrow').textContent='החלטות, תקציבים ושירותים לתושבים';
    document.title='הרשות שלי · '+cityName;
    get('saved').textContent='♡ המעקב שלי'+(saved.entries().length?' ('+saved.entries().length+')':'');
  }
  function zoneRows(zone){
    return rows.filter(r=>zone.records.has(r.id));
  }
  // Location stays in this tab's memory. Only named areas can be followed.
  // Keep a single provider frame mounted. Reparenting or removing an
  // iframe restarts the map, including its external scripts and layers.
  const areaPanel=node('section','','rh-area');
  areaPanel.inert=true;
  feed.after(areaPanel);
  let selection={pin:null,radius:500,label:''}, nearRecords=new Set();
  let areaController, mapTask, drawArea, geoTask, lookup;
  function geography(){
    if(geoCity===current)return Promise.resolve(geo);
    if(geoTask)return geoTask;
    const cityId=current;
    const task=fetch('/context-api/resident-geography?'+new URLSearchParams({municipality:cityId,research:'1',progress_preview:'1'}))
      .then(r=>r.ok?r.json():null).catch(()=>null).then(result=>{
        if(geoTask!==task||current!==cityId)return null;
        geoTask=null;
        if(result?.city!==cityId)return null;
        geo=result;geoCity=cityId;maps=readerMaps(geo,cityId);
        return geo;
      });
    geoTask=task;
    return task;
  }
  function discardMap(){
    areaController?.abort();
    areaPanel.replaceChildren();
    mapTask=drawArea=null;
  }
  function prepareMap(){
    if(mapTask)return mapTask;
    const controller=areaController=new AbortController();
    // The zone list only needs city data. Keep it usable if the map
    // bundle is slow, missing or from an older shared backend.
    mapTask=geography().then(async pack=>{
      if(controller.signal.aborted)return;
      if(!pack){mapTask=null;return;}
      const fallback=zonePicker();
      areaPanel.append(fallback);
      try{
        await Promise.all([import('/reader.js'),import('/map-focus.js?v=27')]);
        if(controller.signal.aborted)return;
        mountPicker(controller,fallback);
      }catch{
        if(controller.signal.aborted)return;
        controller.abort();
        drawArea=null;
        const heading=label('בסביבה שלי',null,areaPanel);
        heading.append(node('p','המפה אינה זמינה כרגע. אפשר לבחור אזור מהרשימה.'),
          button('ניסיון נוסף',()=>{discardMap();choose('area');}));
        fallback.open=true;
        areaPanel.replaceChildren(heading,fallback);
      }
    }).catch(()=>{
      if(!controller.signal.aborted)discardMap();
    });
    return mapTask;
  }
  function warmMap(){
    const network=navigator.connection;
    if(!collection||home.hidden||document.hidden||network?.saveData||/2g/.test(network?.effectiveType))return;
    prepareMap();
  }
  async function areaView(){
    const zone=filter&&decisionZones(geo).get(filter);
    if(zone){
      const items=zoneRows(zone);
      nearRecords=new Set(items.filter(r=>!zone.records.get(r.id).orientation_only).map(r=>r.id));
      const heading=label(zone.label);
      heading.append(button('חזרה למפה',()=>choose('area')),saveControl('area:'+filter,revision(items),zone.label));
      areaQuestions(feed,new Set([filter]));
      list(items,r=>{const row=rowView(r), p=zone.records.get(r.id);
        row.append(node('small',[p.orientation_only?'להתמצאות בלבד':'קשר למקום',p.name,p.limit].filter(Boolean).join(' · ')));return row;});
      return;
    }
    if(areaController?.signal.aborted)discardMap();
    areaPanel.inert=false;
    if(!areaPanel.childElementCount)note.textContent='טוענים את המפה…';
    await prepareMap();
    if(areaPanel.inert)return;
    note.textContent='';
    if(!areaPanel.childElementCount){
      note.append('המפה לא נטענה. ',button('ניסיון נוסף',()=>choose('area')));
    }
  }
  function zonePicker(){
    const options=decisionZones(geo);
    const fallback=node('details','','rh-alternate');
    fallback.append(node('summary','בחירת אזור מרשימה'));
    const places=node('div','','rh-places');
    for(const [k,z] of [...options].sort(([,a],[,b])=>a.label.localeCompare(b.label,'he'))){
      const area=button(z.label,()=>{
        if(selection.pin){selection.pin=null;selection.label='';selection.radius=selection.preset??500;drawArea?.();}
        choose('area',k);
      },'rh-chip');
      const kind={point:'נקודת ציון',line:'תוואי',polygon:'אזור'}[z.type]||'מקום';
      area.append(node('small',kind+' · החלטות '+zoneRows(z).length));
      places.append(area);
    }
    if(!places.childElementCount)fallback.hidden=true;
    fallback.append(places);
    return fallback;
  }
  function mountPicker(controller,fallback){
    const region=node('div','','rh-map-region'), tools=node('div','','rh-map-tools');
    const heading=label('בסביבה שלי',null,tools);
    const title=heading.querySelector('h2');
    const status=node('p','טוענים את המפה…');
    status.setAttribute('role','status');
    const radius=node('select');
    radius.setAttribute('aria-label','מרחק מהנקודה שסומנה');
    const presets=[100,125,250,500,1000,2000];
    function updateRadius(){
      const current=selection.radius;
      // Preserve the selected search distance when the map scale changes.
      const values=presets.includes(current)?presets:[...presets,current].sort((a,b)=>a-b);
      radius.replaceChildren(...values.map(n=>{
        const metres=Number(n.toFixed(2));
        return new Option((n===metres?'עד ':'כ־')+metres+' מ׳',n,false,n===current);
      }));
    }
    updateRadius();
    const reset=button('ניקוי הסימון',()=>{
      clearLocationText();
      selection.pin=null;selection.label='';
      selection.radius=selection.preset??500;
      drawArea();
      home.scrollTop=0;
      search.focus({preventScroll:true});
    },'rh-reset');
    reset.hidden=radius.hidden=!selection.pin;
    const providerButton=button('',()=>cancelLookup(),'rh-provider');
    heading.append(status,radius,reset,providerButton);
    const map=node('iframe','','rh-map');
    map.title='מפת היישוב לבחירת נקודה';
    function pickPlace({place}){
      if(!drawArea)return;
      clearLocationText();
      const [x,y]=place.geometry.bounds;
      selection.pin=place.area?{x,y,area:place.area,links:place.links}:
        {x,y,symbol:place.symbol,comparisons:window.MunicipalMapFocus.comparisonLinks(geo.local_map,place)};
      const [x0,y0,x1,y1]=place.area?.geometry.bounds||[];
      const span=place.area?Math.max(Math.abs(x-x0),Math.abs(x-x1),Math.abs(y-y0),Math.abs(y-y1)):0;
      selection.radius=selection.preset??(place.area?(presets.find(r=>r>=span)||2000):500);
      selection.pin.feature=place.id;
      selection.label=place.name;
      drawArea();
      radius.focus({preventScroll:true});
    }
    const directory=window.MunicipalMapFocus.placeDirectory(geo.local_map,pickPlace,()=>selection.pin,geo);
    const national=window.MunicipalMapFocus.nationalLayers.map(layer=>({...layer,checked:false}));
    const sourceLink=node('a','','rh-national-source');
    const serviceResults=node('section');
    let serviceKey='';
    sourceLink.target='_blank';sourceLink.rel='noopener noreferrer';
    function coverage(pin){
      if(!pin)return;
      const {itm_bounds,national_bounds}=geo.local_map;
      const inside=rings=>rings&&window.MunicipalMapFocus.insideRings(pin.x,pin.y,rings);
      if(inside(itm_bounds))return 'local';
      if(inside(national_bounds))return 'national';
      return 'outside';
    }
    function updateSource(){
      const ids=national.filter(layer=>layer.checked).map(layer=>layer.number);
      const services=ids.filter(id=>id==='200555'||id==='100');
      const {pin,radius}=selection;
      const key=map.dataset.provider!=='local'&&pin&&services.length&&coverage(pin)!=='outside'?[pin.x,pin.y,radius,...services].join(','):'';
      if(serviceKey!==key){
        serviceKey=key;
        serviceResults.replaceChildren();
        if(key)serviceResults.append(window.MunicipalMapFocus.pointCheck(pin,{
          kind:'health',services,radius,signal:controller.signal
        }));
      }
      serviceResults.hidden=!key;
      sourceLink.hidden=!selection.pin||!ids.length;
      if(sourceLink.hidden){sourceLink.removeAttribute('href');return;}
      sourceLink.href=window.MunicipalMapFocus.pointURL(selection.pin,ids);
      sourceLink.textContent='הצגת הנקודה והשכבות שנבחרו ב־GovMap ('+ids.length+')';
    }
    const nearbyLayers={city:current,profile:'nearby',manualOnly:true,label:'בסביבה שלי',defaults:new Set(),manual:null};
    function changeLayers(action){
      if(action==='saved'){
        nationalMenu.sync(map.contentWindow.municipalMapState?.layer_statuses||[]);
        return;
      }
      drawArea?.layersChanged();
      updateSource();
      // A fast first click can run before the menu has its final height.
      // GovMap waits for a visible frame on both sides of its initial load.
      requestAnimationFrame(()=>{
        if(!nationalMenu.open||areaPanel.inert||home.hidden||controller.signal.aborted)return;
        const view=home.getBoundingClientRect();
        if(map.getBoundingClientRect().top>view.bottom-100){
          home.scrollTo({top:home.scrollTop+nationalMenu.getBoundingClientRect().top-view.top,behavior:'instant'});
        }
      });
    }
    const nationalMenu=window.MunicipalMapFocus.nationalMenu(national,changeLayers,nearbyLayers,providerButton);
    // Density controls apply only to optional layers the visitor chooses.
    const density=window.MunicipalMapFocus.densityControl('סימון בלבד',changeLayers);
    nationalMenu.querySelector('summary').after(density);
    nationalMenu.addEventListener('toggle',()=>{
      if(!nationalMenu.open||areaPanel.inert||home.hidden)return;
      if(directory)directory.open=false;
      nationalMenu.scrollIntoView({block:'start',behavior:'instant'});
    });
    directory?.addEventListener('toggle',()=>{if(directory.open)nationalMenu.open=false;});
    const results=node('div','','rh-nearby');
    const details=node('aside','','rh-place-card');
    details.hidden=true;
    details.id='rh-place-card';
    details.setAttribute('aria-labelledby','rh-place-name');
    const distance=item=>item.inside?'בתוך השטח המסומן':'כ־'+Math.round(item.distance)+' מ׳';
    const cards=new Map();
    let hovered, selected;
    function hover(item){
      const row=cards.get(item)?.row;
      if(hovered===row)return;
      hovered?.classList.remove('rh-map-hover');
      hovered=row;
      hovered?.classList.add('rh-map-hover');
    }
    function closePlace(restore=false){
      if(!selected)return;
      selected.button.setAttribute('aria-expanded','false');
      selected.row.classList.remove('rh-inspected');
      details.hidden=true;
      details.replaceChildren();
      if(restore){
        // Removing the panel should not move the pin under the pointer.
        home.scrollTop=selected.returnTop;
        selected.button.focus({preventScroll:true});
      }
      selected=null;
    }
    function inspect(item){
      const card=cards.get(item);
      if(!card)return;
      closePlace();
      selected=card;
      card.returnTop=home.scrollTop;
      card.row.classList.add('rh-inspected');
      card.button.setAttribute('aria-expanded','true');
      const close=button('סגירה',()=>closePlace(true),'rh-close-place');
      const name=node('h3',item.label);
      name.id='rh-place-name';
      const head=node('div','','rh-place-head');
      head.append(name,close);
      details.append(head);
      if(item.view)details.append(button('התקרבות למקומות במפה',()=>drawArea.zoomGroup(item),'rh-zoom-group'));
      // Keep the source and limitation with their own decision, even when
      // several places in a group have the same name or coordinates.
      const grouped=item.sites.length>1;
      for(const site of item.sites){
        const block=node(grouped?'details':'section','','rh-group-site');
        block.dataset.object=site.key;
        const first=site.items[0];
        if(grouped){
          const summary=node('summary');
          summary.append(node('span',first.place.name),node('small',' · '+(site.items.length===1?'החלטה אחת':site.items.length+' החלטות')));
          block.append(summary);
        }
        const extra=node('details');
        if(!grouped&&site.items.length>1)
          extra.append(node('summary',site.items.length===2?'עוד החלטה באותו מקום':'עוד '+(site.items.length-1)+' החלטות באותו מקום'));
        for(const entry of site.items){
          const part=grouped||entry===first?block:extra;
          const place=entry.place;
          if(entry===first||place.source_url!==first.place.source_url||place.provider!==first.place.provider){
            const meta=node('div','','rh-place-meta');
            if(entry===first)meta.append(node('span',distance(first)));
            if(/^https?:\/\//i.test(place.source_url||'')){
              const source=node('a',place.provider||'מקור המיקום');
              source.href=place.source_url;
              source.target='_blank';source.rel='noopener noreferrer';
              meta.append(source);
            }else if(place.provider)meta.append(node('span',place.provider));
            part.append(meta);
          }
          part.append(link(entry.title,route(entry.id)));
          if(place.limit)part.append(node('p',place.limit));
        }
        if(extra.childElementCount)block.append(extra);
        details.append(block);
      }
      details.hidden=false;
      home.scrollTop+=region.getBoundingClientRect().top-home.getBoundingClientRect().top;
      close.focus({preventScroll:true});
    }
    region.addEventListener('keydown',e=>{
      if(e.key==='Escape'&&selected){e.preventDefault();closePlace(true);}
    });
    tools.append(map);
    region.append(tools,details,results);
    if(directory)areaPanel.append(directory);
    // Keep the zone list mounted while the provider initializes.
    areaPanel.append(nationalMenu,region);
    // Keep the owner, camera, layer controls and live frame connected.
    // Both recovery actions replace only the failed provider document.
    let suspended;
    const retry=button('ניסיון נוסף',()=>{
      if(suspended)suspended.retry();
      else{discardMap();choose('area');}
    });
    const failed=()=>{
      if(controller.signal.aborted||retry.isConnected)return;
      suspended=drawArea;
      drawArea=null;
      providerButton.hidden=!suspended;
      heading.append(retry);
      areaPanel.prepend(heading);
      region.hidden=nationalMenu.hidden=true;
      if(directory)directory.hidden=true;
      radius.hidden=reset.hidden=true;
      status.textContent='לא ניתן להציג את המפה כרגע. אפשר לבחור אזור מהרשימה.';
      fallback.open=true;
    };
    const restarting=()=>{
      if(suspended){
        drawArea=suspended;
        suspended=null;
        retry.remove();
        tools.prepend(heading);
        region.hidden=nationalMenu.hidden=false;
        if(directory)directory.hidden=false;
        fallback.open=false;
        radius.hidden=reset.hidden=!selection.pin;
      }
      status.textContent='המפה מתעדכנת…';
      results.setAttribute('aria-busy','true');
    };
    const loading=()=>{
      hover(null);closePlace();cards.clear();
      title.textContent=selection.label||'בסביבה שלי';
      region.classList.toggle('rh-picked',!!selection.pin);
      status.textContent='המפה מתעדכנת…';
      radius.hidden=reset.hidden=!selection.pin;
      nearRecords.clear();
      if(!selection.pin)results.replaceChildren();
      else results.setAttribute('aria-busy','true');
    };
    const ready=(decisions,features,groups=[],focused=false,zoomOnly=false)=>{
      updateRadius();
      results.removeAttribute('aria-busy');
      if(!selection.pin){
        status.textContent='בחרו נקודה במפה או הקלידו כתובת בשדה החיפוש למעלה.';
        return;
      }
      status.textContent=groups.some(g=>g.number)?
        'כל החלטה נספרת בכל מקום שקשור אליה. לחצו על מספר לפרטים.':
        'לחצו על מקום אחר במפה להזזת הסיכה.';
      const records=new Map();
      for(const item of decisions)if(!records.has(item.id))records.set(item.id,item);
      nearRecords=new Set(records.keys());
      results.replaceChildren();
      const area=selection.pin.area;
      const scope=coverage(selection.pin);
      if(scope==='national'){
        results.append(node('p','הנקודה בתוך גבול הרשות במפה, מחוץ לשטח החיפוש המקומי. הכיסוי של מקומות והחלטות בסביבה חלקי.','rh-map-coverage'));
      }else if(scope==='outside'){
        const link=node('a','בדיקת הרשות ומרחב התכנון ב־GovMap','rh-national-source');
        link.href=window.MunicipalMapFocus.pointURL(selection.pin,window.MunicipalMapFocus.jurisdictionLayers);
        link.target='_blank';link.rel='noopener noreferrer';
        results.append(node('p','הנקודה מחוץ לתחום הבדיקה של המפה המקומית. אפשר לבדוק את הגבולות במפה הארצית.','rh-map-coverage'),link);
      }
      if(area){
        const panel=node('article','','rh-selected-area');
        panel.append(node('strong',area.name_he),node('small','הסיכה היא נקודת דוגמה בתוך השטח המסומן. הבדיקות מתייחסות לנקודה בלבד.'));
        for(const text of [area.role_he,area.limit_he])if(text)panel.append(node('p',text));
        for(const item of selection.pin.links){
          const link=node('a',item.label||'למקור');
          link.href=item.href;link.target='_blank';link.rel='noopener noreferrer';
          panel.append(link);
        }
        results.append(panel);
      }
      if(scope!=='outside'&&guide){
        const ids=new Set([area?.id,selection.pin.feature].filter(Boolean));
        if(map.dataset.provider==='local'){
          const local=map.contentWindow.localRenderer?.at(selection.pin,selection.radius)||[];
          for(const {item} of local)if(item.id&&item.geometry?.type==='polygon')ids.add(item.id);
        }
        areaQuestions(results,ids);
      }
      if(selection.pin.comparisons?.length)
        results.append(window.MunicipalMapFocus.comparisonDetails(selection.pin.comparisons));
      if(!records.size)results.append(node('p','לא נמצאו החלטות מקושרות בטווח הזה. אפשר להגדיל את המרחק או לבחור נקודה אחרת.'));
      else{
        const list=node('section','','rh-circle-list');
        const head=node('div','','rh-place-head');
        const count=new Set(groups.flatMap(g=>g.sites.flatMap(s=>s.items.map(d=>d.id)))).size;
        const heading=focused==='group'?'החלטות בקבוצה':focused==='view'?'החלטות בתצוגה':'החלטות בעיגול';
        head.append(node('h3',groups.length?heading+' ('+count+')':'אין סימונים בחלק הזה של המפה'));
        if(focused)head.append(button('חזרה לכל העיגול',drawArea.overview,'rh-overview'));
        list.append(head);
        const other=new Map(records);
        for(const item of groups){
          other.delete(item.id);
          const row=node('article');
          if(item.number){
            const badge=node('span',String(item.number),'rh-map-number');
            badge.setAttribute('aria-label',item.entryLabel+' בסימון במפה');
            row.append(badge);
          }
          const title=link(item.title,route(item.id));
          title.title=item.title;
          const grouped=item.sites.length>1;
          const meta=node('small',grouped?item.label+' · '+item.place.name:
            distance(item)+' · '+item.place.name+(item.sites[0].items.length>1?' · '+item.count:''));
          const info=button('פרטים',()=>selected?.row===row?closePlace(true):inspect(item),'rh-place-info');
          info.setAttribute('aria-controls',details.id);
          info.setAttribute('aria-expanded','false');
          info.setAttribute('aria-label','פרטים על '+item.label+(grouped?' · '+item.place.name:' · '+item.count));
          cards.set(item,{row,button:info});
          row.append(title,meta,info);
          list.append(row);
        }
        // Keep a direct link to each remaining decision in the circle,
        // including those outside a group the reader has zoomed into.
        if(other.size){
          const more=node('details');
          more.append(node('summary',other.size===1?'עוד החלטה בעיגול':'עוד '+other.size+' החלטות בעיגול'));
          for(const item of other.values()){
            const row=node('article');
            row.append(link(item.title,route(item.id)),node('small',distance(item)+' · '+item.place.name));
            more.append(row);
          }
          list.append(more);
        }
        results.append(list);
      }
      updateSource();
      results.append(sourceLink,serviceResults);
      if(scope!=='outside'&&map.dataset.provider==='local'){
        const checked=node('details');
        checked.append(node('summary','שכבות מקומיות בנקודה ובסביבה'),
          node('p','כיסוי חלקי בלבד. מוצגים שטחים המכילים את הנקודה ומקומות בטווח שנבחר. היעדר תוצאה אינו מעיד על היעדר תכנית או חלקה.'));
        checked.ontoggle=()=>{
          if(!checked.open||checked.childElementCount>2)return;
          const rows=map.contentWindow.localRenderer?.at(selection.pin,selection.radius)||[];
          if(!rows.length)checked.append(node('p','אין התאמות במידע המקומי.'));
          for(const {item,label} of rows){
            const row=node('article');
            row.append(node('strong',item.name),node('small',[label,item.source,item.date].filter(Boolean).join(' · ')));
            if(/^https:\/\//i.test(item.url)){
              const link=node('a','למקור');link.href=item.url;link.target='_blank';link.rel='noopener noreferrer';row.append(link);
            }
            checked.append(row);
          }
        };
        results.append(checked);
      }
      const online=node('details');
      online.append(node('summary','קישורי מקור · בדיקות מקוונות לא זמינות במפה המקומית'));
      const checks=map.dataset.provider==='local'?online:results;
      if(scope!=='outside'&&checks===online)results.append(online);
      if(scope!=='outside')checks.append(window.MunicipalMapFocus.pointCheck(selection.pin),
        window.MunicipalMapFocus.pointCheck(selection.pin,{kind:'tender',signal:controller.signal}),
        window.MunicipalMapFocus.pointCheck(selection.pin,{kind:'authority',signal:controller.signal}),
        window.MunicipalMapFocus.pointCheck(selection.pin,{kind:'transport',radius:selection.radius,signal:controller.signal}),
        window.MunicipalMapFocus.pointCheck(selection.pin,{kind:'drainage',radius:selection.radius,signal:controller.signal}),
        window.MunicipalMapFocus.pointCheck(selection.pin,{kind:'nature',radius:selection.radius,signal:controller.signal}),
        window.MunicipalMapFocus.pointCheck(selection.pin,{kind:'canopy',radius:selection.radius,
          signal:controller.signal,drawCanopy:drawArea.canopy}),
        window.MunicipalMapFocus.pointCheck(selection.pin,{kind:'census'}));
      if(features.length){
        const places=node('details');
        const extra=node('details');
        places.append(node('summary','מקומות ושטחים בסביבה ('+features.length+')'));
        results.append(places);
        for(const [i,item] of features.entries()){
          const row=node('article');
          row.append(node('strong',item.title),node('small',distance(item)));
          if(item.bus){
            row.dataset.stopCode=item.bus.stop.stop_code;
            row.append(window.MunicipalMapFocus.stopDetails(item.bus));
            row.append(button('סימון התחנה במפה',()=>pickPlace({place:item.bus.stop}),'rh-show-stop'));
          }
          if(item.limit)row.append(node('p',item.limit));
          const matches=maps.byFeature.get(item.feature);
          if(matches?.length){
            const related=node('details','','rh-place-questions');
            related.append(node('summary','שאלות שמציגות את המקום במפה ('+matches.length+')'));
            for(const q of matches){
              const a=questionView({...q,place:item.feature},true);
              // Transfer only on the explicit question link for this feature,
              // never on a decision found by the distance search.
              a.placeLayers=()=>({city:current,question:q.id,place:item.feature,
                layers:nearbyLayers.manual?[...nearbyLayers.manual]:null});
              related.append(a);
            }
            row.append(related);
          }
          if(item.bus){
            const stop=item.bus.stop;
            const source=node('a','GovMap · '+stop.date);
            source.href=stop.url;source.target='_blank';source.rel='noopener noreferrer';
            row.append(source);
          }else if(/^https?:\/\//i.test(item.source?.url||'')){
            const source=node('a',item.source.title||'למקור');
            source.href=item.source.url;source.target='_blank';source.rel='noopener noreferrer';
            row.append(source);
          }
          (i<4?places:extra).append(row);
        }
        if(extra.childElementCount){
          extra.prepend(node('summary','עוד '+extra.childElementCount));
          places.append(extra);
        }
      }
      if(!zoomOnly&&!home.hidden&&!areaPanel.inert&&!lookup&&!fallback.open&&selection.pin){
        const top=home.scrollTop+region.getBoundingClientRect().top-home.getBoundingClientRect().top;
        // Finish moving the viewport before the next wheel or pinch event.
        // Otherwise the last animation frames move the map under the pointer.
        home.scrollTo({top,behavior:'instant'});
      }
    };
    try{
      drawArea=home.openAreaMap(map,geo,selection,controller.signal,{loading,ready,failed,restarting,hover,inspect,
        national,nationalMenu,density,providerButton,onPick:clearLocationText});
      radius.onchange=()=>{selection.preset=selection.radius=Number(radius.value);drawArea();};
    }catch{failed();}
  }
  const revision=items=>JSON.stringify(items.map(r=>[r.id,r.date]));
  const updated=new Set();
  function updateWatch(){
    const entries=saved.entries();
    updated.clear();
    for(const [key] of entries){
      const id=key.slice(key.indexOf(':')+1);
      let version;
      if(key.startsWith('finance:')){
        version=funds.find(item=>item.id===id)?.version;
      }else if(key.startsWith('insight:')){
        version=data&&insightRevision(insights.find(item=>item.id===id));
      }else if(key.startsWith('project:')){
        const issue=issues.find(i=>i.id===id);
        if(issue)version=projectUpdates(data,issue);
      }else if(key.startsWith('topic:')&&index.labels.has(id)){
        version=revision(rows.filter(r=>index.byRecord.get(r.id)?.includes(id)));
      }else if(key.startsWith('area:')&&geoCity===current){
        const zone=decisionZones(geo).get(id);
        if(zone)version=revision(zoneRows(zone));
      }
      if(version&&saved.changed(key,version))updated.add(key);
    }
    alerts=guide?.unread()||[];
    const changes=updated.size+alerts.length;
    const first=funds.find(i=>updated.has('finance:'+i.id))||insights.find(i=>updated.has('insight:'+i.id))||issues.find(i=>updated.has('project:'+i.id));
    const notice=get('updates');
    notice.hidden=(!first&&!alerts.length) || tab!=='home' || Boolean(term);
    if(!notice.hidden)notice.textContent='חדש במעקב שלי · '+(alerts[0]?.heading||first.title);
    const watch=get('saved');
    watch.textContent=changes?'● המעקב שלי ('+changes+')':'♡ המעקב שלי'+(entries.length?' ('+entries.length+')':'');
    watch.title=changes?'נושאים שהתעדכנו מאז הביקור האחרון · '+changes:'המעקב שלי בדפדפן הזה';
    watch.setAttribute('aria-label',changes?'המעקב שלי, עדכונים חדשים · '+changes:watch.textContent);
    watch.classList.toggle('rh-new',!!changes);
  }
  const topicIcons={
    education:'M2 9l10-5 10 5-10 5zM6 11v6q6 5 12 0v-6M22 9v7',
    planning:'M3 11l9-8 9 8m-16-1v11h14V10M10 21v-7h4v7',
    municipal_taxes:'M5 3v18l3-2 4 2 4-2 3 2V3zM9 8h6M9 12h6M9 16h2',
    transport:'M5 17V6q0-3 7-3t7 3v11q0 2-2 2H7q-2 0-2-2ZM5 7h14M5 13h14M8 16h.1M16 16h.1M7 19v2M17 19v2',
    environment:'M3 21L15 9M6 18C-2 1 16 7 21 3c1 15-6 19-15 15Z',
    community:'M3 8c0-5 6-7 9-2 3-5 9-3 9 2 0 5-6 9-9 12C9 17 3 13 3 8ZM8 12h2l2-3 2 5 1-2h2',
    culture:'M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1zM12 6v14',
    business:'M3 10l2-7h14l2 7q-2 5-6 1-3 4-6 0-4 4-6-1ZM5 13v8h14v-8M10 21v-5h4v5'
  };
  function topicChooser(options){
    const head=label('לפי נושא');
    head.append(button('לכל השאלות',()=>choose('topics','all'),'rh-all'));
    if(issues.length)head.append(button('לכל הסקירות',()=>choose('projects'),'rh-all rh-directory-link'));
    const grid=node('div','','rh-topics');
    const order=Object.keys(topicIcons);
    const keys=options.map(([key])=>key);
    const sorted=[...order.filter(key=>keys.includes(key)),...keys.filter(key=>!order.includes(key))];
    sorted.sort((a,b)=>Number(saved.has('topic:'+b))-Number(saved.has('topic:'+a)));
    const renderTopic=id=>{
      const title=id==='stories'?'בין נושאים':id==='independent'?'שאלות נוספות':index.labels.get(id);
      const b=button(title,()=>choose('topics',id),'rh-topic');
      b.dataset.topic=id;
      const ns='http://www.w3.org/2000/svg';
      const svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
      svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
      path.setAttribute('d',topicIcons[id]||'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z');
      svg.append(path);b.prepend(svg);
      return b;
    };
    grid.append(...sorted.slice(0,8).map(renderTopic));
    feed.append(grid);
    if(sorted.length>8){
      const more=node('details','','rh-alternate');
      const rest=node('div','','rh-topics');
      rest.append(...sorted.slice(8).map(renderTopic));
      more.append(node('summary','נושאים נוספים'),rest);
      feed.append(more);
    }
  }
  function reviewedView({id,question,subject,historical,date,version}){
    const item=button(question,()=>navigate(route(),{query:question,choice:{id,question,version}},item),'rh-question');
    item.dataset.reviewedId=id;
    item.prepend(node('small',[subject,historical&&'מידע היסטורי',
      date?.split('-').reverse().join('.')||(historical&&'תאריך לא ידוע')].filter(Boolean).join(' · ')));
    return item;
  }
  // A topic can lead to a subject through a published decision, a resident
  // answer or a linked event. Only the subject's own records open its overview.
  function topicSubjects(id){
    const entries=insights.filter(entry=>entry.browse?.includes(id));
    const decisions=rows.filter(r=>index.byRecord.get(r.id)?.includes(id));
    const owners=new Set(decisions.map(r=>r.issue));
    const groups=new Map();
    function include(q,via){
      if(q.audience!=='resident'||q.kind!=='question')return;
      const key=index.issueByQuestion.get(q.id);
      if(!key)return;
      if(!groups.has(key))groups.set(key,{answers:[],via});
      groups.get(key).answers.push(q);
    }
    // A question can cite a vote from a different subject. Keep that answer
    // in related results without promoting its owner into this topic.
    for(const q of questions){
      if(index.direct(q)===id||(owners.has(index.issueByQuestion.get(q.id))&&index.subjects(q).includes(id)))include(q);
    }
    for(const entry of entries.filter(e=>e.eventDate&&e.browse[0]===id)){
      for(const q of questions)if(entry.questions.includes(q.id)&&!groups.has(index.issueByQuestion.get(q.id)))include(q,entry);
    }
    const featured=new Set(featuredProjects(issues,data.records,questions,index,evidence,data.events).map(f=>f.issue.id));
    const items=[];
    for(const issue of issues){
      const {answers=[],via}=groups.get(issue.id)||{};
      if(!owners.has(issue.id)&&!answers.length)continue;
      const direct=answers.find(q=>index.direct(q)===id&&!q.detail?.cross_topic_story);
      const priority=saved.has('project:'+issue.id)?5:direct&&featured.has(issue.id)?4:
        direct&&owners.has(issue.id)?3:direct?2:answers.length?1:0;
      items.push({issue,question:direct||answers[0],via,priority});
    }
    items.sort((a,b)=>b.priority-a.priority);
    return {entries,decisions,items};
  }
  function subjectCard({issue,question,via}){
    const card=node('article','','rh-subject-card');
    const anchor=rows.find(r=>r.issue===issue.id);
    const title=node('h4');
    title.append(anchor?link(issue.title,route(anchor.id,'tracking',anchor.id),'rh-project-title'):issue.title);
    if(via)card.append(node('small','מתוך '+via.title));
    card.append(title);
    if(issue.status)card.append(node('p',issue.status));
    if(question){
      const answer=questionView(question,true);
      if(!via&&!index.direct(question))answer.prepend(node('small','לפי החלטה קשורה'));
      card.append(answer);
    }
    card.append(...reviewedUpdates(issue.id));
    const actions=node('div','','rh-insight-actions');
    if(anchor)actions.append(link('לסקירה ולמקורות',route(anchor.id,'tracking',anchor.id),'rh-insight-more'));
    actions.append(saveControl('project:'+issue.id,projectUpdates(data,issue),issue.title));
    card.append(actions);
    return card;
  }
  function topicOverview(services){
    const {entries,decisions,items}=topicSubjects(filter);
    const tools=node('div','','rh-topic-tools');
    if(decisions.length){
      tools.append(button('החלטות בנושא ('+decisions.length+')',()=>choose('recent',filter),'rh-all'),
        saveControl('topic:'+filter,revision(decisions),'החלטות בנושא '+index.labels.get(filter)));
    }
    if(tools.childElementCount)feed.append(tools);
    if(services.length){
      const quick=node('div','','rh-quick-links');
      quick.append(...services.slice(0,4).map(q=>questionView(q,true)));
      feed.append(node('h3','מידע שימושי','rh-topic-heading'),quick);
      if(services.length>4){
        const more=node('details','','rh-alternate'),rest=node('div','','rh-quick-links');
        rest.append(...services.slice(4).map(q=>questionView(q,true)));
        more.append(node('summary','עוד מידע שימושי ('+(services.length-4)+')'),rest);
        feed.append(more);
      }
    }
    if(items.length){
      const cards=node('div','','rh-subject-grid');
      cards.append(...items.slice(0,3).map(subjectCard));
      feed.append(node('h3','על הפרק','rh-topic-heading'),cards);
      if(items.length>3){
        const more=node('details','','rh-alternate rh-more-subjects');
        more.append(node('summary','עוד סקירות בנושא ('+(items.length-3)+')'));
        more.ontoggle=()=>{
          if(!more.open||more.childElementCount>1)return;
          list(items.slice(3),item=>projectView(item.issue),undefined,more);
        };
        feed.append(more);
      }
    }
    if(entries.length){
      const links=node('div','','rh-topic-stories');
      for(const item of entries)links.append(insightLink(item.title,item.id,'rh-insight-hit'));
      feed.append(node('h3','התמונה הרחבה','rh-topic-heading'),links);
    }
  }
  function topicView(){
    const opts=[...index.labels].filter(([id])=>questions.some(q=>index.subjects(q).includes(id))||
      rows.some(r=>index.byRecord.get(r.id)?.includes(id))||insights.some(entry=>entry.browse?.includes(id)));
    if(questions.some(q=>q.detail?.cross_topic_story))opts.push(['stories','בין נושאים']);
    if(!filter||(filter!=='all'&&!opts.some(([id])=>id===filter))){
      if(filter)note.textContent='הנושא אינו זמין במהדורה הזו.';
      topicChooser(opts);
      if(answerMenu(current).length)feed.append(button(reviewedLabel,()=>choose('reviewed')));
      projectHighlights();
      return;
    }
    const heading=filter==='all'?'כל השאלות':filter==='stories'?'בין נושאים':filter==='independent'?'שאלות נוספות':index.labels.get(filter);
    document.title=heading+' · '+city.selectedOptions[0].textContent;
    const head=label(heading||'שאלות');
    head.append(button('לכל הנושאים',()=>choose('topics'),'rh-back'));
    if(filter==='all'&&answerMenu(current).length)head.append(button(reviewedLabel,()=>choose('reviewed')));
    const relevant=reviewedRows().filter(e=>filter==='all'||e.keys.has('topic:'+filter)||
      e.v.decisions.some(d=>index.byRecord.get(d.id)?.includes(filter)));
    if(relevant.length){
      const group=node('details','','rh-alternate');
      group.open=filter!=='all';
      group.append(node('summary','שאלות שנבדקו במקורות ('+relevant.length+')'));
      const list=node('div','','rh-list');
      list.append(...relevant.map(e=>reviewedLink(e)));
      group.append(list);feed.append(group);
    }
    const nearby=new Set(nearRecords);
    for(const [key,zone] of decisionZones(geo)){
      if(!saved.has('area:'+key))continue;
      for(const [id,place] of zone.records)if(!place.orientation_only)nearby.add(id);
    }
    // Multi-site budgets and city-wide decisions sometimes mention a nearby
    // place. That alone cannot establish that a question is local to the pin.
    for(const id of nearby){
      const places=geo?.decision_places?.records?.[id]||[];
      const sites=new Set(places.filter(p=>p.object&&!p.fallback&&!p.orientation_only&&!p.context_for)
        .map(p=>geo.local_map?.drawing_groups?.[p.site_id]||p.site_id||p.object));
      if(sites.size!==1)nearby.delete(id);
    }
    const grouped=[],related=[],technical=[];
    const seen=new Map();
    const overview=filter!=='all'&&filter!=='stories'&&filter!=='independent';
    const matches=questions.filter(inSubject);
    const services=overview?matches.filter(q=>q.audience==='resident'&&
      (q.kind==='service-question'||q.kind==='renter-question')):[];
    if(overview)topicOverview(services);
    if(filter==='all')matches.sort((a,b)=>Number(b.kind==='service-question')-Number(a.kind==='service-question'));
    for(const q of matches){
      if(services.includes(q))continue;
      const direct=index.direct(q);
      if(q.audience!=='resident'){technical.push(q);continue;}
      if(!direct && filter!=='all' && filter!=='stories'){related.push(q);continue;}
      const issue=index.issueByQuestion.get(q.id);
      const watched=issue&&saved.has('project:'+issue);
      const local=q.records?.length && q.records.every(id=>nearby.has(id));
      const topic=filter==='all' && direct && saved.has('topic:'+direct);
      // Spread neighbouring questions across subjects or projects. Within
      // each group retain the reviewed order, with local services up front.
      const group=filter==='all'?(direct||'independent'):(issue||q.kind);
      const position=seen.get(group)||0;
      seen.set(group,position+1);
      grouped.push({q,position,interest:issue||direct||q.kind,personal:watched?3:local?2:topic?1:0,
        service:q.kind==='service-question',direct:!!direct});
    }
    grouped.sort((a,b)=>b.direct-a.direct||a.position-b.position||b.service-a.service);
    // One followed project can have dozens of questions. Pin at most
    // three distinct matches before returning to the varied resident list.
    const picks=[];
    for(const item of grouped.filter(x=>x.personal).sort((a,b)=>b.personal-a.personal)){
      if(!picks.some(x=>x.interest===item.interest))picks.push(item);
      if(picks.length===3)break;
    }
    const rest=grouped.filter(item=>!picks.includes(item));
    rest.sort((a,b)=>b.direct-a.direct||a.position-b.position||b.service-a.service||
      questionInterest(b.q)-questionInterest(a.q));
    const ordered=[...picks,...rest];
    if(overview&&ordered.length)feed.append(node('h3','תשובות לתושבים','rh-topic-heading'));
    if(ordered.length)list(ordered,item=>{
      const a=questionView(item.q,true);
      if(picks.includes(item))a.prepend(node('small',item.personal===3?'מסקירה במעקב':
        item.personal===2?'לפי החלטה באזור שנבחר':'מנושא במעקב'));
      return a;
    });
    const secondary=(title,items,open)=>{
      if(!items.length)return;
      const section=node('details','','rh-secondary');
      section.open=open;
      section.append(node('summary',title+' ('+items.length+')'));
      feed.append(section);
      list(items,q=>questionView(q),undefined,section);
    };
    secondary('שאלות לתושבים לפי החלטות קשורות',related,!grouped.length);
    secondary('שאלות על החלטות ומסמכים',technical,!grouped.length&&!related.length);
    if(!overview&&!matches.length)feed.append(node('p','אין שאלות בנושא זה.','rh-empty'));
  }
  function inSubject(q){
    return !filter||filter==='all'||(filter==='stories'?q.detail?.cross_topic_story:index.subjects(q).includes(filter));
  }
  async function render(){
    const ticket=++sequence;
    areaPanel.inert=tab!=='area'||!!filter;
    home.querySelector('[data-tab=home]').hidden=tab==='home'&&!term;
    get('updates').hidden=true;
    const activeTab=tab==='projects'?'topics':tab;
    for(const b of home.querySelectorAll('[data-tab]'))b.setAttribute('aria-pressed',String(b.dataset.tab===activeTab));
    if(!collection)return;
    document.title='הרשות שלי · '+city.selectedOptions[0]?.textContent;
    const hint=tab==='topics'?(filter?'חיפוש בתוך הנושא':'חיפוש לפי שם או נושא'):tab==='projects'?'חיפוש לפי שם או מקום':
      tab==='finance'?'חיפוש לפי מיזם, תב״ר, החלטה או מספר הזמנה':tab==='officials'?'חיפוש לפי שם, תפקיד או נושא':tab==='insights'?'חיפוש במגמות ובאירועים':'חיפוש שאלה, כתובת או החלטה';
    search.setAttribute('aria-label',hint);
    if(tab==='projects'||tab==='topics')search.placeholder=hint;
    feed.replaceChildren();note.textContent='';
    const answers=answerMenu(current);
    browseAnswers.hidden=tab!=='home'||!answers.length;
    get('form').querySelector('button').textContent=tab==='reviewed'?'חיפוש במאגר':'חיפוש';
    if(tab==='reviewed'){
      search.placeholder='סינון לפי שאלה או נושא';
      const subject=row=>row.subject.split(' · ')[0];
      const subjects=[...new Set(answers.map(subject))].sort((a,b)=>a.localeCompare(b,'he'));
      const matches=answers.filter(row=>!filter||subject(row)===filter)
        .map(row=>({...row,question:reviewedTitle(row,term)})).filter(row=>row.question);
      if(!term)matches.sort((a,b)=>questionInterest({...b,kind:'reviewed-question'},current)-
        questionInterest({...a,kind:'reviewed-question'},current));
      const head=label(reviewedLabel,String(matches.length));
      topicFilter(head,subjects.map(s=>[s,s]));
      head.append(button('חזרה לדף הבית',()=>choose('home'),'rh-back'));
      note.textContent='הקלדה מסננת את השאלות. בחירה מציגה תשובה עם מקור ללא שימוש במכסת החיפושים.';
      list(matches,reviewedView,'לא נמצאו שאלות מתאימות. אפשר לשנות את הסינון או לחפש במאגר.');
      return;
    }
    const watching=saved.entries().map(([key])=>key);
    const needsCatalogue=watching.some(k=>k.startsWith('question:')||k.startsWith('published:')||k.startsWith('project:')||k.startsWith('insight:')||k.startsWith('finance:'));
    const needed=!!term&&tab!=='area'||['topics','projects','insights','officials','finance'].includes(tab)||(tab==='saved'&&needsCatalogue);
    // Show the feed immediately even when a followed topic needs a second request.
    if(!needed&&!data&&needsCatalogue){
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
    guide=current===defaultCity&&data?.resident_questions?.continuing?
      window.localKatzrin?.investigations(data.resident_questions,current,saved):null;
    updateWatch();
    if(geoCity!==current&&areaPanel.inert&&(tab==='area'||watching.some(k=>k.startsWith('area:')))){
      const wait=tab==='area'||tab==='saved'||tab==='topics';
      if(wait)note.textContent='טוענים מקומות…';
      const loading=geography().then(()=>{
          if(ticket!==sequence)return;
          if(wait)note.textContent=geo||tab==='topics'?'':'אין כרגע מידע גאוגרפי זמין לרשות זו.';
          updateWatch();
        });
      if(wait){await loading;if(ticket!==sequence)return;}
    }
    if(tab==='finance'){
      search.placeholder=search.getAttribute('aria-label');
      label('כסף ומימון','מאיפה מגיע הכסף, למה הוא מיועד ומה כבר בוצע?');
      const additions=reviewedUpdates(null,normalize(term),tab);
      reviewedGroup(feed,'מה הובטח ומה בוצע?',additions,'money');
      const items=financeMatches(funds,term,normalize);
      const grid=node('div','','rh-insight-grid');
      for(const item of items)grid.append(financeCard(item));
      if(!items.length&&!additions.length)feed.append(node('p',funds.length?'לא נמצאה התאמה. נסו שם מיזם או מספר מלא.':'אין מידע כספי מקושר במהדורה הזאת.','rh-empty'));
      else if(items.length)feed.append(grid);
    }else if(tab==='officials'){
      search.placeholder=search.getAttribute('aria-label');
      label('מי במועצה','בחרו שם כדי לראות מה נאמר, מה הוחלט ואילו משימות הוטלו על בעלי התפקידים.');
      const related=new Set();
      if(term)for(const [key,actions] of directory.byActor)
        if(nameForms(directory,key).some(name=>normalize(name).includes(normalize(term))))
          for(const a of actions)related.add(a.record);
      const links=reviewedRows().flatMap(e=>{
        if(e.sections.has(tab)&&reviewedMatches(e,normalize(term)))return [reviewedLink(e)];
        if(e.v.decisions.some(d=>related.has(d.id)))return [reviewedLink(e,'לפי החלטה קשורה')];
        return [];
      });
      reviewedGroup(feed,'בדיקות הקשורות לפעילות במועצה',links);
      const results=node('div','','rh-directory');
      renderDirectory(directory,term,results,node,key=>link(publicNames[key],route(null,'official',key),'rd-name'));
      feed.append(results);
    }else if(tab==='insights'){
      search.placeholder=search.getAttribute('aria-label');
      if(!filter)reviewedGroup(feed,'בדיקת טענות ומקורות',reviewedUpdates(null,normalize(term),tab),'check');
      showInsights();
    }else if(tab==='home'&&!term){
      overview();
    }else if(term&&tab!=='area'&&tab!=='projects'){
      match??=readerSearch([...questions,...rows]);
      const scoped=tab==='topics'||(tab==='recent'&&Boolean(filter));
      const {hits,decisionOnly}=match(term);
      const browsing=tab==='topics'&&(!filter||index.labels.has(filter));
      const candidates=browsing&&filter?topicSubjects(filter).items.map(item=>item.issue):issues;
      const project=(!scoped||browsing)&&!decisionOnly&&namedProject(candidates,term,data.events,evidence);
      const phrase=normalize(term);
      const suggestions=browsing&&!decisionOnly&&!readerQuestion(term)&&phrase.length>=3?
        candidates.filter(i=>i!==project&&normalize(i.title).includes(phrase)&&hasNumbers(normalize(i.title),phrase.match(/\d+/g)||[])):[];
      let results=!scoped?hits:hits.filter(({row})=>tab==='topics'?
        row.kind!=='record'&&inSubject(row):row.kind==='record'&&index.byRecord.get(row.id)?.includes(filter));
      const heading=scoped?(filter==='stories'?'בין נושאים':index.labels.get(filter)||'תוצאות לפי נושא'):'תוצאות במאגר';
      const broader=tab==='home'&&!decisionOnly&&normalize(term).length>=2?insightMatches():[];
      const words=normalize(term).split(' ');
      const officials=tab==='home'&&words.join('').length>=2 ?
        [...directory.byActor.keys()].filter(key=>nameForms(directory,key)
          .some(name=>words.every(word=>normalize(name).includes(word)))) : [];
      const funding=tab==='home'?financeMatches(funds,term,normalize,true):[];
      const localHits=!decisionOnly&&phrase.length>=2&&(!scoped||tab==='topics')?
        reviewedRows().filter(e=>(!scoped||!filter||filter==='all'||e.keys.has('topic:'+filter))&&reviewedMatches(e,phrase))
          .sort((a,b)=>Number(wording(b.q.title)===wording(term))-Number(wording(a.q.title)===wording(term)))
          .map(e=>reviewedLink(e)):[];
      if(localHits.length)results=results.filter(({row})=>!localHits.some(a=>a.dataset.investigation===row.id&&
        wording(guide.entries.get(row.id).q.title)===wording(row.title)));
      const count=localHits.length+results.length+Number(!!project)+suggestions.length+broader.length+officials.length+funding.length;
      const caption=label(heading,count===1?'תוצאה אחת':count+' תוצאות');
      if(scoped)caption.append(button('חיפוש בכל המאגר',()=>choose('home','',null,term)));
      else{
        if(!funding.length&&numberedAddress(term))caption.append(button('חיפוש כתובת במפה',()=>locate(term),'rh-address'));
        feed.append(button('קבלת תשובה ממסמכי הרשות',()=>openSearch(false),'rh-more'));
      }
      if(localHits.length){
        const list=node('div','','rh-list');list.append(...localHits);feed.append(list);
      }
      for(const item of funding)feed.append(financeLink(item));
      for (const key of officials) feed.append(link(publicNames[key]+' · '+(directory.roles.get(key)?.title||'פעילות ציבורית מתועדת'),route(null,'official',key),'rh-question'));
      if(project)feed.append(projectView(project));
      if(suggestions.length){
        const group=node('details','','rh-alternate rh-search-subjects');
        group.open=!project&&suggestions.length<=3;
        group.append(node('summary','סקירות לפי שם ('+suggestions.length+')'));
        list(suggestions,projectView,undefined,group);
        feed.append(group);
      }
      for(const entry of broader)feed.append(insightLink('התמונה הרחבה · '+entry.title,entry.id,'rh-question rh-insight-hit'));
      // Geography is optional. Keep text results usable while it loads,
      // and ignore late responses after the resident changes city or query.
      if(!scoped&&!decisionOnly){
        const section=node('details','','rh-secondary rh-map-results');
        section.hidden=true;
        feed.append(section);
        geography().then(()=>{
          if(ticket!==sequence||!maps)return;
          const extra=index.extraMaps(results.map(h=>h.row),maps.search(term));
          if(!extra.length)return;
          const total=count+extra.length;
          caption.querySelector('p').textContent=total===1?'תוצאה אחת':total+' תוצאות';
          section.hidden=false;
          section.open=!count||extra[0].exact;
          section.append(node('summary','שאלות ומקומות במפה ('+extra.length+')'));
          if(!count)feed.querySelector('.rh-empty')?.remove();
          list(extra,({row,feature})=>{
            const a=questionView(row,true);
            a.prepend(node('small',feature?'במפה · '+feature:'שאלה על המפה'));
            return a;
          },undefined,section);
        });
      }
      if(!results.length&&count)return;
      list(results,h=>{const item=h.row.kind==='record'?rowView(h.row):questionView(h.row);
        trackQuestionChoice(item,h.row);
        if(h.similar)item.prepend(node('small','התאמה חלקית'));return item;});
    }else if(tab==='recent'){
      const subjects=[...index.labels].filter(([id])=>rows.some(r=>index.byRecord.get(r.id)?.includes(id)));
      const heading=label('כל ההחלטות');
      topicFilter(heading,subjects);
      if(filter&&index.labels.has(filter))heading.append(button('חזרה לנושא',()=>choose('topics',filter),'rh-back'));
      const items=rows.filter(r=>!filter||index.byRecord.get(r.id)?.includes(filter));
      if(filter)feed.append(saveControl('topic:'+filter,revision(items),index.labels.get(filter)));
      list(items,rowView,'אין כרגע החלטות להצגה ברשות זו.');
    }else if(tab==='topics'){
      topicView();
      if(!filter)reviewedGroup(feed,'שאלות ומועדי השתתפות',reviewedUpdates(null,null,tab),'takepart');
    }else if(tab==='projects'){
      const heading=label(term?'תוצאות בחיפוש סקירות':'כל הסקירות',term?'':issues.length+' נושאים למעקב');
      heading.append(button('לכל הנושאים',()=>choose('topics'),'rh-back'));
      topicFilter(heading,projectFilters);
      const projects=projectMatches();
      if(!term)projects.sort((a,b)=>Number(updated.has('project:'+b.id))-Number(updated.has('project:'+a.id)));
      list(projects,projectView);
      if(!filter)feed.append(...reviewedUpdates(null,normalize(term),tab));
    }else if(tab==='area'){
      await areaView();
      // A citywide place assignment never establishes that a pin or parcel is affected.
      if(!filter&&!term&&guide){
        const general=reviewedRows().filter(e=>e.sections.has('area')&&!e.locations.size&&
          ![...e.keys].some(k=>k.startsWith('area:')));
        if(general.length&&!areaPanel.querySelector('[data-city-places]')){
          const box=node('section');box.dataset.cityPlaces='';
          reviewedGroup(box,'עוד מקומות ברשות',general.map(e=>reviewedLink(e)),'places');
          areaPanel.append(box);
        }
      }
    }else{
      label('המעקב שלי','עדכונים בביקור הבא בדפדפן הזה. נשמרים רק בחירות המעקב וסימוני הקריאה.');
      questionUpdates();
      const items=saved.entries().sort(([a],[b])=>Number(updated.has(b))-Number(updated.has(a)));
      if(!items.length)feed.append(node('p',insights.length?'אפשר לעקוב אחרי מגמה, אירוע, החלטה, פרויקט, נושא או אזור.':'בחרו מעקב בהחלטה, בפרויקט, בנושא או באזור שמעניין אתכם.','rh-empty'));
      for(const [key] of items){
        const id=key.slice(key.indexOf(':')+1), isArea=key.startsWith('area:');
        if(key.startsWith('published:')){
          const q=data?.menu_questions.find(q=>q.city===current&&q.kind==='question'&&q.id===id&&!q.detail?.awaiting_source_review);
          const card=node('article','','rh-project');
          card.append(saveControl(key,null,q?.title||'השאלה'));
          if(q){
            const heading=node('strong'),answer=questionView(q,true);
            answer.className='rh-project-title';heading.append(answer);card.append(heading);
          }
          else card.append(node('strong','השאלה אינה זמינה במהדורה הזו.'));
          feed.append(card);continue;
        }
        if(key.startsWith('question:')&&guide?.entries.has(id)){
          feed.append(watchedQuestion(id));continue;
        }
        if(key.startsWith('finance:')){
          const item=funds.find(i=>i.id===id);
          if(item)feed.append(financeCard(item));
          else{
            const card=node('article','המידע הכספי אינו זמין במהדורה הזו.','rh-project');
            card.append(saveControl(key,null,'המימון'));feed.append(card);
          }
          continue;
        }
        if(key.startsWith('insight:')){
          const entry=insights.find(item=>item.id===id);
          if(entry)feed.append(insightCard(entry));
          else{
            const card=node('article','הסקירה אינה זמינה במהדורה הזו.','rh-project');
            card.append(saveControl(key,null,'הסקירה'));feed.append(card);
          }
          continue;
        }
        if(key.startsWith('decision:')){
          const row=rows.find(r=>r.id===id);
          const card=row?rowView(row):node('article','ההחלטה אינה זמינה כעת','rh-row');
          const remove=button('הסרה מהמעקב',()=>{
            if(saved.save(key,null))render();
            else notice.textContent='השמירה אינה זמינה בדפדפן הזה.';
          },'rh-follow');
          remove.setAttribute('aria-label','הסרה מהמעקב · '+(row?.title||'החלטה'));
          card.append(remove);
          feed.append(card);
          continue;
        }
        const project=key.startsWith('project:')&&issues.find(i=>i.id===id);
        if(project){feed.append(projectView(project));continue;}
        const zone=isArea&&decisionZones(geo).get(id);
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
  const addressChoices=node('div','','rh-addresses');
  addressChoices.setAttribute('role','status');
  feed.before(addressChoices);
  function cancelLookup(){
    lookup?.abort();
    lookup=null;
    addressChoices.replaceChildren();
  }
  function clearLocationText(){
    cancelLookup();
    search.value=term='';
  }
  function localText(value){
    let text=String(value||'').replace(/[\u200e\u200f]/g,'').replace(/,/g,' ').trim().replace(/\s+/g,' ');
    const local=collection?.municipalities.find(c=>c.id===current);
    for(const cityName of [city.selectedOptions[0]?.textContent,local?.name]){
      if(!cityName)continue;
      if(text.toLowerCase().endsWith(' '+cityName.toLowerCase()))text=text.slice(0,-cityName.length).trim();
      if(text.toLowerCase().startsWith(cityName.toLowerCase()+' '))text=text.slice(cityName.length).trim();
    }
    return text;
  }
  function numberedAddress(value){
    return !readerQuestion(value)&&/^(?:[\p{L}״"'׳’.\-־–]+\s+){1,6}\d{1,4}[\p{L}]?$/u.test(localText(value));
  }
  function mapCandidate(c){
    // GovMap autocomplete supplies Web Mercator points. Check the published
    // city boundary in that CRS before asking the existing converter for ITM.
    const point=/^POINT\s*\(\s*([-+\d.e]+)\s+([-+\d.e]+)\s*\)$/i.exec(c.shape||'');
    if(!point||!c.text||!geo?.local_map?.search_bounds)return;
    const x=Number(point[1]),y=Number(point[2]);
    if(!Number.isFinite(x)||!Number.isFinite(y))return;
    const inside=rings=>rings&&window.MunicipalMapFocus.insideRings(x,y,rings);
    if(!inside(geo.local_map.search_bounds)&&!inside(geo.local_map.national_search_bounds))return;
    return {label:c.text,type:c.type,partial:c.partial_match,original:c.originalText,
      lon:x/6378137*180/Math.PI,lat:Math.atan(Math.sinh(y/6378137))*180/Math.PI};
  }
  async function locate(query,keepMatches=false){
    clearTimeout(timer);
    cancelLookup();
    const request=lookup=new AbortController();
    const valid=()=>lookup===request && !home.hidden;
    const show=text=>addressChoices.replaceChildren(node('p',text));
    const failed=()=>{
      if(!valid())return;
      if(tab!=='area'){cancelLookup();return;}
      show('לא ניתן לחפש כתובת כרגע. אפשר לנסות שוב או לסמן נקודה במפה.');
      lookup=null;
    };
    const get=async(url,options)=>{
      const controller=new AbortController();
      request.signal.addEventListener('abort',()=>controller.abort(),{once:true});
      const timer=setTimeout(()=>controller.abort(),2800);
      try{
        const response=await fetch(url,{...options,signal:controller.signal});
        if(!response.ok)throw Error('Map lookup failed');
        return await response.json();
      }finally{clearTimeout(timer);}
    };
    async function select(place){
      if(!valid())return;
      show('ממקמים את הסיכה…');
      try{
        const pin=place.pin||await get('/context-api/map-center?'+new URLSearchParams({x:place.lon,y:place.lat}));
        if(!valid())return;
        const inside=rings=>rings&&window.MunicipalMapFocus.insideRings(pin.x,pin.y,rings);
        if(!drawArea||!Number.isFinite(pin.x)||!Number.isFinite(pin.y)||
          (!inside(geo.local_map.itm_bounds)&&!inside(geo.local_map.national_bounds)))throw Error('Outside local map');
        cancelLookup();
        selection.pin={x:pin.x,y:pin.y};
        if(place.area){
          selection.pin.area=place.area;
          selection.pin.links=(place.area.role_links||[]).filter(link=>/^https:\/\//i.test(link.href));
        }
        selection.radius=selection.preset??500;
        selection.label=place.label+(place.type==='street'?' · רחוב בלבד':place.type==='facility'?' · מיקום המוסד':'');
        search.value=place.label;
        search.blur();
        drawArea();
      }catch{failed();}
    }
    function showArea(){
      tab='area';filter=term='';pageSize=12;
      search.placeholder='כתובת, רחוב או מקום';
      home.scrollTop=0;
      show('מחפשים במפה…');
      return render();
    }
    const input=localText(query);
    const searchText=input+' '+city.selectedOptions[0].textContent.trim();
    const localMap=()=>window.MunicipalMapFocus?.activeLocalMap?.()??(window.readerMapProvider==='local');
    try{
      const [online]=await Promise.all([
        localMap()?null:get('https://www.govmap.gov.il/api/search-service/autocomplete',{
          method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({searchText,language:'he',isAccurate:false,maxResults:10})
        }).catch(()=>null),keepMatches?geography():showArea(),import('/map-focus.js?v=27')
      ]);
      if(!valid())return;
      if(!geo)throw Error('Map unavailable');
      if(!localMap()&&(!online||online.provider_error))window.municipalDiagnostic?.('autocomplete_failed');
      const places=online&&!online.provider_error&&!localMap()?online:
        await (await import('/local-geography.js')).localSearch(input,current,geo);
      if(!valid())return;
      const hits=(places.results||[]).map(mapCandidate).filter(Boolean);
      const numbered=numberedAddress(query);
      const exact=hits.filter(p=>!p.partial&&(!numbered||p.type==='address')&&
        [p.label,p.original].some(s=>s&&normalize(localText(s))===normalize(input)));
      // A permit title can contain a street and house number. Keep those
      // results unless the provider actually confirms the submitted address.
      if(keepMatches){
        if(exact.length!==1){cancelLookup();return;}
        await showArea();
        if(!valid())return;
      }
      if(!drawArea)throw Error('Map unavailable');
      if(exact.length===1)return select(exact[0]);
      const options=places.local?places.suggestions:hits.length?hits:(places.suggestions||[]).map(mapCandidate).filter(Boolean);
      if(!options.length){
        show(places.missingStreets?'נתוני הרחובות אינם זמינים. סמנו נקודה במפה.':'לא נמצא מקום מתאים ביישוב. בדקו את הכתובת או סמנו נקודה במפה.');
        lookup=null;return;
      }
      if(places.local)show(options.some(p=>p.type==='facility')?'חיפוש מקומי · מיקום המוסד לפי כתובת שפורסמה. אין מידע על הכניסה לבניין.':numbered&&options.some(p=>p.type==='street')?'חיפוש מקומי · מספר הבית לא אומת. בחרו רחוב או סמנו נקודה במפה.':'חיפוש מקומי · בחרו מקום או סמנו נקודה במפה.');
      else show(numbered?'לא זוהה מספר בית חד־משמעי. בחרו מיקום להצגה במפה.':'בחרו מקום להצגה במפה');
      for(const place of options){
        const type=place.type==='street'?'רחוב בלבד':place.type==='address'?'כתובת':place.type==='area'?'אזור':place.type==='facility'?'מיקום המוסד':'מקום';
        addressChoices.append(button(place.label+' · '+type,()=>select(place),'rh-address'));
      }
    }catch{failed();}
  }
  function openSearch(address){
    if(!search.value.trim())return search.focus();
    if(!collection)return;
    clearTimeout(timer);
    navigate(route(),{query:search.value.trim(),address});
  }
  let timer;
  search.oninput=()=>{
    clearTimeout(timer);
    cancelLookup();
    if(tab==='area')return;
    timer=setTimeout(()=>{term=search.value.trim();pageSize=12;render();},240);
  };
  get('form').onsubmit=async e=>{
    e.preventDefault();clearTimeout(timer);
    term=search.value.trim();
    if(!term){render();return search.focus();}
    if(!collection)return;
    if(guide&&tab==='home'){
      const exact=reviewedRows().filter(e=>wording(e.q.title)===wording(term));
      if(exact.length===1)return reviewedLink(exact[0]).click();
      if(exact.length>1)return render();
    }
    if(tab==='home'&&wording(term)){
      const exact=questions.filter(q=>q.kind==='question'&&wording(q.title)===wording(term));
      if(exact.length===1)return questionView(exact[0]).click();
    }
    if(tab==='reviewed')return openSearch(false);
    if(tab==='area'){
      // An exact stop number is local to the available edition. Do not send
      // it as an address or guess a street from the number alone.
      if(/^\d+$/.test(term)){
        const requested=term;
        await prepareMap();
        if(tab!=='area'||search.value.trim()!==requested)return;
        if(areaPanel.querySelector('.placeDirectory')?.selectStop(requested))return;
      }
      return locate(term);
    }
    // Typing only filters the catalogue. A deliberate home submission asks
    // across the city, even for questions that end with a year or lot number.
    if(tab==='home'){
      const wording=text=>text.trim().replace(/\?$/,'').trim().replace(/\s+/g,' ');
      if(readerQuestion(term)||answerMenu(current).some(r=>r.questions.some(q=>wording(q)===wording(term))))return openSearch(false);
      // Keep an exact directory lookup in the catalogue, including surname first.
      const tokens=text=>normalize(text).split(' ').sort().join(' ');
      const query=term, name=tokens(query), cityId=current;
      if(/\d/.test(query)){
        const result=data||await catalogue();
        if(tab!=='home'||current!==cityId||term!==query||search.value.trim()!==query)return;
        const items=data?funds:financeIndex(result,collection,current);
        if(financeMatches(items,query,normalize,true).length)return render();
      }
      if([...Object.values(publicNames),...team.map(role=>role.alias)].some(value=>value&&tokens(value)===name)){
        const result=data||await catalogue();
        if(tab!=='home'||current!==cityId||term!==query||search.value.trim()!==query)return;
        const list=directory||result&&dutyIndex(result,collection,current);
        if(list&&[...list.byActor.keys()].some(key=>nameForms(list,key).some(value=>tokens(value)===name)))return render();
      }
    }
    if((tab==='home'||tab==='recent')&&!filter&&numberedAddress(term)){
      const {hits,decisionOnly}=readerSearch(rows)(term);
      if(!decisionOnly&&!hits[0]?.exact){
        const query=term;
        // A numbered parcel or planning cell can be present only in the
        // map catalogue. Keep its results and the explicit address action.
        await geography();
        if(search.value.trim()!==query||term!==query||home.hidden)return;
        if(maps?.search(query).length)return render();
        if(!hits[0]?.numberRank)return locate(term);
        await render();
        if(search.value.trim()!==query||term!==query||home.hidden||!data)return;
        if(!hits.some(h=>normalize(h.row.title).startsWith(normalize(query)+' '))&&
           !namedProject(issues,query,data.events,evidence))return locate(query,true);
        return;
      }
    }else if(tab==='home'){
      const query=term, cityId=current;
      const {hits,decisionOnly}=readerSearch(rows)(query);
      if(decisionOnly||hits[0]?.exact)return render();
      await Promise.all([geography(),render()]);
      if(home.hidden||tab!=='home'||current!==cityId||term!==query||search.value.trim()!==query)return;
      if(data&&namedProject(issues,query,data.events,evidence))return;
      if(maps?.search(query).some(hit=>hit.exact||hit.numberRank))return;
      return openSearch(false);
    }
    render();
  };
  const areaButton=home.querySelector('[data-tab=area]');
  for(const b of home.querySelectorAll('[data-tab]'))b.onclick=()=>{
    // Going straight to the map after typing an address is also a search.
    // Keep unrelated document searches out of the location service.
    const query=search.value.trim();
    if(b===areaButton&&collection&&numberedAddress(query))return locate(query);
    choose(b.dataset.tab);
  };
  get('updates').onclick=()=>choose('saved');
  areaButton.addEventListener('pointerenter',warmMap);
  areaButton.addEventListener('focus',warmMap);
  city.onchange=()=>{
    current=city.value;saved=subscriptions(current);geo=maps=null;geoCity='';
    discardMap();geoTask=null;
    selection={pin:null,radius:500,label:''};nearRecords.clear();
    history.replaceState(null,'','?'+new URLSearchParams({municipality:current}));
    arrange();choose('home');
    // The live archive already has this city's list. Avoid downloading the
    // whole multi-city dashboard on every change while browsing the selector.
    if(!liveArchive)prepareDashboard(current);
    warmMap();
  };
  note.textContent='טוענים החלטות…';
  try{
    const feedData=Promise.all([fetch('/api/presentation?research=1&progress_preview=1').then(async r=>[await r.json(),identity(r)]),
      fetch('/municipality-menu.json').then(r=>r.json()).catch(()=>({}))]);
    // Start the main document in parallel with the feed, even on a slow connection.
    prepareDashboard(current);
    const [[published,presentation],menu]=await feedData;
    collection=published;
    data=await catalogue();
    if(data)bindContent(data,await editorial,presentation,data.editorial.identity);
    const cities=collection.municipalities.filter(c=>c.episode_count||(liveArchive&&c.source_count)||collection.episodes.some(r=>r.municipality_id===c.id));
    for(const c of cities)city.add(new Option(menu.municipalities?.[c.id]?.name_he||collection.hebrew_presentation?.municipalities?.[c.id]||c.name,c.id));
    if(!cities.some(c=>c.id===current))current=cities[0]?.id||current;
    city.value=current;saved=subscriptions(current);
    connectCityPicker(city,()=>current);
    arrange();
    search.disabled=get('form').querySelector('button').disabled=false;
    const prior=history.state?.feed;
    const section=homeSection();
    if(section){
      tab=section.tab;filter=section.filter;
    }else if(prior&&(prior.tab==='recent'||(prior.tab==='reviewed'&&answerMenu(current).length)||[...home.querySelectorAll('[data-tab]')].some(b=>b.dataset.tab===prior.tab))){
      tab=prior.tab;filter=prior.filter;pageSize=prior.pageSize;
      search.placeholder=tab==='area'?'כתובת, רחוב או מקום':search.placeholder;
    }
    if(!section&&!prior&&localEntry){tab='area';search.placeholder='כתובת, רחוב או מקום';}
    if(preparedCity!==current)prepareDashboard(current);
    await render();
    if(prior)home.scrollTop=prior.top;
    // After first paint, prepare the local map while someone reads the
    // homepage. Reuse this instance; never save addresses or provider tiles.
    setTimeout(warmMap,1100);
    window.addEventListener('pageshow',e=>{if(e.persisted){saved=subscriptions(current);render();}});
    window.addEventListener('storage',e=>{
      if((e.key==='reader.follows.v1.'+current||e.key===guide?.stateKey)&&!home.hidden){saved=subscriptions(current);render();}
    });
  }catch{
    note.replaceChildren('רשימת ההחלטות לא נטענה. ',button('טעינה מחדש',()=>location.reload()));
  }
}
