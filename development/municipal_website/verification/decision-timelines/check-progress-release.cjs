const assert = require('node:assert/strict');
const {chromium, webkit} = require('playwright');

const origin = new URL(process.argv[2] || 'http://127.0.0.1:8769').origin;
const record = 'intake-kz-industry-infrastructure';
const question = 'katzrin/industry:existing-units';
const questionTitle = 'לאן מיועדת התוספת של עשרה מיליון ש״ח באזור התעשייה, ומה ממתין לשינוי תכנית?';

async function check(engine, phone = false) {
  const browser = await engine.launch();
  try {
    const page = await browser.newPage(phone
      ? {viewport:{width:390,height:844},hasTouch:true,isMobile:true}
      : {viewport:{width:1440,height:960}});
    page.setDefaultTimeout(30000);
    // Keep the municipal data endpoint live. GovMap is outside this smoke check.
    await page.route(url => url.origin !== origin, route => route.abort());
    const frame = page.frameLocator('main > iframe');
    const ready = frame.locator('#rag-dashboard[data-loaded="true"]');
    await page.goto(origin + '/', {waitUntil:'domcontentloaded'});
    await ready.waitFor({state:'attached'});
    await frame.locator('.timelinePanel[data-progress-view]').waitFor();
    assert.equal(await frame.getByText('האוסף לא נטען. אפשר לנסות שוב.', {exact:true}).isVisible(), false);

    const url = new URL('/progress-timeline/', origin);
    url.search = new URLSearchParams({research:'1',municipality:'municipality-katzrin',
      view:'records',scope:'record:'+record,event:'record-'+record,record,search_label:questionTitle});
    // The ordinary bookmark opens docked on desktop. Test the centered form on mobile too.
    const fragment = new URLSearchParams({question});
    if (phone) fragment.set('answer-layout', 'center');
    url.hash = fragment.toString();
    await page.goto(url.href, {waitUntil:'domcontentloaded'});
    const dialog = frame.locator('#pt-dialog[data-view="question"][open]');
    const heading = dialog.getByRole('heading', {name:questionTitle,exact:true});
    await heading.waitFor();
    assert.equal(await dialog.evaluate(node => node.matches(':modal')), phone);
    await heading.click();
    if (phone) {
      const bounds = await dialog.boundingBox();
      assert.ok(bounds.x > 8 || bounds.y > 8, 'Tap must be outside the dialog');
      await page.touchscreen.tap(8, 8);
    }
    assert.ok(await dialog.isVisible(), 'Passive clicks must leave the question open');
    await dialog.locator('.qaClose').click();
    await dialog.waitFor({state:'hidden'});
    await page.waitForFunction(() => location.hash === '');
    console.log(engine.name(), 'homepage loaded, saved question opened and closed');
  } finally {
    await browser.close();
  }
}

(async () => {
  await check(chromium);
  await check(webkit, true);
})().catch(error => { console.error(error); process.exitCode = 1; });
