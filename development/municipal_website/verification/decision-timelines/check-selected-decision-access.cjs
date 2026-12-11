const assert = require('node:assert/strict');
const { chromium, webkit } = require('playwright');
const reviewed = require('../../site/progress-timeline/reviewed.json');

const origin = 'http://127.0.0.1:8769';
const city = 'municipality-katzrin';
const complaints = 'intake-kz-complaints-officer';
const dorm = 'intake-kz-dorm-first';
const dormRevision = 'intake-kz-dorm-revision';
const infrastructure = 'intake-kz-veteran-infrastructure-2025';
const story = 'katzrin/cross-topic:street-to-work';
const records = new Map(reviewed.records.map(record => [record.id,record]));
const issues = new Map(reviewed.issues.map(issue => [issue.id,issue]));

function recordUrl(record) {
  const url = new URL('/progress-timeline/',origin);
  url.search = new URLSearchParams({research:'1',municipality:city,view:'records',
    scope:'record:'+record,record,event:'record-'+record});
  return url;
}

async function checkSelectedView(page, app, panel) {
  await page.goto(recordUrl(dorm).href,{waitUntil:'domcontentloaded'});
  const modes = panel.locator('.pt-modes');
  const selected = modes.getByRole('button',{name:'ההחלטה שנבחרה',exact:true});
  const progress = modes.getByRole('button',{name:'ציר התקדמות',exact:true});
  const related = modes.getByRole('button',{name:'החלטות קשורות',exact:true});
  const stage = panel.locator('.pt-stage[aria-current="step"]');
  const fonts = (card,title,body) => card.evaluate((node,[titleSelector,bodySelector]) => {
    const heading = getComputedStyle(node.querySelector(titleSelector));
    const text = getComputedStyle(node.querySelector(bodySelector));
    return {title:Number.parseFloat(heading.fontSize),weight:heading.fontWeight,body:Number.parseFloat(text.fontSize)};
  },[title,body]);
  await stage.waitFor();
  const reference = await fonts(stage,'.pt-stage-title','.pt-excerpt');
  await stage.locator('.pt-stage-title').click();
  assert.equal(await panel.locator('dialog[open]').count(),0);
  const card = panel.locator('.nChapterItems:has(> .pt-selected-decision)');
  const visibleCards = panel.locator('.nTimelineEvent:visible');
  assert.deepEqual(await visibleCards.evaluateAll(nodes=>nodes.map(node=>node.dataset.episodeId)),[dorm]);
  assert.equal(await selected.getAttribute('aria-pressed'),'true');
  assert.ok(await related.isEnabled() && await progress.isEnabled());
  const single = await fonts(card,'.nTimelineEvent[data-selected-decision-card] > span','.pt-decision-summary p');
  const overlaps = await card.evaluate(node => {
    const title = node.querySelector('.nTimelineEvent[data-selected-decision-card] > span').getBoundingClientRect();
    const body = node.querySelector('.pt-selected-decision').getBoundingClientRect();
    return title.bottom > body.top;
  });
  assert.equal(overlaps,false);
  assert.equal(single.weight,reference.weight);
  assert.ok(single.title <= reference.title && single.title >= reference.title-2,JSON.stringify({reference,single}));
  assert.ok(single.body <= reference.body && single.body >= reference.body-3,JSON.stringify({reference,single}));
  await related.click();
  await visibleCards.nth(1).waitFor();
  assert.equal(await related.getAttribute('aria-pressed'),'true');
  await visibleCards.locator(`xpath=self::*[@data-episode-id="${dormRevision}"]`).click();
  await selected.click();
  assert.deepEqual(await visibleCards.evaluateAll(nodes=>nodes.map(node=>node.dataset.episodeId)),[dormRevision]);
  await progress.click();
  assert.equal(await progress.getAttribute('aria-pressed'),'true');
  await stage.waitFor();
  assert.equal(await app.locator('#narrative-timeline-detail').getAttribute('data-episode-id'),dormRevision);
  const legacy = recordUrl(dorm);
  legacy.searchParams.set('topic','planning');
  legacy.hash = new URLSearchParams({stage:records.get(dorm).milestone});
  await page.goto(legacy.href,{waitUntil:'domcontentloaded'});
  await panel.locator('.nTimelineEvent[data-selected-decision-card]').waitFor();
  assert.equal(await selected.getAttribute('aria-pressed'),'true');
  assert.equal(await panel.locator('dialog[open]').count(),0);
  console.log(page.context().browser().browserType().name(),page.viewportSize().width,'› dormitory decision switches between all three views',reference,single);
}

