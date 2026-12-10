import {mountTimeline} from './timeline.js?v=19';

const frame = document.querySelector('iframe');
const dashboardPath = '/municipalities/ask';
const demo = new URLSearchParams({
  research: '1', municipality: 'municipality-tel-aviv', view: 'records',
  scope: 'record:archive-s7-ta35-585', event: 'record-archive-s7-ta35-579', record: 'archive-s7-ta35-585'
});
let editionTag, checkingEdition = false;
const payload = fetch('./reviewed.json',{cache:'no-cache'}).then(response => {
  if (!response.ok) throw Error('research unavailable');
  editionTag = response.headers.get('ETag');
  return response.json();
}).catch(() => null);
let attached, surface, expected = '';
const waiting = new WeakSet();

// Preserve the bookmarked question when a newly reviewed edition is published.
async function checkEdition() {
  if (!editionTag || checkingEdition || document.hidden) return;
  checkingEdition = true;
  try {
    const response = await fetch('./reviewed.json', {
      method:'HEAD', cache:'no-store', headers:{'If-None-Match':editionTag}
    });
    if (response.ok && response.headers.get('ETag') !== editionTag) location.reload();
  } catch {
    // Retry on the next foreground check after a network interruption.
  } finally { checkingEdition = false; }
}
document.addEventListener('visibilitychange',checkEdition);
window.addEventListener('focus',checkEdition);
setInterval(checkEdition,30000);

function params() {
  const result = location.search ? new URLSearchParams(location.search) : new URLSearchParams(demo);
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
  expected = key(p);
  p.set('progress_preview','1');
  attached = surface = null;
  frame.contentWindow.location.replace(dashboardPath + '?' + p);
}
function writeDetail(kind, id, replace = false) {
  const url = new URL(location.href);
  url.hash = kind ? new URLSearchParams([[kind, id]]) : '';
  if (location.href !== url.href) {
    const previous = kind && !replace ? location.hash : '';
    history[replace ? 'replaceState' : 'pushState']({previousDetail:previous}, '', url);
  }
  surface?.restore();
}
function readDetail() {
  const detail = new URLSearchParams(location.hash.slice(1));
  const [kind,city] = [...detail][0] || [];
  // Links copied from the former collection windows open the individual items
  // in the header. Preserve the selected decision and the browser's Back entry.
  const menu = {renters:'resident-questions', neighborhoods:'resident-questions', topics:'council-questions'};
  if (!city || !Object.hasOwn(menu,kind)) return detail;
  const url = new URL(location.href);
  const migrated = new URLSearchParams([[menu[kind],city]]);
  url.hash = migrated.toString();
  history.replaceState(history.state,'',url);
  return migrated;
}
async function attach() {
  const doc = frame.contentDocument;
  if (!doc || doc === attached || doc.location.pathname !== dashboardPath) return;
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
  css.href = '/progress-timeline/timeline.css?v=12';
  doc.head.append(css);
  surface = mountTimeline(doc, data, {
    detail: readDetail,
    open: writeDetail,
    canGoBack: () => Boolean(history.state?.previousDetail),
    back: () => history.back(),
    href: (query, kind, id) => {
      const url = new URL(location.pathname, location.origin);
      const publicQuery = new URLSearchParams(query);
      publicQuery.delete('progress_preview');
      url.search = publicQuery.toString();
      if (kind) url.hash = new URLSearchParams([[kind, id]]);
      return url.href;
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
  const doc = frame.contentDocument;
  if (!doc || doc.location.pathname !== dashboardPath || key(doc.location.search) !== key(params())) openDashboard();
  else surface?.restore();
});
window.addEventListener('hashchange', () => surface?.restore());
openDashboard();
