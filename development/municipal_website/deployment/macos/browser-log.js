// Only finite incident codes and per-operation random IDs leave the browser.
(() => {
  if (window.municipalDiagnostic) return;
  const page = location.pathname === '/municipalities/ask' ? 'dashboard' : 'reader';
  const seen = new Map();
  const reported = new WeakSet();
  // Limit bursts without going silent for the rest of a long-lived Reader tab.
  window.municipalDiagnostic = (event, id, elapsed = 0) => {
    try {
      const now = performance.now();
      for (const [key,at] of seen) {
        if (now-at < 60000) break;
        seen.delete(key);
      }
      id ||= crypto.randomUUID().replaceAll('-', '');
      const key = id + event;
      if (seen.has(key)) return id;
      if (seen.size >= 32) return;
      seen.set(key, now);
      // Independent of the release-pinned fetch wrapper. No retries or error reporting on this path.
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/_diagnostics/event');
      xhr.setRequestHeader('Content-Type', 'application/json');
      xhr.timeout = 3000;
      xhr.send(JSON.stringify({event, id, page, ms: Math.max(0, Math.min(3600000, Math.round(elapsed)))}));
      return id;
    } catch { /* Diagnostics never participate in rendering or recovery. */ }
  };
  function exception(value, code) {
    if (value && typeof value === 'object') {
      if (reported.has(value)) return;
      reported.add(value);
      if (value.name === 'AbortError') return;
    }
    window.municipalDiagnostic(code);
  }
  addEventListener('error', e => {
    if (e.target === window) exception(e.error, 'javascript');
    else if (['SCRIPT', 'LINK'].includes(e.target?.tagName)) {
      const src = e.target.src || e.target.href;
      if (!src || src.includes('/_diagnostics/')) return;
      // The gateway owns same-origin HTTP failures, even in browsers without responseStatus.
      if (new URL(src, location.href).origin !== location.origin) window.municipalDiagnostic('resource');
    }
  }, true);
  addEventListener('unhandledrejection', e => exception(e.reason, 'promise'));
})();