async function toolbarGap(panel, selector) {
  return panel.evaluate(async (node, content) => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    return node.querySelector(content).getBoundingClientRect().top - node.querySelector('.pt-bar').getBoundingClientRect().bottom;
  },selector);
}

async function openStagePreview(panel, stage) {
  const evidence = stage.locator('.pt-evidence');
  if (await evidence.isVisible()) {
    await evidence.click();
  } else {
    const href = await evidence.getAttribute('href');
    const context = panel.locator('#pt-progress-context');
    await context.locator('summary').click();
    await context.locator(`.pt-context-stages a[href="${href}"]`).click();
  }
}

async function checkDecisionLinksAndMap(page, app, panel, dialog, close) {
  const museum = 'intake-kz-museum-board';
  const cancellation = 'intake-kz-daliyot-budget-cancellation';
  const stageId = records.get(cancellation).milestone;
  await page.goto(recordUrl('intake-kz-mda-property-tax-relief').href,{waitUntil:'domcontentloaded'});
  const card = panel.locator('#narrative-timeline .pt-selected-decision');
  await card.waitFor();
  const singleGap = await toolbarGap(panel,'.layoutTimelineStrip');
  assert.ok(singleGap >= 12,singleGap+'px below the toolbar');
  const dimensions = await card.evaluate(node => {
    const viewport = node.closest('#narrative-timeline');
    return {visible:viewport.clientHeight,content:node.parentElement.getBoundingClientRect().height};
  });
  assert.ok(dimensions.content <= dimensions.visible + 1,JSON.stringify(dimensions));
  const outerStart = await page.evaluate(()=>performance.timeOrigin);
  const dashboardStart = await card.evaluate(node=>node.ownerDocument.defaultView.performance.timeOrigin);
  const protocolLink = card.getByRole('link',{name:'עדכון נציג ציבור בדירקטוריון המוזיאון',exact:true});
  assert.equal(new URL(await protocolLink.getAttribute('href')).searchParams.get('record'),museum);
  await protocolLink.click();
  await page.waitForURL(url=>url.searchParams.get('record')===museum && url.searchParams.get('scope')==='record:'+museum);
  const decision = app.locator(`#narrative-timeline-detail[data-episode-id="${museum}"]`);
  await decision.waitFor();
  assert.equal(await page.evaluate(()=>performance.timeOrigin),outerStart);
  assert.equal(await decision.evaluate(node=>node.ownerDocument.defaultView.performance.timeOrigin),dashboardStart);

  const url = recordUrl(cancellation);
  url.searchParams.set('topic','transport');
  await page.goto(url.href,{waitUntil:'domcontentloaded'});
  const stage = panel.locator(`[data-stage="${stageId}"]:visible`);
  await stage.waitFor();
  const timelineGap = await toolbarGap(panel,'.pt-progress-header');
  assert.ok(Math.abs(timelineGap-singleGap) < 1,JSON.stringify({timelineGap,singleGap}));
  const map = app.locator('#narrative-map');
  const focus = app.locator('#narrative-map[data-map-scope="resident-question"]');
  const strip = map.locator('.pt-evidence-map-tools:visible');
  await openStagePreview(panel,stage);
  await panel.locator('#pt-dialog[data-view="stage"][open]').waitFor();
  await focus.waitFor({state:'attached'});
  assert.equal(await focus.getAttribute('aria-label'),reviewed.events[stageId].heading);
  assert.equal(await strip.count(),0);
  await close.click();
  await dialog.waitFor({state:'hidden'});
  await page.waitForURL(url=>new URLSearchParams(url.hash.slice(1)).get('evidence-map')==='stage~'+stageId);
  assert.equal(await focus.getAttribute('aria-label'),reviewed.events[stageId].heading);
  assert.equal(await strip.count(),0);

  // The controls remain available when the reader opens a map of the whole timeline.
  await page.evaluate(record=>{location.hash = new URLSearchParams({'evidence-map':'timeline~'+record});},cancellation);
  await strip.getByRole('button',{name:'סיום תצוגת המפה',exact:true}).waitFor();
  console.log(page.context().browser().browserType().name(),page.viewportSize().width,
    '› museum link stays in-page, both views have a '+singleGap+'px gap, Daliyot map stays focused without a strip');
}

