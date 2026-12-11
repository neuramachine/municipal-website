const assert = require('node:assert/strict');
const { chromium, webkit } = require('playwright');

const rehab = 'intake-kz-rehab-planning';
const tax = 'intake-kz-arnona-implementation';
const telAvivStart = 'archive-s7-ta35-581';
const cases = [
  {menu:'resident', id:'katzrin/tax:deadline', start:rehab, linked:tax, related:'intake-kz-therapy-pool'},
  {menu:'council', id:'katzrin/tax:filing-year', start:rehab, linked:tax, phone:true},
  {menu:'council', id:'katzrin/rehab:funding-conflict', start:rehab, linked:rehab, related:rehab},
  {menu:'resident', id:'renter-area-01', start:rehab, linked:rehab},
  {menu:'resident', id:'city-question:tel-aviv:update', start:telAvivStart, linked:'archive-s7-ta35-583', city:'tel-aviv', native:true},
  {menu:'council', id:'city-question:tel-aviv:money', start:telAvivStart, linked:'archive-s7-ta35-593', city:'tel-aviv', native:true, escape:true},
  {menu:'resident', id:'city-question:tel-aviv:mapped-services', start:telAvivStart, linked:telAvivStart, city:'tel-aviv', native:true},
];
const nativeDetailsCases = [
  {menu:'resident', id:'city-question:ar-ara:daily', start:'archive-s7-ar25b-1', linked:'archive-s7-ar25c-4.2', city:'ar-ara', native:true},
  {menu:'council', id:'citizen:ARCHIVE-S7-AR25B:q1', start:'archive-s7-ar25c-4.2', linked:'archive-s7-ar25b-1', city:'ar-ara', native:true, phone:true},
];

