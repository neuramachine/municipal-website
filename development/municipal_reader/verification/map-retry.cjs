'use strict';
const assert = require('node:assert/strict');

// Only the provider's own canceled catalogue GET can trigger a replay.
// Application errors, HTTP failures and failed UI assertions always propagate.
function cancelledCatalogue(origin, reason) {
  return origin === 'https://www.govmap.gov.il' &&
    reason?.name === 'CanceledError' && reason.message === 'canceled' &&
    reason.code === 'ERR_CANCELED' && reason.isAxiosError === true &&
    reason.__CANCEL__ === true && reason.config?.signal?.aborted === true &&
    reason.config.method === 'get' &&
    reason.config.url?.split('?')[0].endsWith('/layers-catalog/baseLayers');
}

// A successful second response must never hide an HTTP failure on the first
// GET. A cancelled request has no HTTP status and is handled separately by
// the existing rejection and page-error checks. Never print the query string.
function observeCatalogue(page, errors, log) {
  const start = Date.now();
  function record(request, status) {
    const url = new URL(request.url());
    if (url.origin !== 'https://www.govmap.gov.il' ||
        url.pathname !== '/api/layers-catalog/baseLayers' || request.method() !== 'GET') return;
    const kind = url.searchParams.has('apiToken') ? 'authenticated' : 'public';
    log?.(Date.now()-start, 'ms catalogue', kind, status);
    if (typeof status === 'number' && (status < 200 || status >= 300))
      errors.push(status + ' ' + kind + ' ' + url.pathname);
  }
  page.on('response', response => record(response.request(), response.status()));
  if (log) page.on('requestfailed', request => record(request, 'failed'));
}

async function verifiedWorkflow(label, run, errors, cancellations, reset) {
  assert.deepEqual(errors, []);
  const prior = cancellations.length;
  await run();
  if (errors.length && errors.length === cancellations.length - prior &&
      errors.every(error => error.split('\n')[0] === 'CanceledError: canceled')) {
    console.warn(label, 'GovMap catalogue canceled. Replaying once from the initial URL.', errors);
    errors.length = 0;
    await reset();
    assert.deepEqual(errors, []);
    await run();
  }
  assert.deepEqual(errors, []);
}

module.exports = {cancelledCatalogue, observeCatalogue, verifiedWorkflow};