async function assertDecisionContext(card, id) {
  const issue = issues.get(records.get(id).issue);
  const sections = await card.locator('.pt-decision-context .pt-section').evaluateAll(items =>
    items.map(item => [item.querySelector('h3').textContent,item.querySelector('p').textContent]));
  assert.deepEqual(sections,[['למי זה נוגע',issue.affected],['מה עדיין פתוח',issue.gap]]);
  return issue;
}

async function assertToolbar(panel) {
  const toolbar = panel.locator('.pt-bar');
  const progress = toolbar.getByRole('button',{name:'ציר התקדמות',exact:true});
  const questions = toolbar.locator('.timelineResearchControls:visible > .layoutStoryQuestions:visible > summary');
  const sourceIcon = toolbar.locator('.timelineResearchControls:visible > .layoutContextDocuments > summary');
  await questions.waitFor();
  const [mode,guide,icon] = await Promise.all([progress,questions,sourceIcon].map(node => node.boundingBox()));
  assert.ok(mode && guide && icon);
  const center = box => box.y + box.height/2;
  assert.ok(Math.abs(center(mode)-center(guide)) < 2 && Math.abs(center(mode)-center(icon)) < 2,
    JSON.stringify({mode,guide,icon}));
  assert.ok(guide.height <= 26 && icon.height <= 26 && icon.width <= 26);
  assert.ok(icon.x + icon.width <= guide.x + 1 && guide.x + guide.width <= mode.x + 1);
}

