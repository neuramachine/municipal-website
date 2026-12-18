// Only injected into the managed loopback Reader. Never submit a form or replay a search.
(() => {
  const pageVersion = document.currentScript.dataset.version;
  const badge = document.createElement('details');
  badge.id = 'reader-dev';
  badge.dir = 'ltr';
  badge.lang = 'en';
  badge.style.cssText = 'position:fixed;bottom:8px;left:8px;z-index:2147483646;background:#242438;color:white;padding:5px 9px;border-radius:9px;font:12px/1.55 system-ui;max-width:calc(100vw - 32px);box-shadow:0 2px 8px #0002';
  const title = document.createElement('summary');
  title.style.cursor = 'pointer';
  title.textContent = 'Dev';
  const info = document.createElement('div');
  info.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere;width:min(360px,80vw);max-height:55vh;overflow:auto;padding:8px 3px';
  badge.append(title, info);
  document.body.append(badge);

  const draftKey = 'reader-dev-draft';
  try {
    const draft = JSON.parse(sessionStorage.getItem(draftKey));
    sessionStorage.removeItem(draftKey);
    if (draft?.url === location.href && Date.now() - draft.at < 60000) {
      const restore = () => {
        const input = document.getElementById('rh-query');
        if (!input || input.disabled) return;
        clearInterval(timer);
        if (!input.value) input.value = draft.text;
        const home = document.getElementById('reader-home');
        if (home) home.scrollTop = draft.scroll;
      };
      const timer = setInterval(restore, 150);
      setTimeout(() => clearInterval(timer), 15000);
    }
  } catch {}

  const watched = new WeakSet();
  let quietAfter = 0;
  // The bottom corner holds the map sources and the phone return button.
  // Leave an explicitly opened inspector available during map checks.
  function syncBadge(){
    const doc=document.querySelector('main:not([inert]) > iframe')?.contentDocument;
    badge.hidden=!badge.open && !!doc?.body?.classList.contains('map-expanded');
    badge.style.bottom=8+(doc?.querySelector('.layoutSectionNav')?.offsetHeight||0)+'px';
  }
  badge.addEventListener('toggle',syncBadge);
  function protect(doc) {
    if (!doc || watched.has(doc)) return;
    watched.add(doc);
    doc.addEventListener('reader-map-layout',syncBadge,true);
    for (const kind of ['input','submit','click']) {
      doc.addEventListener(kind, () => {
        quietAfter = Date.now() + (kind === 'submit' ? 5000 : 1500);
      }, true);
    }
  }
  protect(document);
  const frame = () => document.querySelector('main > iframe')?.contentDocument;
  function safe() {
    if (Date.now() < quietAfter || document.querySelector('#reader-home[aria-busy=true]')) return false;
    // Some bookmarked queries select a question as part of dashboard startup.
    const query = new URLSearchParams(location.search);
    if (['q','question','citizen_question','search_label','answer'].some(k => query.has(k)) ||
        /(?:service-question|answer)=/.test(location.hash)) return false;
    for (const doc of [document, frame()]) {
      if (!doc) continue;
      if (doc.querySelector('[data-search-state="asking"],[data-search-state="answered"]:not([hidden]),dialog[open]')) return false;
      if (doc.activeElement?.matches('input,textarea,[contenteditable=true]')) return false;
      for (const input of doc.querySelectorAll('textarea,input:not([type=hidden])')) {
        if (input.id !== 'rh-query' && input.value !== input.defaultValue &&
            !['checkbox','radio','range','button','submit'].includes(input.type)) return false;
      }
    }
    const draft = document.getElementById('rh-query')?.value;
    if (draft) {
      try {
        sessionStorage.setItem(draftKey, JSON.stringify({url:location.href, text:draft, at:Date.now(),
          scroll:document.getElementById('reader-home')?.scrollTop}));
      } catch { return false; }
    }
    return true;
  }

  const git = v => (v.commit || 'unknown') + (v.dirty == null ? '' : v.dirty ? ' · modified' : ' · clean');
  let refreshing = false;
  async function check() {
    try {
      protect(frame());
      syncBadge();
      const res = await fetch('/_dev/reader', {cache:'no-store', headers:{'X-Reader-Tab':'1'}});
      if (!res.ok) throw Error();
      const {status, loaded, disk, error, port} = await res.json();
      if (!loaded) throw Error();
      const pending = status === 'ready' && loaded.version !== pageVersion;
      const label = pending ? 'waiting for idle' : status;
      title.textContent = 'Dev · ' + label;
      badge.style.background = status === 'failed' ? '#922636' : '#242438';
      info.textContent = [
        'Reader on 127.0.0.1:' + port,
        'Loaded Git  ' + git(loaded), 'Loaded source  ' + loaded.source,
        'Disk Git  ' + git(disk), 'Disk source  ' + disk.source,
        'Data  ' + loaded.release, 'Snapshot  ' + loaded.snapshot,
        'Web  ' + (loaded.web || 'off'), 'Ready  ' + loaded.time + ' · ' + loaded.seconds + ' s',
        'Last failure  ' + (error ? error.time + '  ' + error.message : 'none')
      ].join('\n');
      if (pending && safe()) {
        refreshing = true;
        location.reload();
      }
    } catch { title.textContent = 'Dev · disconnected'; }
    if (!refreshing) setTimeout(check, 1500);
  }
  check();
})();
