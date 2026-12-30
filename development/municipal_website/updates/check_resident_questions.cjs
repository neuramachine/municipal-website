// Exercise the local preview in disposable browser contexts. No account or model.
const assert = require('node:assert/strict');
const {chromium, webkit} = require('playwright');
const origin = 'http://127.0.0.1:32327/';
const strip = s => s.replace(/[\s\u200e\u200f\u2066-\u2069\u061c]/gu,'');

async function verify(engine,width,height) {
  const browser = await engine.launch();
  try {
    const mobile = width < 500;
    const p = await browser.newPage({viewport:{width,height},locale:'he-IL',
      isMobile:mobile,hasTouch:mobile,serviceWorkers:'block'});
    const errors = [];
    p.on('pageerror', e => errors.push(e.message));
    p.on('response', r => {
      if (r.status() >= 400) errors.push([r.status(),new URL(r.url()).pathname]);
    });
    await p.route('**/*',route => {
      const req = route.request();
      if (req.method() === 'GET' && req.url().startsWith(origin)) return route.continue();
      errors.push(req.method()+' outside the read-only preview');
      return route.abort();
    });
    const guide = p.locator('.rq');
    const button = action => guide.locator('[data-action="'+action+'"]');
    const [result, page] = await Promise.all([
      p.waitForResponse(r => r.url().includes('/progress-timeline/reviewed.json')),
      p.goto(origin+'?browse=discover',{waitUntil:'domcontentloaded'})
    ]);
    assert.ok(page.ok() && result.ok());
    const data = (await result.json()).resident_questions;
    const questions = data.projects.flatMap(x => x.questions);
    const example = guide.locator('.rq-example');
    await example.click();
    const url = new URL(p.url());
    const id = url.searchParams.get('investigation');
    const step = Number(url.searchParams.get('step'));
    const q = questions.find(x => x.id === id);
    const event = data.notices.find(n => n.step === step+1 && n.questions.includes(id));
    assert.ok(event);
    assert.equal(await button('follow').getAttribute('aria-pressed'),'false');
    await button('follow').click();
    if (mobile) await button('history').click();
    await button('next').click();
    assert.equal(strip(await guide.locator('.rq-answer').innerText()),strip(q.versions[step].answer));
    await button('journal').click();
    const update = button('notice');
    assert.equal(await update.count(),1);
    assert.equal(await update.getAttribute('data-notice'),event.id);
    await update.click();
    await p.reload({waitUntil:'domcontentloaded'});
    await button('journal').click();
    assert.equal(await update.count(),0);
    await button('remove').click();
    assert.equal(await button('remove').count(),0);
    for (const q of questions) {
      await p.goto(origin+'?browse=discover&investigation='+encodeURIComponent(q.id),
                   {waitUntil:'domcontentloaded'});
      assert.equal(strip(await guide.locator('.rq-answer').innerText()),strip(q.versions.at(-1).answer));
      assert.equal(await guide.locator('.rq-ref').count(),q.versions.at(-1).proof.length);
      const overflow = await guide.evaluate(el => [el,...el.querySelectorAll('*')].filter(
        x => x.clientWidth && x.scrollWidth > x.clientWidth+2).map(x => x.tagName));
      assert.deepEqual(overflow,[]);
    }
    assert.deepEqual(errors,[]);
    console.log(engine.name(),width,height,questions.length,'current answers and follow flow passed',
                result.headers()['x-municipal-edition']);
  } finally {
    await browser.close();
  }
}

(async () => {
  await verify(chromium,1440,1000);
  await verify(webkit,390,844);
})().catch(err => {console.error(err);process.exitCode = 1;});
