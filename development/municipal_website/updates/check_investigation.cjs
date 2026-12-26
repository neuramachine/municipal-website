// Read-only checks of the two saved simulated proposals, plus the preserved Cedar fixture.
const { chromium, webkit } = require('playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const hash = bytes => require('node:crypto').createHash('sha256').update(bytes).digest('hex');
const root = path.resolve(process.argv[2]);
const results = JSON.parse(fs.readFileSync(path.join(root,'results.json')));
const report = {simulation:true, checks:[], screenshots:[], errors:[]};
const allowed = ['32260','32261','32262','32271','32272','32273','32274','32275'].map(p=>'http://127.0.0.1:'+p);
async function run(phone) {
  const profile = phone ? 'phone' : 'desktop';
  const browser = await (phone ? webkit : chromium).launch();
  try {
    const context = await browser.newContext({
      viewport: phone ? {width:390,height:844} : {width:1376,height:880},
      isMobile:phone, hasTouch:phone, locale:'he-IL', serviceWorkers:'block'
    });
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    page.on('pageerror',e=>report.errors.push(e.message));
    await page.route(u=>u.protocol.startsWith('http') && !allowed.includes(u.origin), r=>{
      report.errors.push('unexpected origin'); return r.abort();
    });
    async function shot(name) {
      await page.evaluate(()=>document.fonts.ready);
      await page.waitForTimeout(450);
      const overflow = await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
      assert(overflow<=1, name+' overflow '+overflow);
      const file = path.join(root,profile+'-'+name+'.png');
      await page.screenshot({path:file,animations:'disabled',fullPage:true});
      report.screenshots.push(file);
    }
    for (const mode of (results.C ? ['A','B','C'] : ['A','B'])) {
      const {edition,url,packet} = results[mode];
      const origin = new URL(url).origin;
      assert.equal(origin,allowed[(results.C ? 5 : 3)+'ABC'.indexOf(mode)]);
      if (results.C) assert.equal(new URL(url).searchParams.get('question'),'clinic-bus');
      const data = JSON.parse(fs.readFileSync(packet));
      assert.equal(data.edition,edition);
      const response = await page.goto(url);
      assert.equal(response.headers()['x-municipal-edition'],edition);
      await page.getByText(/עד מתי מתוכננת/).first().waitFor();
      const text = await page.locator('body').innerText();
      const date = mode==='A'?'31.12.2024':'31.03.2025';
      assert(text.includes(date) && text.includes('07:30') && text.includes('יום מראש'));
      assert(!text.includes('900') && !text.includes('AUTHOR_CHOICE'));
      await shot(mode);
      const button = page.locator('[data-doc]:visible').first();
      const doc = await button.getAttribute('data-doc');
      const n = Number(await button.getAttribute('data-page'));
      const proof = data.hits.flatMap(h=>h.originals).find(u=>'doc-'+u.sha.slice(0,20)===doc && u.physical===n);
      assert(proof && n===1);
      const pdf = await page.request.get(origin+'/context-api/corpus-source/'+doc);
      assert.equal(hash(await pdf.body()),proof.sha);
      await button.click();
      const image = page.locator('#panel[open] .page-image img').first();
      await image.waitFor();
      await image.evaluate(el=>el.decode());
      const src = new URL(await image.evaluate(el=>el.src));
      assert.equal(src.origin,origin);
      assert.equal(src.searchParams.get('page'),String(n));
      assert.equal(hash(await (await page.request.get(src.href)).body()),proof.image);
      await shot(mode+'-source');
      assert.equal((await page.request.get(url,{headers:{'X-Municipal-Edition':'different'}})).status(),409);
      assert.equal((await page.request.post(url)).status(),403);
      report.checks.push({profile,mode,edition,date,doc,physical:n,source:proof.sha,image:proof.image});
    }
    if (process.argv[3]==='cedar') {
      await page.goto(allowed[0]+'/');
      await page.waitForLoadState('networkidle');
      assert.equal(await page.locator('[data-exercise]:visible').count(),0);
      for (const port of [1,2]) {
        await page.goto(allowed[port]+'/?question=library-status&layer=2');
        await page.getByText('מה ידוע על הרחבת הספרייה בבית הספר ארז?',{exact:true}).first().waitFor();
        assert.equal((await page.locator('body').innerText()).includes('480,000'),port===2);
      }
      report.checks.push({profile,cedar:'retained and candidate visible, anonymous controls hidden'});
    }
    assert.deepEqual(report.errors,[]);
  } finally { await browser.close(); }
}
(async()=>{
  await run(false);
  await run(true);
  fs.writeFileSync(path.join(root,'browser.json'),JSON.stringify(report,null,2));
  console.log(report.checks.length+' checks, '+report.screenshots.length+' screenshots, no page errors');
})().catch(e=>{console.error(e);process.exitCode=1});
