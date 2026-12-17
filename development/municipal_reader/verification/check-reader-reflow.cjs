// Run with NODE_PATH=$(npm root -g) and MUNICIPAL_READER_PORT set to a private Reader.
// Measure both the embedding page and its actual content at increased text scale.
const assert = require('node:assert/strict');
const {chromium, webkit} = require('playwright');
const {home} = require('./reader-url.cjs');
const {service} = require('./regression/cases-v2.json');
assert(Number(process.env.MUNICIPAL_READER_PORT) > 0, 'Select an isolated local Reader');

async function check(engine, width, height, scale) {
  const browser = await engine.launch();
  try {
    const mobile = width < 800;
    const page = await browser.newPage({isMobile:mobile, hasTouch:mobile, locale:'he-IL', viewport:{width,height}});
    page.setDefaultTimeout(5500);
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.route(url => url.origin !== new URL(home).origin, r => r.abort());
    await page.goto(home+'progress-timeline/', {waitUntil:'domcontentloaded'});
    await page.locator('.rh-row').first().waitFor();
    await page.evaluate(s => {document.documentElement.style.zoom = s}, String(scale));
    await page.waitForFunction(() => {
      const main = document.querySelector('#reader-home');
      return main.scrollWidth <= main.clientWidth+1 && main.getBoundingClientRect().height <= innerHeight+1;
    });
    await page.locator('#rh-query').fill(service.query);
    const question = page.locator('.rh-question').filter({hasText:service.title}).first();
    await question.focus();
    await page.keyboard.press('Enter');
    const frame = page.frameLocator('main>iframe');
    await frame.locator('#pt-dialog[open]').waitFor();
    const measure = state => {
      const f = document.querySelector('main>iframe'), doc = f.contentDocument;
      const viewport = f.getBoundingClientRect(), root = doc.documentElement;
      const controls = ['#narrative-municipality','#ask-question','.layoutMobileSearchSubmit'].map(selector => {
        const el = doc.querySelector(selector);
        const {width, height, x, y} = el.getBoundingClientRect();
        return {selector, width, height, x, y};
      });
      const overflow = [root, doc.body, doc.querySelector('#pt-dialog'), ...doc.querySelectorAll('#pt-dialog p')]
        .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth+1).map(el => el.id || el.tagName);
      const sample = {overflow, controls, inner:root.clientWidth, outer:viewport.width, bottom:viewport.bottom};
      if (!state) return sample;

      // WebKit can retain the old zoom in DOMRects for several frames after
      // fitDashboard compensates the iframe. Check coordinate consistency,
      // never whether the layout passes. Stable overflow must be reported.
      const ready = Number(getComputedStyle(f).zoom) * state.scale === 1 &&
        doc.readyState === 'complete' && doc.fonts.status === 'loaded' &&
        controls.every(c => Math.abs(c.width - doc.querySelector(c.selector).offsetWidth) <= 0.5);
      const key = JSON.stringify(sample);
      const stable = ready && state.doc === doc && state.previous === key;
      state.doc = doc;
      state.previous = ready ? key : null;
      return stable && sample;
    };
    let details;
    if (engine === webkit && scale > 1) {
      // Paint the newly revealed frame before sampling WebKit's layout.
      // Charge painting and both matching samples to the same time limit.
      const deadline = performance.now()+5500;
      await page.screenshot({timeout:5500});
      const state = await page.evaluateHandle(scale => ({scale}), scale);
      const timeout = Math.floor(deadline-performance.now());
      assert(timeout > 0, 'WebKit frame did not paint within the layout budget');
      details = await (await page.waitForFunction(measure, state, {polling:'raf',timeout})).jsonValue();
    } else details = await page.evaluate(measure);
    console.log(JSON.stringify({engine:engine.name(),width,height,scale,details}));
    assert.deepEqual(details.overflow, []);
    assert(Math.abs(details.inner * scale - details.outer) <= 2);
    assert(details.bottom <= height+1);
    if (mobile) {
      for (const c of details.controls) {
        assert(c.width >= 24 && c.height >= 24 && c.x >= -1 && c.x+c.width <= details.inner+1, c.selector);
      }
      const input = frame.locator('#ask-question');
      await input.tap();
      assert(await input.evaluate(el => el.ownerDocument.activeElement === el));
    } else {
      const ratios = await frame.locator('.rm-list-meta .nDecisionLinkHint').evaluateAll(elements => {
        function luminance(rgb) {
          const [r,g,b] = rgb.match(/\d+/g).map(Number).map(n => n/255)
            .map(x => x <= .04045 ? x/12.92 : ((x+.055)/1.055)**2.4);
          return .2126*r+.7152*g+.0722*b;
        }
        return elements.filter(el => el.getClientRects().length).map(el => {
          let bg = el;
          while (getComputedStyle(bg).backgroundColor === 'rgba(0, 0, 0, 0)') bg = bg.parentElement;
          const a = luminance(getComputedStyle(el).color), b = luminance(getComputedStyle(bg).backgroundColor);
          return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);
        });
      });
      assert(ratios.length && ratios.every(ratio => ratio >= 4.5));
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}
(async () => {
  await check(chromium,1365,900,1);
  for (const engine of [chromium, webkit]) {
    await check(engine,390,844,2);
    await check(engine,320,640,2);
  }
})().catch(e => {console.error(e); process.exitCode = 1});
