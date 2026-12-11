const assert = require('node:assert/strict');
const { chromium, webkit } = require('playwright');

const origin = 'http://127.0.0.1:8769';
const city = 'municipality-katzrin';
const solar = 'intake-kz-solar-loan-request';
const pairedSolar = 'intake-kz-solar-development-loan';
const school = 'intake-kz-gamla-gates';
const complaints = 'intake-kz-complaints-officer';
const shop = 'intake-kz-eitan-shop-reissue';

function recordUrl(record, municipality = city) {
  const url = new URL('/progress-timeline/',origin);
  url.search = new URLSearchParams({research:'1',municipality,view:'records',
    record,scope:'record:'+record,event:'record-'+record});
  return url.href;
}

async function assertFits(expanded) {
  await expanded.waitFor();
  const dimensions = await expanded.evaluate(async node => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const area = node.closest('#narrative-timeline');
    const card = node.parentElement.getBoundingClientRect();
    const summary = node.querySelector('.pt-decision-summary p');
    return {width:card.width - area.clientWidth,height:card.height - area.clientHeight,
      overflow:area.scrollHeight - area.clientHeight, font:parseFloat(getComputedStyle(summary).fontSize),
      shortened:summary.scrollHeight > summary.clientHeight + 1};
  });
  assert.ok(Math.abs(dimensions.width) <= 1 && Math.abs(dimensions.height) <= 1);
  assert.ok(dimensions.overflow <= 1 && dimensions.font >= 12 && dimensions.font <= 15);
  return dimensions;
}

async function assertToolbar(panel, questions) {
  const toolbar = panel.locator('.pt-bar');
  const progress = toolbar.getByRole('button',{name:'ציר התקדמות',exact:true});
  const questionsButton = toolbar.locator(questions+' > summary');
  const contextButton = toolbar.locator('.timelineResearchControls:visible > .layoutContextDocuments > summary');
  const [mode,guide,context] = await Promise.all([progress,questionsButton,contextButton].map(node => node.boundingBox()));
  assert.ok(mode && guide && context);
  const center = box => box.y + box.height/2;
  assert.ok(Math.abs(center(guide)-center(mode)) < 2 && Math.abs(center(context)-center(mode)) < 2);
  assert.ok(guide.height <= 26 && context.width <= 26 && context.height <= 26);
}

async function assertCenteredQuestion(frame, guide) {
  await guide.locator('summary').click();
  const question = guide.locator('.layoutQuestion:visible').first();
  const title = (await question.textContent()).trim();
  await question.click();
  const dialog = frame.locator('body > dialog:is(#pt-dialog,#question-answer-dialog):modal');
  await dialog.getByRole('heading',{name:title,exact:true}).waitFor();
  const placement = await dialog.evaluate(node => {
    const {x,y,width,height} = node.getBoundingClientRect();
    const timeline = document.querySelector('.timelinePanel');
    const card = timeline.querySelector('.pt-selected-decision') || timeline.querySelector('.pt-stage:not([hidden])') ||
      timeline.querySelector('.nTimelineEvent');
    return {horizontal:2*x+width-innerWidth, vertical:2*y+height-innerHeight, card:getComputedStyle(card).visibility};
  });
  assert.ok(Math.abs(placement.horizontal) <= 2 && Math.abs(placement.vertical) <= 2,JSON.stringify(placement));
  assert.equal(placement.card,'visible');
  await dialog.locator('.qaClose').click();
  await dialog.waitFor({state:'hidden'});
}

