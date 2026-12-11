const assert = require('node:assert/strict');
const { chromium, webkit } = require('playwright');

const start = 'http://127.0.0.1:8769/progress-timeline/?research=1&municipality=municipality-katzrin&view=records&record=intake-kz-veteran-infrastructure-opening';

async function check(engine, width) {
  const browser = await engine.launch();
  try {
    const page = await browser.newPage({viewport:{width,height:width === 390 ? 844 : 960}, hasTouch:width === 390});
    page.setDefaultTimeout(20000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route(url => url.hostname !== '127.0.0.1', route => route.abort());
    await page.route('**/context-api/ask', route => route.abort());
    await page.goto(start, {waitUntil:'domcontentloaded'});
    const frame = page.frameLocator('main > iframe');
    const input = frame.locator('#ask-question');
    const popup = frame.locator('#municipal-search-dropdown');
    const results = frame.locator('#municipal-menu-matches');
    const options = results.locator('[role=option]');
    const more = popup.getByRole('button', {name:'הצגת תוצאות נוספות', exact:true});
    const picker = frame.locator('#narrative-story-picker [data-item-kind=record]');
    const choose = option => width === 390 ? option.tap() : option.click();
    const current = () => options.evaluateAll(items => items.map(item => ({
      kind:item.dataset.kind, id:item.dataset.recordId, title:item.querySelector('strong').textContent
    })));
    const ready = () => results.waitFor({state:'attached'});
    await ready();
    const publishedIds = await picker.evaluateAll(items => items.map(item => item.dataset.itemId));
    assert(publishedIds.length > 20);

    await input.fill('תקציב');
    const budget = await current();
    assert.equal(budget[0].kind, 'category');
    assert(budget.some(item => item.kind === 'subject'));
    assert(budget.some(item => item.kind === 'topic'));
    const termsFirst = budget.findLastIndex(item => ['category','subject','topic'].includes(item.kind));
    const questionFirst = budget.findIndex(item => item.kind === 'question');
    assert(questionFirst < 0 || termsFirst < questionFirst);
    console.log(engine.name(), width, 'תקציב →', budget.slice(0, 5).map(item => item.kind + ' ' + item.title));

    await input.fill('החלטה');
    assert.equal(await popup.getAttribute('data-search-state'), 'browse-results');
    assert.equal(await options.count(), 20);
    assert(await popup.getByText('20 מתוך ' + publishedIds.length + ' תוצאות ברשות').isVisible());
    const initial = page.url();
    await input.press('Enter');
    assert.equal(page.url(), initial);
    for (let shown = 20; shown < publishedIds.length; shown += 20) {
      await more.click();
      assert.equal(await options.count(), Math.min(shown + 20, publishedIds.length));
    }
    assert.equal(await more.count(), 0);
    const decisions = await current();
    assert(decisions.every(item => item.kind === 'decision'));
    assert.deepEqual(decisions.map(item => item.id).sort(), publishedIds.sort());
    console.log(engine.name(), width, 'החלטה → all', decisions.length, 'published decisions across all pages');

    await input.fill('החלטות 2025');
    assert.equal(await popup.getAttribute('data-search-state'), 'local-results');
    const yearMatches = await current();
    assert(yearMatches.length > 0 && yearMatches.every(item => item.kind === 'decision'));
    console.log(engine.name(), width, 'החלטות 2025 → decision matches', yearMatches.length);

    await input.fill('תקציב שנתי');
    const subject = options.first();
    assert.equal(await subject.getAttribute('data-kind'), 'subject');
    const originalDashboard = await input.evaluateHandle(field => field.ownerDocument);
    const sameDashboard = () => input.evaluate((field, original) => field.ownerDocument === original, originalDashboard);
    const originalRecord = new URL(page.url()).searchParams.get('record');
    await choose(subject);
    await page.waitForURL(url => url.searchParams.get('q') === 'תקציב שנתי');
    await ready();
    const budgetId = 'intake-kz-operating-budget';
    const budgetCard = picker.locator('xpath=self::*[@data-item-id="'+budgetId+'"]');
    await budgetCard.waitFor({state:'attached'});
    assert(await sameDashboard());
    console.log(engine.name(), width, 'תקציב שנתי → subject result opens the matching list in place');

    await choose(input);
    await input.fill('תקציב 2025');
    const decision = options.locator('xpath=self::*[@data-record-id="'+budgetId+'"]');
    const title = await decision.locator('strong').textContent();
    await choose(decision);
    await page.waitForURL(url => url.searchParams.get('record') === budgetId && !url.searchParams.has('q'));
    const detail = id => frame.locator('#narrative-timeline-detail[data-episode-id="'+id+'"]');
    await detail(budgetId).waitFor({state:'attached'});
    assert.equal(await input.inputValue(),title);
    assert(await sameDashboard());
    await page.goBack();
    await page.waitForURL(url => url.searchParams.get('q') === 'תקציב שנתי');
    await budgetCard.waitFor({state:'attached'});
    assert(await sameDashboard());
    await page.goBack();
    await detail(originalRecord).waitFor({state:'attached'});
    assert(await sameDashboard());
    await page.goForward();
    await page.waitForURL(url => url.searchParams.get('q') === 'תקציב שנתי');
    assert(await sameDashboard());
    await originalDashboard.dispose();
    console.log(engine.name(), width, 'תקציב 2025 → budget decision, Back and Forward keep the same dashboard');

    await frame.locator('#narrative-municipality').selectOption('municipality-tel-aviv');
    assert.equal(await input.inputValue(), '');
    await input.fill('החלטה');
    const telAviv = await options.evaluateAll(items => items.map(item => ({
      city:new URL(item.href).searchParams.get('municipality'), kind:item.dataset.kind
    })));
    assert(telAviv.length > 12 && telAviv.every(item => item.city === 'municipality-tel-aviv' && item.kind === 'decision'));
    console.log(engine.name(), width, 'החלטה after changing municipality →', telAviv.length, 'Tel Aviv decisions on the first page');
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

(async () => {
  await check(chromium, 1440);
  await check(webkit, 390);
})().catch(error => { console.error(error); process.exitCode = 1; });