async function check(browser, scenario, openDetails = false) {
  const page = await browser.newPage(scenario.phone
    ? { viewport:{width:390,height:844}, hasTouch:true, isMobile:true }
    : { viewport:{width:1440,height:960} });
  page.setDefaultTimeout(16000);
  const errors = [];
  const newDocuments = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    if (request.resourceType() === 'document' && /\/municipalities\/ask|\/progress-timeline\//.test(request.url())) newDocuments.push(request.url());
  });
  try {
    await page.route(url => url.hostname !== '127.0.0.1', route => route.abort());
    const city = 'municipality-'+(scenario.city || 'katzrin');
    const url = new URL('http://127.0.0.1:8769/progress-timeline/');
    url.search = new URLSearchParams({research:'1', municipality:city, view:'records',
      record:scenario.start, scope:'record:'+scenario.start, event:'record-'+scenario.start, search_label:'החלטה לבדיקה'});
    await page.goto(url.href,{waitUntil:'domcontentloaded'});
    const frame = page.frameLocator('main > iframe');
    const panel = frame.locator('.timelinePanel[data-progress-view]');
    const reader = frame.locator('#narrative-timeline-detail');
    const menu = frame.locator('#pt-'+scenario.menu+'-questions');
    const question = menu.locator('[data-menu-id="'+scenario.id+'"]');
    const summary = menu.locator('summary');
    const dialog = frame.locator(scenario.native ? '#question-answer-dialog' : '#pt-dialog');
    const currentRecord = scenario.related || scenario.start;
    await panel.waitFor({timeout:45000});
    if (scenario.related) {
      await panel.getByRole('button',{name:'החלטות קשורות',exact:true}).click();
      if (scenario.related !== scenario.start) {
        await frame.locator('#narrative-story-picker [data-item-kind="record"][data-item-id="'+scenario.related+'"] strong').click();
        await panel.locator('.pt-modes > button[aria-controls="pt-content"][aria-pressed="true"]').waitFor();
        await panel.getByRole('button',{name:'החלטות קשורות',exact:true}).click();
      }
    }
    await page.waitForURL(route => route.searchParams.get('event') === 'record-'+currentRecord);
    await summary.click();
    const subject = await question.evaluate(link => link.closest('[data-subject]').dataset.subject);
    await menu.locator('button.pt-subject-choice[data-subject="'+subject+'"]').click();
    const snapshot = () => panel.evaluate(section => {
      const strip = document.getElementById('narrative-timeline');
      const active = strip.querySelector('.nTimelineEvent:is([aria-pressed="true"],[aria-current="true"])');
      const reader = document.getElementById('narrative-timeline-detail');
      const heading = document.getElementById(section.getAttribute('aria-labelledby'));
      return {
        record:reader.dataset.episodeId,
        event:active?.dataset.eventId,
        scope:strip.dataset.scope,
        mode:section.dataset.progressView,
        heading:heading.textContent.trim(),
        reading:document.getElementById('narrative-toggle-reading').getAttribute('aria-expanded'),
        search:document.getElementById('ask-question').value,
        steps:[...(section.dataset.progressView === 'progress' ? section.querySelectorAll('.pt-stage') : strip.querySelectorAll('.nTimelineEvent'))]
          .map(item => item.textContent.trim()),
        visible:getComputedStyle(heading).visibility === 'visible',
      };
    });
    const before = await snapshot();
    const startingRoute = new URL(page.url());
    assert.equal(before.record,currentRecord);
    if (scenario.related) assert.equal(before.mode,'native');
    assert.equal(before.visible,true);

    const count = newDocuments.length;
    const title = (await question.textContent()).trim();
    await question.click();
    const close = dialog.locator('.qaClose');
    await close.waitFor();
    assert.equal(await close.textContent(),'סגירה');
    assert.equal((await dialog.locator('h2').first().textContent()).trim(),title);
    assert.equal(await reader.getAttribute('data-episode-id'),scenario.linked);
    assert.equal(await frame.locator('#ask-question').inputValue(),title);

    if (openDetails) {
      await page.waitForURL(route => route.searchParams.get('event') === 'record-'+scenario.linked);
      const questionRoute = page.url();
      const openMore = dialog.getByRole('button',{name:'פרטים נוספים',exact:true});
      const details = frame.locator('body > #pt-dialog[data-view="timeline-details"]:modal');
      const sources = frame.locator('.pt-question-sources:not([hidden])');
      const questionHeading = dialog.getByRole('heading',{name:title,exact:true});
      const summaryLink = details.getByRole('link',{name:'מה ידוע ומה חסר?',exact:true});
      const issueSummary = frame.locator('#pt-dialog[data-view="summary"]:modal');
      await sources.waitFor();
      for (const audience of [scenario.menu, scenario.menu === 'resident' ? 'council' : 'resident']) {
        const reopened = frame.locator('#pt-'+audience+'-questions');
        await reopened.locator('summary').click();
        assert.equal(await reopened.evaluate(node => node.open),true);
        await questionHeading.waitFor();
        assert.equal(page.url(),questionRoute);
        await reopened.locator('summary').press('Escape');
        assert.equal(await reopened.evaluate(node => node.open),false);
        await questionHeading.waitFor();
      }
      for (const dismiss of ['click','Escape']) {
        await openMore.click();
        await details.locator('h2').filter({hasText:/^פרטים נוספים ·/}).waitFor();
        const detailsRoute = page.url();
        await summaryLink.click();
        await issueSummary.waitFor();
        assert.equal(await issueSummary.getByRole('link',{name:/^לנושא בגרף הראיות/}).count(),0);
        if (dismiss === 'click') await issueSummary.locator('.qaClose').click();
        else await issueSummary.locator('.qaClose').press(dismiss);
        await details.waitFor();
        await page.waitForURL(detailsRoute);
        assert.equal(await summaryLink.evaluate(node => node === document.activeElement),true);
        if (dismiss === 'click') await details.locator('.qaClose').click();
        else await details.locator('.qaClose').press(dismiss);
        await details.waitFor({state:'hidden'});
        await questionHeading.waitFor();
        await sources.waitFor();
        assert.equal(await openMore.evaluate(node => node === document.activeElement),true);
        await page.waitForURL(questionRoute);
        assert.equal(await reader.getAttribute('data-episode-id'),scenario.linked);
        assert.equal(await frame.locator('#ask-question').inputValue(),title);
      }
      console.log(browser.browserType().name(),scenario.menu,scenario.id,'› details returned to the same answer');
    }

    if (scenario.escape) await close.press('Escape');
    else await close.click();
    await close.waitFor({state:'hidden'});
    await page.waitForURL(route =>
      route.searchParams.get('record') === startingRoute.searchParams.get('record') &&
      route.searchParams.get('scope') === startingRoute.searchParams.get('scope') &&
      route.searchParams.get('event') === startingRoute.searchParams.get('event') &&
      route.searchParams.get('search_label') === startingRoute.searchParams.get('search_label') && !route.hash);
    assert.deepEqual(await snapshot(),before);
    if (scenario.phone && !scenario.native) {
      const dashboard = page.frames().find(child => new URL(child.url()).pathname === '/municipalities/ask');
      await dashboard.waitForFunction(() => {
        const title = document.getElementById('pt-title');
        const {top, bottom} = title.getBoundingClientRect();
        return top >= 0 && bottom <= window.innerHeight;
      });
    }
    assert.equal(newDocuments.length,count);
    assert.deepEqual(errors,[]);
    console.log(browser.browserType().name(),scenario.menu,scenario.id,'›',before.record+'/'+before.mode,'›',scenario.linked,'› restored');
  } finally {
    await page.close();
  }
}

(async () => {
  const desktop = await chromium.launch();
  const phone = await webkit.launch();
  try {
    for (const scenario of cases) await check(scenario.phone ? phone : desktop, scenario);
    await check(desktop,cases[0],true);
    await check(phone,cases[1],true);
    for (const scenario of nativeDetailsCases) await check(scenario.phone ? phone : desktop,scenario,true);
  } finally {
    await Promise.all([desktop.close(),phone.close()]);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