async function check(browser, viewport, phone) {
  const page = await browser.newPage({viewport,hasTouch:phone,isMobile:phone});
  await page.route(url => url.origin !== origin, route => route.abort());
  page.setDefaultTimeout(18000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const frame = page.frameLocator('main > iframe');
  const panel = frame.locator('.timelinePanel[data-progress-view]');
  const reader = frame.locator('#narrative-timeline-detail');
  const cards = panel.locator('.nTimelineEvent:visible');
  const expanded = panel.locator('.pt-selected-decision');
  const related = panel.getByRole('button',{name:'החלטות קשורות',exact:true});
  try {
    await page.goto(recordUrl(solar),{waitUntil:'domcontentloaded'});
    await related.waitFor();
    await panel.getByRole('button',{name:'ציר התקדמות',exact:true}).click();
    await assertToolbar(panel,'#pt-guidance');
    const stageFonts = await panel.locator('.pt-stage:visible').first().evaluate(stage => ({
      title:parseFloat(getComputedStyle(stage.querySelector('.pt-stage-title')).fontSize),
      body:parseFloat(getComputedStyle(stage.querySelector('.pt-excerpt')).fontSize),
    }));
    await assertCenteredQuestion(frame,panel.locator('#pt-guidance'));
    assert.equal(await panel.getByRole('link',{name:'גרף הראיות ↗',exact:true}).count(),0);
    await related.click();
    await cards.nth(3).waitFor();
    assert.equal(await cards.count(),4);
    assert.equal(await cards.first().locator(':scope > span:not(.nDecisionType)').evaluate(node=>parseFloat(getComputedStyle(node).fontSize)),stageFonts.title);
    assert.equal(await panel.locator('button.nTimelineEvent[data-related-decision]').count(),4);
    const positions = await cards.evaluateAll(nodes => nodes.map(node => {
      const {x,y,width,height} = node.getBoundingClientRect();
      const area = node.closest('#narrative-timeline').getBoundingClientRect();
      return {x,y,inside:x >= area.left && y >= area.top && x + width <= area.right + 1 && y + height <= area.bottom + 1};
    }));
    assert.ok(positions.every(card => card.inside));
    assert.equal(new Set(positions.map(card => card.y)).size,phone ? 2 : 1);
    assert.equal(new Set(positions.map(card => card.x)).size,phone ? 2 : 4);

    await page.goto(recordUrl(school)+'&timeline=single',{waitUntil:'domcontentloaded'});
    await related.click();
    await cards.nth(3).waitFor();
    assert.equal(await panel.locator('.pt-footer').textContent(),'מקורות ברשת (5)');
    const first = await cards.evaluateAll(nodes => nodes.map(node => node.dataset.episodeId));
    await panel.getByRole('button',{name:'הצגת החלטות נוספות',exact:true}).click();
    assert.equal(await cards.count(),1);
    assert.ok(!first.includes(await cards.first().getAttribute('data-episode-id')));
    assert.equal(await expanded.count(),0);
    await panel.getByRole('button',{name:'הצגת החלטות קודמות',exact:true}).click();
    assert.deepEqual(await cards.evaluateAll(nodes => nodes.map(node => node.dataset.episodeId)),first);
    console.log(browser.browserType().name(),viewport.width,'› four related decisions fit, all five reachable, footer graph removed');

    await page.goto(recordUrl(pairedSolar),{waitUntil:'domcontentloaded'});
    await related.click();
    await panel.locator('.layoutPairedDecisions').waitFor();
    assert.equal(await cards.count(),2);
    const pair = await cards.evaluateAll(nodes => {
      const area = nodes[0].closest('#narrative-timeline');
      const sizes = nodes.map(node => node.getBoundingClientRect());
      return {
        fullHeight: sizes.every(rect => rect.height >= area.clientHeight - 1),
        width: sizes.reduce((sum,rect) => sum+rect.width,0) / area.clientWidth,
        canSelect: nodes.every(node => node.tagName === 'BUTTON' && node.hasAttribute('data-related-decision') &&
          !node.hasAttribute('aria-haspopup')),
      };
    });
    assert.ok(pair.fullHeight && pair.width > .95 && pair.canSelect);
    const second = cards.last();
    assert.ok((await second.locator('.nTimelineSummary').textContent()).includes('תקרה של שני מיליון'));
    assert.ok((await second.locator('.nTimelineExcerpt').textContent()).includes('שתי ההצבעות'));
    assert.ok(await second.locator('.nTimelineExcerpt').evaluate(node => node.clientHeight >= 12));
    await second.click();
    await frame.locator(`#narrative-timeline-detail[data-episode-id="${solar}"]`).waitFor();
    assert.equal(await second.getAttribute('aria-pressed'),'true');
    await second.click();
    assert.equal(await frame.locator('#pt-dialog[open]').count(),0);
    await cards.first().press('Enter');
    await frame.locator(`#narrative-timeline-detail[data-episode-id="${pairedSolar}"]`).waitFor();
    assert.equal(await panel.getAttribute('data-progress-view'),'native');
    assert.equal(await frame.locator('#pt-dialog[open]').count(),0);
    assert.equal(await panel.getByRole('button',{name:'ההחלטה שנבחרה',exact:true}).getAttribute('aria-pressed'),'false');
    console.log(browser.browserType().name(),viewport.width,'› related cards select by pointer and keyboard without opening a modal');

    if (phone) await page.goto(recordUrl(complaints),{waitUntil:'domcontentloaded'});
    else await frame.locator(`#narrative-story-picker [data-item-id="${complaints}"] strong`).click();
    const selectedFit = await assertFits(expanded);
    assert.equal(selectedFit.shortened,false);
    assert.ok(stageFonts.body-selectedFit.font >= 0 && stageFonts.body-selectedFit.font <= 3,JSON.stringify({stageFonts,selectedFit}));
    await assertToolbar(panel,'#pt-record-guidance');
    await assertCenteredQuestion(frame,panel.locator('#pt-record-guidance'));
    assert.equal(await panel.getByRole('button',{name:'ההחלטה שנבחרה',exact:true}).getAttribute('aria-pressed'),'true');
    assert.ok(await related.isVisible() && await related.isDisabled());
    assert.ok((await expanded.innerText()).includes('שירן צורי'));
    assert.ok(await expanded.getByRole('heading',{name:'מה עדיין פתוח'}).isVisible());
    const protocol = expanded.locator('section').filter({has:frame.getByRole('heading',{name:'החלטות נוספות מאותו פרוטוקול',exact:true})});
    const more = expanded.getByRole('link',{name:'פרטי ההחלטה והפרוטוקול',exact:true});
    const visiblePeers = await protocol.getByRole('link').count();
    assert.ok(visiblePeers >= 1 && visiblePeers <= 3);
    await more.click();
    const detail = frame.locator('#pt-dialog[open][data-view="selected-decision"]');
    await detail.waitFor();
    const linked = await detail.locator('.pt-protocol-decisions a').evaluateAll(links => links.map(link => new URL(link.href).searchParams.get('record')));
    const response = await page.request.get(origin+'/municipalities/api/presentation?research=1&progress_preview=1');
    assert.ok(response.ok());
    const {episodes} = await response.json();
    const current = episodes.find(record => record.id === complaints);
    const peers = episodes.filter(record => record.is_protocol_decision && record.id !== current.id &&
      record.municipality_id === current.municipality_id && record.document_id === current.document_id &&
      record.meeting_id === current.meeting_id).map(record => record.id);
    assert.equal(linked.length,peers.length);
    assert.deepEqual(new Set(linked),new Set(peers));
    await detail.getByRole('button',{name:'סגירת החלון'}).click();
    await detail.waitFor({state:'hidden'});

    assert.equal(await reader.locator('.nDate:visible,.nDecisionRow p:visible').count(),0);
    assert.equal(await expanded.locator('a:not(.pt-protocol-decisions a,.pt-decision-more),img,svg,.nSourceButton').count(),0);
    await cards.first().click();
    assert.equal(await frame.locator('#pt-dialog[open]').count(),0);
    await reader.locator('.layoutSnapshotZoom:enabled').first().click();
    const picture = frame.locator('#source-snapshot-dialog[open] img:visible');
    await picture.waitFor();
    assert.ok(await picture.evaluate(image => image.naturalWidth > 600));
    await frame.locator('#source-snapshot-dialog[open]').getByRole('button',{name:'סגירה'}).click();
    await reader.locator('.nDecisionRow button.nSourceButton').click();
    const original = frame.locator('#narrative-evidence-dialog[open] .nSourceButton[href]').first();
    const document = await page.request.get(await original.evaluate(link => link.href));
    assert.ok(document.ok());
    assert.equal((await document.body()).subarray(0,4).toString(),'%PDF');
    await page.keyboard.press('Escape');

    const target = linked[0];
    await protocol.locator(`a[href*="record=${target}"]`).click();
    await page.waitForURL(url => url.searchParams.get('record') === target);
    await frame.locator(`#narrative-timeline-detail[data-episode-id="${target}"]`).waitFor();

    await page.goto(recordUrl(shop)+'&timeline=single',{waitUntil:'domcontentloaded'});
    await assertFits(expanded);
    assert.equal(await expanded.locator('.pt-protocol-decisions').count(),0);
    assert.ok((await expanded.innerText()).includes('האם נחתם חוזה לחנות המסוימת'));
    console.log(browser.browserType().name(),viewport.width,'› single decision fits without scrolling, all protocol decisions and sources reachable');

    if (phone) {
      await page.setViewportSize({width:320,height:568});
      await page.goto(recordUrl('archive-ad','municipality-ashdod'),{waitUntil:'domcontentloaded'});
      assert.equal((await assertFits(expanded)).shortened,true);
      const fullText = await expanded.locator('.pt-decision-summary p').textContent();
      await expanded.getByRole('link',{name:'פרטי ההחלטה המלאים',exact:true}).click();
      await detail.waitFor();
      assert.equal(await detail.locator('.pt-section > p').first().textContent(),fullText);
      console.log('webkit 320 › long Ashdod decision fits as a preview and opens its full text');
    }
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
