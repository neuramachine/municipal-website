import {mountTimeline} from './timeline.js?v=94';

const frame = document.querySelector('iframe');
const dashboardPath = '/municipalities/ask';
const headerMenuAliases = {renters:'resident-questions', neighborhoods:'resident-questions', topics:'council-questions'};
const defaultCity = 'municipality-katzrin';
const defaultRecord = 'intake-kz-daliyot-head-acceptance';
const payload = fetch('./reviewed.json',{cache:'no-cache'}).then(response => {
  if (!response.ok) throw Error('research unavailable');
  return response.json();
}).catch(() => null);
let attached, surface, expected = '';
const welcome=document.getElementById('reader-welcome');
const dismiss=()=>{ if(welcome) welcome.hidden=true; };
window.addEventListener('reader-ready', dismiss);
setTimeout(dismiss, 25000);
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
  const data = await payload;
  if (attached !== doc || frame.contentDocument !== doc) return;
  if (!data) {
    const note = doc.createElement('p');
    note.setAttribute('role', 'status');
    note.textContent = 'נתוני ציר ההתקדמות לא נטענו. הקשרים הקיימים זמינים. אפשר לטעון מחדש כדי לנסות שוב.';
    doc.querySelector('#timeline-title').after(note);
    return;
  }
  const css = doc.createElement('link');
  css.rel = 'stylesheet';
  css.href = '/progress-timeline/timeline.css?v=48';
  doc.head.append(css);
  const styles = doc.querySelector('link[href^="/reader.css"]');
  if (styles) doc.head.append(styles);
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
  surface = mountTimeline(doc, data, {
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
openDashboard();
