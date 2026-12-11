const assert = require('node:assert/strict');
const { chromium, webkit } = require('playwright');

const timeline = 'http://127.0.0.1:8769/progress-timeline/';
const opening = 'intake-kz-veteran-infrastructure-opening';
const budget = 'intake-kz-operating-budget';
const revision = 'intake-kz-revised-budget-2025';
const start = new URL(timeline);
start.search = new URLSearchParams({research:'1', municipality:'municipality-katzrin', view:'records',
  record:opening, scope:'record:'+opening, event:'record-'+opening});

async function check(engine, width) {
  const browser = await engine.launch();
  try {
    const page = await browser.newPage({viewport:{width,height:width === 390 ? 844 : 960}, hasTouch:width === 390});
    page.setDefaultTimeout(20000);
    const errors = [];
    const submitted = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route(url => url.hostname !== '127.0.0.1', route => route.abort());
    await page.route('**/context-api/ask', route => {
      submitted.push(route.request().postDataJSON());
      return route.fulfill({json:{status:submitted.length === 1 ? 'busy' : 'insufficient_evidence',
        results:[], statements:[], warnings:[], map_lookup:false}});
    });
    await page.route('**/context-api/geo-search?*', route =>
      route.fulfill({json:{govmap:{status:'ok', data:{results:[], suggestions:[]}}}}));
    await page.goto(start.href, {waitUntil:'domcontentloaded'});
    const frame = page.frameLocator('main > iframe');
    const input = frame.locator('#ask-question');
    const results = frame.locator('#municipal-menu-matches');
    const stage = frame.locator('#municipal-search-dropdown');
    const first = results.locator('[role=option]').first();
    const ready = () => results.waitFor({state:'attached'});
    await ready();

    const query = 'תקציב 2025';
    const leading = () => results.locator('[role=option]').evaluateAll(links => links.slice(0, 2).map(link => link.dataset.recordId));
    await input.fill(query);
    assert.deepEqual(await leading(), [budget, revision]);
    assert.equal(await first.getAttribute('data-kind'), 'decision');
    assert.equal(await stage.getAttribute('data-search-state'), 'local-results');
    const startUrl = page.url();
    // Track the embedded document as well as the outer URL to catch reloads.
    const searchDocument = await input.evaluateHandle(field => field.ownerDocument);
    await input.press('Enter');
    await frame.locator('#municipal-search-dropdown[data-search-state="busy"]').waitFor();
    const expected = {query, municipality:'municipality-katzrin', record:opening};
    assert.deepEqual(submitted, [expected]);
    assert.equal(page.url(), startUrl);
    assert(await input.evaluate((field, previous) => field.ownerDocument === previous, searchDocument));
    assert.equal(await input.inputValue(), query);
    assert(await stage.isVisible());
    assert.deepEqual(await leading(), [budget, revision]);
    // Mobile keyboards can submit the form. A retry must still go to RAG.
    await input.evaluate(field => field.form.requestSubmit());
    await frame.locator('#municipal-search-dropdown[data-search-state="insufficient_evidence"]').waitFor();
    assert.deepEqual(submitted, [expected, expected]);
    assert.equal(page.url(), startUrl);
    assert(await input.evaluate((field, previous) => field.ownerDocument === previous, searchDocument));
    assert(await stage.isVisible());
    assert.deepEqual(await leading(), [budget, revision]);
    await searchDocument.dispose();
    console.log(engine.name(), width, 'תקציב 2025 → Enter and form retry submit the original query to RAG in place');

    await input.press('ArrowDown');
    assert.equal(await input.getAttribute('aria-activedescendant'), await first.getAttribute('id'));
    await input.press('Enter');
    await page.waitForURL(url => url.searchParams.get('record') === budget);
    await ready();
    await frame.locator('#narrative-timeline-detail[data-episode-id="'+budget+'"]').waitFor({state:'attached'});
    console.log(engine.name(), width, 'Arrow Down then Enter opens the selected approval');

    await input.click();
    await input.fill('עדכון תקציב 2025');
    assert.equal(await first.getAttribute('data-record-id'), revision);
    console.log(engine.name(), width, 'עדכון תקציב 2025 → the revised 2025 budget');

    await input.fill('תקציב 2026');
    assert.equal(await first.getAttribute('data-record-id'), 'intake-kz-operating-budget-2026');
    console.log(engine.name(), width, 'תקציב 2026 → the 2026 budget decision');

    await input.fill('פרוטוקול 323');
    await results.locator('[data-record-id="'+opening+'"]').waitFor();
    assert.equal(await stage.getAttribute('data-search-state'), 'local-results');
    console.log(engine.name(), width, 'פרוטוקול 323 → decisions from that source');

    await input.fill('דליות 12');
    assert.equal(await stage.getAttribute('data-search-state'), 'address');
    await input.press('Enter');
    await stage.getByRole('button', {name:'חיפוש במסמכים', exact:true}).waitFor();
    assert.deepEqual(submitted, [expected, expected]);
    console.log(engine.name(), width, 'דליות 12 → Enter runs the address shortcut and shows the document fallback after an empty map response');
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

(async () => {
  await check(chromium, 1440);
  await check(webkit, 390);
})().catch(error => { console.error(error); process.exitCode = 1; });
