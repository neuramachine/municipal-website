// NODE_PATH=$(npm root -g) node verification/check-search-pdf.cjs
// Stub search replies only. Load the cited pages from the local Reader edition.
const assert = require('node:assert/strict');
const {chromium, webkit} = require('playwright');
const {home} = require('./reader-url.cjs');
const id = 'doc-593617551bd168a75a49';
const href = page => '/context-api/corpus-source/'+id+'#page='+page;
const pdf = {kind:'document', title:'אישור תקציב מ.מ קצרין לשנת 2026', media_type:'application/pdf',
  href:href(1), source:href(1), page:1};

async function check(engine) {
  const browser = await engine.launch();
  try {
    const page = await browser.newPage({viewport:{width:360,height:600},isMobile:true,hasTouch:true,locale:'he-IL'});
    page.setDefaultTimeout(8000);
    let asks = 0;
    const errors = [];
    page.on('download', d=>errors.push(d.url()));
    page.on('popup', p=>errors.push(p.url()));
    page.on('pageerror', e=>errors.push(e.message));
    await page.route('**/context-api/ask', route=>{
      asks++;
      return route.fulfill({json:{status:'answered',
        results:[pdf,{...pdf,sources:[1,3].map(page=>({page,href:href(page)}))}],
        statements:[1,2].map(reference=>({reference, text:'תשובה לבדיקה', quote:'קטע לבדיקה'}))}});
    });
    await page.goto(home+'progress-timeline/', {waitUntil:'domcontentloaded'});
    await page.locator('#rh-query').fill('תקציב המועצה');
    await page.locator('#rh-query').press('Enter');
    const frame = page.frameLocator('main > iframe'), viewer = frame.locator('#archive-viewer:modal');
    const citations = frame.locator('.searchCitation');
    for (const [index,number] of [[0,1],[1,3]]) {
      const citation = citations.nth(index);
      await citation.locator('summary').tap();
      const link = citation.locator('a').last();
      assert.equal(await link.getAttribute('href'),href(number));
      await link.tap();
      await viewer.locator('img:visible[src$="/'+id+'?page='+number+'"]').waitFor();
      assert.equal(await viewer.locator('select').inputValue(),String(number));
      assert.equal(await viewer.locator('h2').textContent(),pdf.title);
      assert.equal(await viewer.locator('.av-file').evaluate(a=>a.href),new URL(href(number),home).href);
      await viewer.locator('.av-close').tap();
      await viewer.waitFor({state:'hidden'});
      await link.waitFor();
      assert.ok(await link.evaluate(a=>a===document.activeElement));
    }
    // A failed preview should retain both the original link and the unsubmitted search.
    await page.route('**/context-api/search-suggestions', r=>r.fulfill({json:{results:[pdf]}}));
    await page.route('**/context-api/reader-source/**', r=>r.fulfill({status:503}));
    // Avoid local decision matches, which take priority over document suggestions.
    await frame.locator('#ask-question').fill('pdfpreviewfixture');
    const suggestion = frame.locator('#municipal-search-dropdown a.nSearchResult[data-kind=document]');
    await suggestion.tap();
    await viewer.locator('[role=status]').filter({hasText:'לא ניתן'}).waitFor();
    await viewer.locator('.av-file').waitFor();
    assert.equal(await viewer.locator('.av-file').evaluate(a=>a.href),new URL(pdf.href,home).href);
    await viewer.locator('.av-close').tap();
    await viewer.waitFor({state:'hidden'});
    await suggestion.waitFor();
    assert.equal(asks,1);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),'mobile PDF citations opened on pages 1 and 3 and returned to results');
  } finally {await browser.close();}
}
check(chromium).then(()=>check(webkit)).catch(e=>{console.error(e);process.exitCode=1;});