async function check(browser, viewport, phone) {
  const page = await browser.newPage({viewport,isMobile:phone,hasTouch:phone});
  page.setDefaultTimeout(18000);
  await page.route(url => url.origin !== origin, route => route.abort());
  const errors = [];
  page.on('pageerror',error => errors.push(error.message));
  const app = page.frameLocator('main > iframe');
  const panel = app.locator('.timelinePanel[data-progress-view]');
  const dialog = panel.locator('#pt-dialog[open]');
  const close = dialog.getByRole('button',{name:'סגירת החלון'});
  try {
    await page.goto(origin+'/progress-timeline/',{waitUntil:'domcontentloaded'});
    const data = await page.request.get(origin+'/municipalities/api/presentation?research=1&progress_preview=1');
    assert.ok(data.ok());
    const catalogue = await data.json();
    const published = new Map(catalogue.episodes.map(record => [record.id,record]));
    const decisionFor = id => catalogue.item_source_passages?.presentation_corrections?.['record:'+id]?.final_text_he ||
      catalogue.hebrew_presentation.records[id].summary;

    const browserHeader = app.locator('#municipal-decision-browser > header');
    await browserHeader.getByRole('heading',{name:'החלטות בולטות',exact:true}).waitFor();
    assert.equal(await browserHeader.getByRole('button',{name:'ללא החלטות קשורות',exact:true}).count(),0);
    assert.ok(!(await browserHeader.innerText()).includes('תחילה החלטות עם הקשר נוסף'));
    assert.ok(await browserHeader.locator('small').isHidden());
    await app.locator(`#narrative-story-picker [data-item-id="${complaints}"] strong`).click();
    const single = panel.getByRole('button',{name:'ההחלטה שנבחרה',exact:true});
    await single.waitFor();
    assert.equal(await single.getAttribute('aria-pressed'),'true');
    const singleProgress = panel.getByRole('button',{name:'ציר התקדמות',exact:true});
    const singleRelated = panel.getByRole('button',{name:'החלטות קשורות',exact:true});
    assert.ok(await singleRelated.isVisible() && await singleRelated.isDisabled());
    await singleProgress.click();
    await panel.locator('.pt-stage[aria-current="step"]').waitFor();
    assert.equal(await panel.locator('.pt-stage').count(),1);
    await single.click();
    const summary = panel.locator('#narrative-timeline .pt-selected-decision .pt-decision-summary p');
    assert.equal(await summary.textContent(),decisionFor(complaints));
    await assertDecisionContext(panel.locator('#narrative-timeline .pt-selected-decision'),complaints);
    const dashboard = page.frames().find(frame => new URL(frame.url()).pathname === '/municipalities/ask');
    await dashboard.waitForFunction(() => {
      const rect = document.querySelector('.timelinePanel').getBoundingClientRect();
      return rect.top >= -2 && rect.bottom <= window.innerHeight + 2;
    });
    console.log(browser.browserType().name(),viewport.width,'› single decisions are discoverable and the selected card stays in view');

    await checkSelectedView(page,app,panel);

    const url = recordUrl(infrastructure);
    url.hash = new URLSearchParams({question:story});
    await page.goto(url.href,{waitUntil:'domcontentloaded'});
    await panel.locator('#pt-dialog[open][data-view="question"]').waitFor();
    await close.click();
    await dialog.waitFor({state:'hidden'});
    const modes = panel.locator('.pt-modes');
    const bigPicture = modes.getByRole('link',{name:'התמונה הגדולה',exact:true});
    await bigPicture.waitFor();
    assert.equal(new URLSearchParams(new URL(await bigPicture.getAttribute('href')).hash.slice(1)).get('question'),story);
    assert.equal(await panel.getByRole('link',{name:'התמונה הגדולה',exact:true}).count(),1);
    await assertToolbar(panel);

    const related = panel.getByRole('button',{name:'החלטות קשורות',exact:true});
    await related.click();
    assert.equal(await panel.getAttribute('data-progress-view'),'native');
    await assertToolbar(panel);
    assert.ok(await panel.locator('.timelineHeader > #timeline-title').isVisible());
    await panel.getByRole('button',{name:'ציר התקדמות',exact:true}).click();
    await assertToolbar(panel);

    // Preview another decision in the shown chronology while the original
    // decision stays selected in the dashboard behind the modal.
    const step = panel.locator('.pt-stage:not([aria-current="step"]):visible').first();
    await step.waitFor();
    const stage = reviewed.events[await step.getAttribute('data-stage')];
    assert.notEqual(stage.record,infrastructure);
    await openStagePreview(panel,step);
    const preview = panel.locator('#pt-dialog[open][data-view="stage"][data-decision-card]');
    await preview.waitFor();
    assert.equal(await preview.locator('h2').textContent(),catalogue.hebrew_presentation.records[stage.record].subject);
    assert.equal(await preview.locator('.pt-selected-decision .pt-decision-summary p').textContent(),decisionFor(stage.record));
    const issue = await assertDecisionContext(preview,stage.record);
    const headings = ['למי זה נוגע','מה עדיין פתוח'];
    for (const name of headings) assert.ok(await preview.getByRole('heading',{name,exact:true}).isVisible());
    assert.ok((await preview.locator('.pt-decision-topic').textContent()).includes(issue.title));
    const episode = published.get(stage.record);
    const peers = catalogue.episodes.filter(record => record.id !== episode.id && record.municipality_id === city &&
      record.document_id === episode.document_id && record.meeting_id === episode.meeting_id &&
      (record.is_protocol_decision || records.get(record.id)?.is_decision));
    const offered = await preview.locator('.pt-protocol-decisions a').evaluateAll(links=>links.map(link=>new URL(link.href).searchParams.get('record')));
    assert.deepEqual(new Set(offered),new Set(peers.map(record=>record.id)));
    if (phone && peers.length) {
      const [notes, protocol] = await Promise.all(['.pt-decision-context','.pt-protocol-decisions']
        .map(selector => preview.locator(selector).boundingBox()));
      assert.ok(notes.y + notes.height <= protocol.y + 1);
    }
    assert.equal(await preview.locator('.pt-decision-modal-meta .nDecisionType').textContent(),episode.decision_type.label_he);

    const sources = app.locator('.pt-question-sources:visible');
    const source = await sources.locator('[data-question-preview]').first().getAttribute('data-question-preview');
    assert.equal(JSON.parse(source).record,stage.record);
    assert.equal(await preview.locator('.pt-source,[data-question-sources]').count(),0);
    await sources.locator('button.layoutSnapshotZoom:enabled').first().click();
    const original = app.locator('#source-snapshot-dialog[open]');
    const picture = original.locator('img:visible');
    await picture.waitFor();
    assert.ok(await picture.evaluate(image=>image.naturalWidth > 500));
    await original.getByRole('button',{name:'סגירה',exact:true}).click();
    await close.click();
    await dialog.waitFor({state:'hidden'});
    await sources.waitFor({state:'hidden'});
    assert.equal(await app.locator('#narrative-timeline-detail').getAttribute('data-episode-id'),infrastructure);
    console.log(browser.browserType().name(),viewport.width,'› controls align in both modes, stage card includes both context sections and opens its own source');
    await checkDecisionLinksAndMap(page,app,panel,dialog,close);
    assert.deepEqual(errors,[]);
  } finally {
    await page.close();
  }
}

(async () => {
  for (const [engine,viewport,phone] of [[chromium,{width:1440,height:900},false],[webkit,{width:390,height:844},true]]) {
    const browser = await engine.launch();
    try { await check(browser,viewport,phone); }
    finally { await browser.close(); }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
